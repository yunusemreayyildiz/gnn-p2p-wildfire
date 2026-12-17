#!/usr/bin/env python3
"""Calibration sweep for the Marmaris 2021 fire model (after docs/fire-model-v0-validation.md).

Grid search over the wind adjustment factor and the fuel models of WorldCover tree cover (class 10) and
shrubland (class 20). Every combination runs with constant wind (wind at t0, ~3 s each); the best
`--hourly-top` combinations are re-run with hourly ERA5-Land wind (~2 min each to 60 h).

Calibration window: the first `--k-max` + 1 VIIRS overpasses (default k <= 4, up to 49.6 h). After that the
observed fire nearly stops (suppression), which the model does not represent.
  mae_h         interval-censored arrival-time error (h) on cells first seen by VIIRS at k <= k_max; cells the
                model has not reached by the end of the run count with the run end as arrival (penalty)
  bias_h        signed mean of the same error (+ = model late)
  mae_after_k0_h, bias_after_k0_h
                the same on the cells first seen at 1 <= k <= k_max: cells first seen at k = 0 have the interval
                [t0, end of k = 0], which scores near zero when that overpass comes hours after ignition (Milas,
                docs/milas-holdout-plan.md, section 4); NaN if there are none
  iou_mean      mean burned/unburned IoU over overpasses 0..k_max
  area_ratio_k1 modelled / VIIRS burned area at overpass 1 (14.6 h, end of the first night)
Ranked by mae_h. One fire, no hold-out: the result is a fit to Marmaris, not a validation.

Outputs: data/processed/fire_model/calibration/sweep.csv (all runs, both weathers) and sweep_meta.json (code
commit, with "-dirty" for uncommitted code, the command and every setting), so a result can be reproduced.

Usage:
  python scripts/calibrate_fire_model.py
  python scripts/calibrate_fire_model.py --waf 0.4 0.6 --tree TU5 TL8 --shrub SH5 --hourly-top 0
"""
from __future__ import annotations

import argparse
import datetime as dt
import itertools
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from fire_model.config import load_config, processed_dir  # noqa: E402
from fire_model.export import code_commit  # noqa: E402
from fire_model.inputs import Grid, map_fuel, read_fuel_lookup, wind_at  # noqa: E402
from fire_model.rothermel import Moisture, load_fuel_models  # noqa: E402
from fire_model.spread import arrival_time, arrival_time_unsteady, surface_fire_grid  # noqa: E402
from make_viirs_arrival import arrival_error, overpass_agreement  # noqa: E402
from run_fire_model import build_inputs, hourly_wind, stencil_radius  # noqa: E402

TREE, SHRUB = 10, 20          # WorldCover classes


@dataclass
class Window:
    """VIIRS calibration window: arrival interval (lo, hi], first overpass per cell, overpass end times (s from t0),
    last overpass k_max in the window, run end (s) and the VIIRS burned area at overpass 1 (ha)."""
    lo: np.ndarray
    hi: np.ndarray
    first: np.ndarray
    t_end_s: np.ndarray
    k_max: int
    t_run_end: float
    viirs_area_k1_ha: float


def window_metrics(t, lo, hi, first, t_end_s, k_max: int, t_run_end: float, cell: float,
                   viirs_area_k1_ha: float) -> dict:
    """Calibration-window metrics (see module docstring). t: arrival (s), inf/NaN = not reached."""
    t = np.where(np.isfinite(t), t, np.nan)
    obs = (first >= 0) & (first <= k_max)
    t_pen = np.where(np.isnan(t), t_run_end, t)                # unreached by the run end: penalty
    e = arrival_error(t_pen, lo, hi)[obs] / 3600
    late = np.where(t_pen[obs] > hi[obs], 1.0, -1.0)
    after = first[obs] >= 1                                   # cells first seen after overpass 0
    e1, s1 = (e[after], (e * late)[after]) if after.any() else (np.array([np.nan]), np.array([np.nan]))
    ov = overpass_agreement(t, first, t_end_s[:k_max + 1])
    area_k1 = float(np.sum(t <= t_end_s[1]) * cell**2 / 1e4)
    return dict(mae_h=float(e.mean()), bias_h=float((e * late).mean()), frac_inside=float((e == 0).mean()),
                mae_after_k0_h=float(e1.mean()), bias_after_k0_h=float(s1.mean()), cells_after_k0=int(after.sum()),
                iou_mean=float(ov["iou"].mean()), iou_k1=float(ov["iou"].iloc[1]),
                iou_kmax=float(ov["iou"].iloc[-1]), area_ratio_k1=area_k1 / viirs_area_k1_ha,
                unreached_frac=float(np.isnan(t[obs]).mean()))


