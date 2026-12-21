#!/usr/bin/env python3
"""v0 fire run: inputs on the config grid -> Rothermel -> arrival time -> nodes / fire_trace.

Constant or hourly weather (fire-model-roadmap.md, phases 2 and 6). Settings: config.yaml `fire_model`; another
fire with --config (e.g. configs/milas_2021.yaml, an overlay of config.yaml, fire_model/config.py).
End rule (--end-rule or config `fire_model.end_rule`):
  none             the fire burns every connected burnable cell (v0; nothing slows it after day 1)
  reference_mask   reconstruction mode: only cells within `mask_buffer_m` of the reference burned area
                   (ref_burn_fraction_30m.tif >= reference.burn_fraction_threshold) can burn. Final-area IoU is
                   then no longer a validation; the VIIRS arrival-time error still is.
Time warp (--time-warp or config `fire_model.time_warp`, fire_model/timewarp.py):
  none             arrival times as modelled
  viirs_area       arrival times stretched so the burned-area growth (as a fraction of the final area) follows
                   the VIIRS cumulative area at each overpass (viirs_arrival/overpasses.csv). Where and in which
                   order cells burn is unchanged; the VIIRS arrival-time error is then no longer a validation.
                   The unwarped raster is written as well; the dataset and the quick-look use the warped times.

Outputs (config `fire_model.output`, default data/processed/fire_model/):
  inputs_30m.tif     band 1 elevation (m), 2 slope (deg), 3 aspect (deg, downslope), 4 land-cover class
  fuel_30m.tif       fuel model number (Scott & Burgan, e.g. 165 = TU5; 0 = non-burnable)
  spread_30m.tif     band 1 head ROS (m/min), 2 direction of max spread (deg), 3 length-to-breadth ratio (wind at t0)
  arrival_<run>_30m.tif       arrival time (s from ignition), NaN = never reached; <run> = weather, plus
                              "_refmask" with the reference_mask end rule and "_warp" for the warped times
                              (e.g. arrival_hourly_refmask_30m.tif, arrival_hourly_refmask_warp_30m.tif)
  quicklook_<run>.png         arrival time (h) with the reference burned-area outline and the nodes
Weather (--weather or config `fire_model.weather`): constant = 10 m wind at t0; hourly = ERA5-Land wind at the
ignition point, one value per hour (fire_model/spread.py, arrival_time_unsteady), run to `t_end_h`.
Dataset (out_dir argument, default config `fire_model.export.out` + "_<run>"; fire_id is config
`fire_model.export.fire_id` + "_<run>", so variants with different arrival times stay separate, e.g.
data_fire_v0_hourly_refmask_warp / MAR2021_v0_hourly_refmask_warp): nodes/<deployment_id>.csv,
fire_trace.parquet (failure_model fire and matched random) and fire_run.json (code commit, settings) from
fire_model/export.py, then checked with validate_dataset.py --fire-only (exit 1 on errors). --no-export skips it.
A shape-only preview is printed: IoU with the reference at the time the modelled area equals the reference
area. It is not the validation (phase 5: VIIRS arrival intervals, timing).

Usage:
  python scripts/run_fire_model.py
  python scripts/run_fire_model.py data/processed/my_dataset   # explicit dataset directory, used as given
  python scripts/run_fire_model.py --waf 0.3 --moisture 2 2 --lookup my_lookup.csv
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fire_model.config import load_config, processed_dir  # noqa: E402
from fire_model.inputs import (Grid, buffer_mask, majority_to_grid, map_fuel, read_fuel_lookup,  # noqa: E402
                               read_wind_series, slope_aspect, warp_to_grid, wind_at, wind_from_series)
from fire_model.rothermel import Moisture, load_fuel_models  # noqa: E402
from fire_model.export import (Deployment, deploy_nodes, fire_rows, flame_length_at_arrival,  # noqa: E402
                               random_rows, sinks, validate_fire_only, write_dataset)
from fire_model.spread import arrival_time, arrival_time_unsteady, surface_fire_grid  # noqa: E402
from fire_model.timewarp import warp_to_growth  # noqa: E402


def write_tif(path: Path, grid: Grid, bands: list[np.ndarray], nodata=None, **tags) -> None:
    import rasterio

    arr = np.stack(bands)
    with rasterio.open(path, "w", driver="GTiff", height=grid.nrows, width=grid.ncols, count=len(bands),
                       dtype=arr.dtype, crs=grid.crs, transform=grid.transform, nodata=nodata,
                       compress="deflate") as dst:
        dst.write(arr)
        dst.update_tags(**{k: str(v) for k, v in tags.items()})


def build_inputs(cfg: dict, grid: Grid, out: Path, rebuild: bool):
    import rasterio

    path = out / "inputs_30m.tif"
    if path.exists() and not rebuild:
        with rasterio.open(path) as src:
            elev, slope, aspect, lc = src.read()
        print(f"inputs: {path.relative_to(ROOT)} (cached; --rebuild to redo)")
        return elev, slope, aspect, lc.astype("uint8")
    fm = cfg["fire_model"]
    elev = warp_to_grid([ROOT / p for p in fm["dem"]], grid, "bilinear")
    if np.isnan(elev).any():
        raise SystemExit(f"DEM does not cover the grid ({np.isnan(elev).sum()} empty cells)")
    slope, aspect = slope_aspect(elev, grid.cell_size_m)
    lc = majority_to_grid(ROOT / fm["land_cover"], grid)
    write_tif(path, grid, [elev, slope, aspect, lc.astype("float32")], dem=fm["dem"], land_cover=fm["land_cover"])
    print(f"inputs: -> {path.relative_to(ROOT)}")
    return elev, slope, aspect, lc


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out_dir", type=Path, nargs="?", help="dataset directory (default: config fire_model.export.out)")
    ap.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    ap.add_argument("--waf", type=float, help="wind adjustment factor (default: config)")
    ap.add_argument("--moisture", type=int, nargs=2, metavar=("DEAD", "LIVE"), help="Scott & Burgan scenario 1-4")
    ap.add_argument("--lookup", type=Path, help="land cover -> fuel CSV (default: config)")
    ap.add_argument("--radius", type=int, help="stencil radius (default: config)")
    ap.add_argument("--rebuild", action="store_true", help="re-warp DEM and land cover")
    ap.add_argument("--no-export", action="store_true", help="skip nodes / fire_trace")
    ap.add_argument("--weather", choices=["constant", "hourly"], help="wind (default: config fire_model.weather)")
    ap.add_argument("--end-rule", choices=sorted(END_RULES), help="default: config fire_model.end_rule")
    ap.add_argument("--time-warp", choices=sorted(TIME_WARPS), help="default: config fire_model.time_warp")
    a = ap.parse_args()

    cfg = load_config(a.config)
    fm = cfg["fire_model"]
    radius = stencil_radius(a.radius, fm)            # checked before the (slow) input build
    end_rule, buffer_m = end_rule_of(a.end_rule, fm)
    warp = time_warp_of(a.time_warp, fm)
    obs = observed_growth_table(cfg) if warp == "viirs_area" else None     # fail before the slow spread
    grid = Grid.from_config(cfg)
    out = ROOT / fm["output"]
    out.mkdir(parents=True, exist_ok=True)

    elev, slope, aspect, lc = build_inputs(cfg, grid, out, a.rebuild)

    models = load_fuel_models()
    lookup_path = a.lookup or ROOT / fm["fuel_lookup"]
    codes = map_fuel(lc, read_fuel_lookup(lookup_path))
    numbers = np.zeros(grid.shape, dtype="uint16")
    for code, m in models.items():
        numbers[codes == code] = m.number
    write_tif(out / "fuel_30m.tif", grid, [numbers], nodata=0, lookup=lookup_path.name)
    print("fuel (ha):", {c: round(float((codes == c).sum()) * grid.cell_size_m**2 / 1e4)
                         for c in np.unique(codes)})
    ref = load_reference(cfg)
    spread_codes = codes          # fuel for the spread; `codes` (land cover) stays for the nodes and their fuel
    if end_rule == "reference_mask":
        spread_codes, allowed = apply_reference_mask(codes, ref, buffer_m, grid.cell_size_m)
        print(f"end rule reference_mask: burnable only within {buffer_m:g} m of the reference "
              f"({allowed.sum() * grid.cell_size_m**2 / 1e4:.0f} ha)")

    waf = a.waf if a.waf is not None else float(fm["wind_adjustment_factor"])
    weather = a.weather or fm.get("weather", "constant")
    wind_csv = ROOT / fm["wind_source"]
    ws10, wd10 = wind_at(wind_csv, 0.0)
    dead, live = a.moisture or fm["moisture_scenario"]
    moisture = Moisture.scott_burgan(dead, live)
    print(f"wind at t0: {ws10:.2f} m/s (10 m) from {wd10:.0f}°, WAF {waf} -> midflame {waf * ws10:.2f} m/s; "
          f"moisture D{dead}L{live}; weather {weather}")

    def fields_for(speed10, dir_from):
        return surface_fire_grid(spread_codes, models, moisture, wind_m_s=waf * speed10, wind_from_deg=dir_from,
                                 slope_deg=slope, aspect_deg=aspect, with_heat=True)

    ros, dmax, lb, heat = fields_for(ws10, wd10)
    write_tif(out / "spread_30m.tif", grid, [(ros * 60).astype("float32"), dmax.astype("float32"),
                                             lb.astype("float32")], weather="wind at t0")
    burn = ros > 0
    print(f"head ROS (m/min) at t0 on burnable cells: median {np.median(ros[burn]) * 60:.1f}, "
          f"p90 {np.percentile(ros[burn], 90) * 60:.1f}; LB median {np.median(lb[burn]):.2f}")

    ip = cfg["ignition"]["point"]
    ign = grid.cell_of(ip["x"], ip["y"])
    if not burn[ign]:
        raise SystemExit(f"ignition cell {ign} is not burnable (land cover {lc[ign]}, fuel {spread_codes[ign]})")
    import time
    tic = time.perf_counter()
    t_end = None                                     # constant weather runs until the fire stops
    if weather == "constant":
        t, pred = arrival_time(ros, dmax, lb, grid.cell_size_m, [ign], radius, return_predecessors=True)
        flame = flame_length_at_arrival(ros, dmax, lb, heat, pred)
        wind_desc = f"constant, {ws10:.2f} m/s from {wd10:.0f} (value at t0)"
    elif weather == "hourly":
        t_end = hourly_t_end_s(fm)
        breaks, winds = hourly_wind(wind_csv, t_end)
        flame = np.full(grid.shape, np.nan)

        def record(i, new, f, pred_now):
            r, dm, l_, h = f
            flame[new] = flame_length_at_arrival(r, dm, l_, h, pred_now)[new]

        t, pred, _ = arrival_time_unsteady(lambda i: fields_for(*winds[i]), breaks, t_end, grid.cell_size_m, [ign],
                                           radius, on_step=record)
        wind_desc = f"hourly ERA5-Land at the ignition point, {len(breaks)} steps to {t_end / 3600:g} h"
    else:
        raise SystemExit(f"weather must be constant or hourly, not {weather!r}")
    print(f"spread ({weather}): {time.perf_counter() - tic:.1f} s")
    tags = dict(t0_utc=cfg["ignition"]["t0_utc"], ignition_cell=ign, waf=waf, moisture=f"D{dead}L{live}",
                wind_10m=wind_desc, stencil_radius=radius, fuel_lookup=lookup_path.name, end_rule=end_rule,
                mask_buffer_m=buffer_m)
    arrival_path = out / f"arrival_{run_name(weather, end_rule)}_30m.tif"
    write_tif(arrival_path, grid, [np.where(np.isfinite(t), t, np.nan).astype("float32")], nodata=float("nan"),
              status=run_status(weather, end_rule), time_warp="none", **tags)
    print(f"arrival: -> {arrival_path.relative_to(ROOT)}")
    if warp == "viirs_area":
        t = warp_to_growth(t, *obs)
        warp_path = out / f"arrival_{run_name(weather, end_rule, warp)}_30m.tif"
        write_tif(warp_path, grid, [np.where(np.isfinite(t), t, np.nan).astype("float32")], nodata=float("nan"),
                  status=run_status(weather, end_rule, warp), time_warp=warp, **tags)
        print(f"time warp viirs_area: last arrival {np.nanmax(np.where(np.isfinite(t), t, np.nan)) / 3600:.1f} h; "
              f"-> {warp_path.relative_to(ROOT)}")
    run, status = run_name(weather, end_rule, warp), run_status(weather, end_rule, warp)

    t_eq = reference_preview(grid, t, ref)
    nodes, failed, n_err = None, None, 0
    if not a.no_export:
        settings = dict(wind_adjustment_factor=waf, moisture_scenario=f"D{dead}L{live}", fuel_lookup=lookup_path.name,
                        stencil_radius=radius, ignition_cell=list(ign), weather=wind_desc, weather_mode=weather,
                        wind_10m_m_s=round(ws10, 3), wind_from_deg=round(wd10, 1),   # wind at t0, both modes
                        end_rule=end_rule, mask_buffer_m=buffer_m if end_rule == "reference_mask" else None,
                        time_warp=warp)
        fire_id, ds = run_ids(fm["export"], weather, a.out_dir, end_rule, warp)
        duration = export_duration(fm["export"]["duration"], ref, t_eq, t, grid.cell_size_m, t_end)
        nodes, failed = export(cfg, grid, t, flame, elev, codes, duration, ds, settings, fire_id, status)
        n_err = validate_fire_only(ds)
    quicklook(grid, t, ign, ref, nodes, failed, out / f"quicklook_{run}.png", status)
    if n_err:
        raise SystemExit(f"dataset {ds} has {n_err} validation error(s)")


END_RULES = {"none", "reference_mask"}


def end_rule_of(arg: str | None, fm: dict) -> tuple[str, float]:
    """End rule (--end-rule, else config `end_rule`, default none) and the mask buffer in m (config
    `mask_buffer_m`, default 0; must be >= 0)."""
    rule = arg or fm.get("end_rule", "none")
    if rule not in END_RULES:
        raise SystemExit(f"end_rule must be one of {sorted(END_RULES)}, got {rule!r}")
    buffer_m = float(fm.get("mask_buffer_m", 0))
    if not buffer_m >= 0:
        raise SystemExit(f"config fire_model.mask_buffer_m must be >= 0, got {buffer_m:g}")
    return rule, buffer_m


TIME_WARPS = {"none", "viirs_area"}


def time_warp_of(arg: str | None, fm: dict) -> str:
    """Time warp (--time-warp, else config `time_warp`, default none)."""
    warp = arg or fm.get("time_warp", "none")
    if warp not in TIME_WARPS:
        raise SystemExit(f"time_warp must be one of {sorted(TIME_WARPS)}, got {warp!r}")
    return warp


def observed_growth_table(cfg: dict, path: Path | None = None) -> tuple[np.ndarray, np.ndarray]:
    """VIIRS overpass times (s from ignition, end of each overpass) and cumulative burned area (ha), from
    `path` (default <paths.processed>/viirs_arrival/overpasses.csv)."""
    import pandas as pd

    path = path or processed_dir(cfg, "viirs_arrival") / "overpasses.csv"
    if not path.exists():
        raise SystemExit(f"time_warp viirs_area needs {path} (scripts/make_viirs_arrival.py)")
    df = pd.read_csv(path)
    t0 = pd.Timestamp(cfg["ignition"]["t0_utc"])
    t0 = t0.tz_localize("UTC") if t0.tzinfo is None else t0
    t = (pd.to_datetime(df["t_end_utc"], utc=True) - t0).dt.total_seconds().to_numpy()
    return t, df["cum_cells_ha"].to_numpy(dtype=float)


def run_name(weather: str, end_rule: str, warp: str = "none") -> str:
    """Name of a run's arrival raster and quick-look: the weather mode, plus _refmask in reconstruction mode and
    _warp with a time warp, so a variant does not overwrite the baselines used in the validation note."""
    return weather + ("_refmask" if end_rule == "reference_mask" else "") + ("_warp" if warp != "none" else "")


def run_status(weather: str, end_rule: str, warp: str = "none") -> str:
    if end_rule == "reference_mask":
        s = f"v0, calibration first pass, {weather} weather, reconstruction mode (reference mask)"
    else:
        s = f"v0, {weather} weather, no end rule"
    return s + (", times warped to the VIIRS area growth" if warp == "viirs_area" else "")


def apply_reference_mask(codes: np.ndarray, ref: np.ndarray | None, buffer_m: float, cell_size_m: float):
    """Fuel codes with every cell farther than buffer_m from the reference burned area set to NB (non-burnable),
    and the mask of cells that may burn."""
    if ref is None:
        raise SystemExit("end_rule reference_mask needs the reference raster (scripts/make_ref_raster.py)")
    allowed = buffer_mask(ref, buffer_m, cell_size_m)
    return np.where(allowed, codes, "NB"), allowed


def hourly_t_end_s(fm: dict) -> float:
    """End of an hourly run (s) from config `t_end_h` (default 168 h); must be > 0, or no interval runs and the
    ignition cell gets no flame length."""
    t_end_h = float(fm.get("t_end_h", 168))
    if not t_end_h > 0:
        raise SystemExit(f"config fire_model.t_end_h must be > 0, got {t_end_h:g}")
    return t_end_h * 3600.0


def stencil_radius(arg: int | None, fm: dict) -> int:
    """Stencil radius: --radius if given (0 included, so it is rejected rather than replaced), else the config."""
    radius = arg if arg is not None else int(fm["stencil_radius"])
    if radius < 1:
        src = "--radius" if arg is not None else "config fire_model.stencil_radius"
        raise SystemExit(f"{src} must be >= 1, got {radius}")
    return radius


def hourly_wind(csv_path: Path, t_end_s: float):
    """Interval starts (0, then every ERA5-Land hour after t0) and 10 m wind (speed, from) at each midpoint.

    Uses the cleaned series (read_wind_series: missing values dropped, sorted, unique t_s), so breaks always
    increase; the series must cover [0, t_end_s]."""
    df = read_wind_series(csv_path)
    lo, hi = float(df["t_s"].iloc[0]), float(df["t_s"].iloc[-1])
    if not (lo <= 0.0 and t_end_s <= hi):
        raise SystemExit(f"{csv_path}: wind series covers {lo / 3600:g} .. {hi / 3600:g} h from ignition, the run "
                         f"needs 0 .. {t_end_s / 3600:g} h (lower fire_model.t_end_h or extend the ERA5-Land download)")
    hours = df["t_s"].to_numpy(dtype=float)
    breaks = [0.0] + [float(h) for h in hours if 0.0 < h < t_end_s]
    ends = breaks[1:] + [t_end_s]
    speed, frm = wind_from_series(df, [(b + e) / 2 for b, e in zip(breaks, ends)])
    return breaks, [(float(s), float(d)) for s, d in zip(speed, frm)]


def run_ids(ex: dict, weather: str, out_dir: Path | None = None, end_rule: str = "none",
            warp: str = "none") -> tuple[str, Path]:
    """fire_id and dataset directory of a run: run_name (the weather mode, plus _refmask and _warp) is appended
    to both config values, so two variants with different arrival times never share a fire_id (the trace's key)
    or overwrite each other's dataset. An explicit out_dir is used as given."""
    run = run_name(weather, end_rule, warp)
    fire_id = f"{ex['fire_id']}_{run}"
    ds = Path(out_dir) if out_dir else ROOT / f"{ex['out']}_{run}"
    return fire_id, ds


def export_duration(rule, ref, t_eq, t: np.ndarray, cell_size_m: float, t_end_s: float | None) -> float:
    """Failure cut-off (s) for the dataset: `rule` in seconds; "run_end" = the end of the run (t_end_s for hourly
    weather, else the last arrival, i.e. when the fire stops); or "reference_area" = the time the modelled area
    equals the reference area (t_eq from reference_preview). Tells a missing reference raster (ref None) apart
    from a fire that never burns as much as the reference within the run (t_eq None)."""
    if rule == "run_end":
        if t_end_s is not None:
            return float(t_end_s)
        reached = t[np.isfinite(t)]
        return float(reached.max()) if reached.size else 0.0
    if rule != "reference_area":
        return float(rule)
    if ref is None:
        raise SystemExit("duration: reference_area needs the reference raster (scripts/make_ref_raster.py)")
    if t_eq is None:
        ha = cell_size_m ** 2 / 1e4
        until = f"by t_end = {t_end_s / 3600:g} h" if t_end_s is not None else "before it stops"
        raise SystemExit(
            f"duration: reference_area: the modelled fire burns {np.isfinite(t).sum() * ha:.0f} ha {until}, less "
            f"than the reference {int(ref.sum()) * ha:.0f} ha, so it never reaches the reference area. Options: "
            + ("raise fire_model.t_end_h; " if t_end_s is not None else "")
            + "set fire_model.export.duration to seconds; calibrate (the v0 model is slow).")
    return float(t_eq)


def export(cfg, grid, t, flame, elev, codes, duration: float, ds: Path, settings: dict, fire_id: str, status: str):
    ex = cfg["fire_model"]["export"]
    d = ex["deployment"]
    if d.get("box"):
        box = tuple(float(v) for v in d["box"])
    else:
        import geopandas as gpd
        b = gpd.read_file(ROOT / cfg["reference"]["path"]).to_crs(grid.crs).total_bounds
        m = float(d.get("margin_m", 0))
        box = (b[0] - m, b[1] - m, b[2] + m, b[3] + m)
    dep = Deployment(d["id"], box, d.get("layout", "grid"), float(d.get("spacing_m", 1000)),
                     int(d.get("n_nodes", 100)), int(d.get("seed", 0)),
                     tuple(d["sink_xy"]) if d.get("sink_xy") else None)
    ip = cfg["ignition"]["point"]
    nodes = deploy_nodes(dep, grid, elev, codes, far_from=(ip["x"], ip["y"]))   # unmasked fuel: nodes outside the
    # reference mask are placed (and survive) as in an unmasked run

    fire = fire_rows(nodes, grid, fire_id, t, flame, duration, float(ex.get("fail_margin_s", 0)))
    rows = fire + random_rows(fire, int(ex.get("random_seed", 0)), keep=sinks(nodes))
    info = dict(
        fire_ids=[fire_id], deployment_ids=[dep.deployment_id], status=status,
        event_id=ex.get("event_id", fire_id),
        split_rule=("assign the split per event_id: every fire_id of one event (e.g. weather variants) "
                    "goes in the same split"),
        description="Marmaris 2021 (Muğla), Rothermel surface fire + elliptical minimum-travel-time spread",
        crs=grid.crs, t0_utc=cfg["ignition"]["t0_utc"], ignition_xy=[ip["x"], ip["y"]],
        grid=dict(cell_size_m=grid.cell_size_m, origin_x=grid.origin_x, origin_y=grid.origin_y,
                  nrows=grid.nrows, ncols=grid.ncols),
        duration_s=duration, duration_rule=str(ex["duration"]), fail_margin_s=float(ex.get("fail_margin_s", 0)),
        random_matching="same count, same failure-time multiset, sensors uniform at random; sinks keep their fire-run fate",
        random_seed=int(ex.get("random_seed", 0)),
        deployment=dict(layout=dep.layout, box=list(box), spacing_m=dep.spacing_m, n_nodes=len(nodes),
                        seed=dep.seed, sink="furthest from ignition" if dep.sink_xy is None else list(dep.sink_xy)),
        model=settings)
    write_dataset(ds, nodes, rows, info)

    failed = np.array([r["t_fail_s"] is not None for r in fire])
    fl = [r["flame_length_m"] for r in fire if r["flame_length_m"] is not None]
    print(f"export: {len(nodes)} nodes ({dep.layout}, box {box[2] - box[0]:.0f} x {box[3] - box[1]:.0f} m), "
          f"fire {fire_id} until {duration / 3600:.1f} h: {failed.sum()} nodes fail"
          + (f", flame length median {np.median(fl):.1f} m, max {max(fl):.1f} m" if fl else ""))
    print(f"export: -> {ds}: nodes/{dep.deployment_id}.csv, fire_trace.parquet ({len(rows)} rows), fire_run.json")
    return nodes, failed


def ref_path(cfg: dict) -> Path:
    """Reference burn-fraction raster of the config's fire (scripts/make_ref_raster.py)."""
    return processed_dir(cfg, "burned_area") / "ref_burn_fraction_30m.tif"


def load_reference(cfg: dict) -> np.ndarray | None:
    """Reference burned-area mask (ref_burn_fraction_30m.tif >= reference.burn_fraction_threshold), or None."""
    if not ref_path(cfg).exists():
        print(f"reference: no {ref_path(cfg).relative_to(ROOT)} (run scripts/make_ref_raster.py)")
        return None
    import rasterio

    with rasterio.open(ref_path(cfg)) as src:
        return src.read(1) >= float(cfg["reference"]["burn_fraction_threshold"])


def reference_preview(grid: Grid, t: np.ndarray, ref: np.ndarray | None):
    """The time the modelled area equals the reference area (or None), with a printed shape preview."""
    t_eq = None
    if ref is not None:
        n_ref = int(ref.sum())
        reached = np.sort(t[np.isfinite(t)])
        if len(reached) >= n_ref:
            t_eq = reached[n_ref - 1]
            sim = t <= t_eq
            iou = (sim & ref).sum() / (sim | ref).sum()
            print(f"preview: reference {n_ref * grid.cell_size_m**2 / 1e4:.0f} ha; modelled area reaches it after "
                  f"{t_eq / 3600:.1f} h; shape IoU then {iou:.3f}")
        for h in (6, 12, 24, 48):
            print(f"  area burnt after {h:2d} h: {(t <= h * 3600).sum() * grid.cell_size_m**2 / 1e4:7.0f} ha")
    else:
        print("preview: no reference raster")
    return float(t_eq) if t_eq is not None else None


def quicklook(grid: Grid, t: np.ndarray, ign, ref, nodes, failed, png: Path, status: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    x, y = grid.centres()
    xk, yk = x / 1000, y / 1000
    extent = (xk[0] - 0.015, xk[-1] + 0.015, yk[-1] - 0.015, yk[0] + 0.015)
    th = np.where(np.isfinite(t), t / 3600, np.nan)
    vmax = float(np.nanmax(th))       # every burned cell is drawn (a warped run burns until ~158 h)
    levels = [h for h in (1, 3, 6, 12, 24, 48, 72, 96, 120, 144) if h < vmax]
    fig, ax = plt.subplots(figsize=(10, 10), constrained_layout=True)
    im = ax.imshow(th, extent=extent, origin="upper", cmap="inferno_r", vmin=0, vmax=vmax)
    if levels:
        ax.contour(xk, yk, th, levels=levels, colors="k", linewidths=0.7)
    if ref is not None:
        ax.contour(xk, yk, ref.astype(float), levels=[0.5], colors="c", linewidths=1.2)
    ax.plot(xk[ign[1]], yk[ign[0]], "c*", ms=14)
    if nodes is not None:
        xs, ys = nodes["x"].to_numpy() / 1000, nodes["y"].to_numpy() / 1000
        ax.scatter(xs[failed], ys[failed], s=9, c="r", edgecolors="k", linewidths=0.3, label="node, fails (fire)")
        ax.scatter(xs[~failed], ys[~failed], s=9, c="w", edgecolors="k", linewidths=0.3, label="node, survives")
        sink = (nodes["role"] == "sink").to_numpy()
        ax.scatter(xs[sink], ys[sink], s=60, marker="s", facecolors="none", edgecolors="b", label="sink")
        ax.legend(loc="lower left", fontsize=8)
    ax.set_xlabel("UTM 35N easting (km)")
    ax.set_ylabel("northing (km)")
    ax.set_title(f"Marmaris 2021 ({status}): arrival time (h)\n"
                 f"black: {', '.join(map(str, levels))} h; cyan: reference burned area (own Sentinel-2 dNBR)")
    fig.colorbar(im, ax=ax, shrink=0.7, label="arrival time (h)")
    fig.savefig(png, dpi=110)
    print(f"quick-look: -> {png.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