def fuel_codes(lc: np.ndarray, base_lookup: dict, tree: str, shrub: str) -> np.ndarray:
    """Fuel code grid with tree cover and shrubland mapped to `tree` and `shrub`, all other classes as in the lookup."""
    lookup = dict(base_lookup)
    lookup[TREE], lookup[SHRUB] = tree, shrub
    return map_fuel(lc, lookup)


def sweep(lc, slope, aspect, base_lookup: dict, models: dict, moisture: Moisture, moisture_label: str, cell: float,
          ign, radius: int, wind_t0: tuple[float, float], hourly, win: Window, wafs, trees, shrubs,
          hourly_top: int, log=print) -> list[dict]:
    """Every (waf, tree, shrub) with constant wind at t0, then the best `hourly_top` of them (by mae_h) again with
    hourly wind. hourly = (breaks, winds) from run_fire_model.hourly_wind; needed only when hourly_top > 0."""
    if hourly_top > 0 and hourly is None:
        raise ValueError("hourly_top > 0 needs the hourly wind (breaks, winds)")

    def run(weather, waf, tree, shrub):
        codes = fuel_codes(lc, base_lookup, tree, shrub)

        def fields(speed, frm):
            return surface_fire_grid(codes, models, moisture, wind_m_s=waf * speed, wind_from_deg=frm,
                                     slope_deg=slope, aspect_deg=aspect)
        tic = time.perf_counter()
        if weather == "constant":
            t = arrival_time(*fields(*wind_t0), cell, [ign], radius)
            t = np.where(t <= win.t_run_end, t, np.inf)
        else:
            breaks, winds = hourly
            t, _, _ = arrival_time_unsteady(lambda i: fields(*winds[i]), breaks, win.t_run_end, cell, [ign], radius)
        m = window_metrics(t, win.lo, win.hi, win.first, win.t_end_s, win.k_max, win.t_run_end, cell,
                           win.viirs_area_k1_ha)
        row = dict(weather=weather, waf=waf, tree=tree, shrub=shrub, moisture=moisture_label, **m,
                   seconds=round(time.perf_counter() - tic, 1))
        log(f"  {weather:8s} WAF {waf:.2f} tree {tree:4s} shrub {shrub:4s}: MAE {m['mae_h']:5.1f} h, "
            f"bias {m['bias_h']:+5.1f} h, IoU mean {m['iou_mean']:.3f}, area k1 x{m['area_ratio_k1']:.2f} "
            f"({row['seconds']:.0f} s)")
        return row

    combos = list(itertools.product(wafs, trees, shrubs))
    log(f"constant wind: {len(combos)} runs; window k <= {win.k_max} ({win.t_end_s[win.k_max] / 3600:.1f} h); "
        f"moisture {moisture_label}")
    rows = [run("constant", *c) for c in combos]
    best = sorted(rows, key=lambda r: r["mae_h"])[:hourly_top]
    if best:
        log(f"hourly wind: best {len(best)} of the constant runs")
        rows += [run("hourly", r["waf"], r["tree"], r["shrub"]) for r in best]
    return rows


def sweep_meta(argv: list[str], settings: dict, n_runs: int) -> dict:
    """Provenance of a sweep: code commit ("-dirty" = uncommitted changes, rerun from a clean commit before
    quoting the result), UTC time, the command line and the resolved settings."""
    return dict(code_commit=code_commit(), created_utc=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                command=" ".join(["python", "scripts/calibrate_fire_model.py", *argv]), n_runs=n_runs, **settings)


def main() -> None:
    import rasterio

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    ap.add_argument("--waf", type=float, nargs="+", default=[0.4, 0.5, 0.6])
    ap.add_argument("--tree", nargs="+", default=["TU5", "TL8", "SH7", "SH5"], help="fuel for tree cover")
    ap.add_argument("--shrub", nargs="+", default=["SH5", "SH7"], help="fuel for shrubland")
    ap.add_argument("--moisture", type=int, nargs=2, default=None, metavar=("DEAD", "LIVE"))
    ap.add_argument("--k-max", type=int, default=4, help="last VIIRS overpass in the calibration window")
    ap.add_argument("--hourly-top", type=int, default=3, help="re-run the best N with hourly wind (0 = none)")
    ap.add_argument("--out", type=Path, help="default: <fire_model.output>/calibration")
    a = ap.parse_args()

    cfg = load_config(a.config)
    a.out = a.out or ROOT / cfg["fire_model"]["output"] / "calibration"
    fm = cfg["fire_model"]
    grid = Grid.from_config(cfg)
    cell = grid.cell_size_m
    models = load_fuel_models()
    for code in a.tree + a.shrub:
        if code not in models:
            raise SystemExit(f"unknown fuel model {code}; choose from {sorted(models)}")
    elev, slope, aspect, lc = build_inputs(cfg, grid, ROOT / fm["output"], rebuild=False)
    base_lookup = read_fuel_lookup(ROOT / fm["fuel_lookup"])
    dead, live = a.moisture or fm["moisture_scenario"]
    moisture = Moisture.scott_burgan(dead, live)

    viirs = processed_dir(cfg, "viirs_arrival")
    with rasterio.open(viirs / "arrival_interval.tif") as src:
        lo, hi = src.read(3).astype(float), src.read(4).astype(float)
    with rasterio.open(viirs / "first_overpass.tif") as src:
        first = src.read(1).astype(int)
    ovp = pd.read_csv(viirs / "overpasses.csv")
    t0 = pd.Timestamp(cfg["ignition"]["t0_utc"])
    t_end_s = (pd.to_datetime(ovp["t_end_utc"]) - t0).dt.total_seconds().to_numpy()
    if not 1 <= a.k_max < len(t_end_s):
        raise SystemExit(f"--k-max must be in 1..{len(t_end_s) - 1}")
    win = Window(lo, hi, first, t_end_s, a.k_max, float(t_end_s[a.k_max]) + 3600.0,
                 float(ovp["cum_cells_ha"].iloc[1]))

    ip = cfg["ignition"]["point"]
    ign = grid.cell_of(ip["x"], ip["y"])
    radius = stencil_radius(None, fm)
    wind_csv = ROOT / fm["wind_source"]
    ws10, wd10 = wind_at(wind_csv, 0.0)
    # hourly wind only when hourly runs are asked for: a constant-only sweep must not need the full series
    hourly = hourly_wind(wind_csv, win.t_run_end) if a.hourly_top > 0 else None

    rows = sweep(lc, slope, aspect, base_lookup, models, moisture, f"D{dead}L{live}", cell, ign, radius,
                 (ws10, wd10), hourly, win, a.waf, a.tree, a.shrub, a.hourly_top,
                 log=lambda msg: print(msg, flush=True))

    a.out.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows).sort_values("mae_h")
    df.to_csv(a.out / "sweep.csv", index=False)
    meta = sweep_meta(sys.argv[1:], dict(
        waf=a.waf, tree=a.tree, shrub=a.shrub, moisture=f"D{dead}L{live}", k_max=a.k_max, hourly_top=a.hourly_top,
        t_run_end_h=win.t_run_end / 3600, stencil_radius=radius, fuel_lookup=fm["fuel_lookup"],
        wind_source=fm["wind_source"], ignition_xy=[ip["x"], ip["y"]], t0_utc=cfg["ignition"]["t0_utc"]), len(rows))
    (a.out / "sweep_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    cols = ["weather", "waf", "tree", "shrub", "mae_h", "bias_h", "mae_after_k0_h", "frac_inside", "iou_mean", "iou_k1",
            "area_ratio_k1", "unreached_frac"]
    print("\nbest 10 by arrival MAE:")
    print(df[cols].head(10).to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print(f"-> {a.out / 'sweep.csv'} (+ sweep_meta.json, code {meta['code_commit'][:12]})")


if __name__ == "__main__":
    main()
