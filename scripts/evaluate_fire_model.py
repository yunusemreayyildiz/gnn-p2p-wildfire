#!/usr/bin/env python3
"""v0 validation of fire-model runs, no calibration (fire-model-roadmap.md, phase 5; data-sources.md, 2.1).

For every arrival-time raster given (default: data/processed/fire_model/arrival_{constant,hourly}_30m.tif):
  final area      IoU / precision / recall against the reference burned area (ref_burn_fraction_30m.tif
                  >= reference.burn_fraction_threshold), at the last VIIRS overpass and at the time the
                  modelled area equals the reference area
  VIIRS           burned/unburned IoU at each overpass; interval-censored arrival-time error on the cells
                  VIIRS saw burning (0 inside the interval, else distance to the nearer bound), signed
                  (+ = model late); cells the model never reaches are counted separately
  window          the calibration-window metrics of calibrate_fire_model.window_metrics() on the overpasses that end
                  within --window-h of t0 (default 50 h; run end = last of them + 1 h, later arrivals count as
                  unreached): window MAE with and without the cells first seen at k = 0
                  (docs/milas-holdout-plan.md, section 4)
  ROS             head ROS at t0 (spread_30m.tif) and front speed of each run (cell size / |grad t|) on the
                  reference cells, against the Milas 2021 VIIRS range 0.1-23.5 m/min, mean 4.9
                  (Coskuner & Bilgili 2022)

Outputs (default data/processed/fire_model/validation/): metrics.json, overpasses.csv, growth.png,
arrival_error_<run>.png.

Usage:
  python scripts/evaluate_fire_model.py
  python scripts/evaluate_fire_model.py --runs path/a.tif path/b.tif
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from calibrate_fire_model import window_metrics  # noqa: E402
from make_viirs_arrival import arrival_error, overpass_agreement  # noqa: E402

from fire_model.config import load_config, processed_dir  # noqa: E402
MILAS_ROS = (0.1, 23.5, 4.9)          # m/min: min, max, mean (Coskuner & Bilgili 2022)
COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600"]     # categorical slots 1-4 (dataviz reference palette)
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"


def read(path: Path, band: int = 1) -> np.ndarray:
    import rasterio
    with rasterio.open(path) as src:
        return src.read(band).astype(float)


def scores(model: np.ndarray, ref: np.ndarray) -> dict:
    inter, union = (model & ref).sum(), (model | ref).sum()
    return dict(iou=float(inter / union) if union else float("nan"),
                precision=float(inter / model.sum()) if model.sum() else float("nan"),
                recall=float(inter / ref.sum()) if ref.sum() else float("nan"))


def signed_arrival_error(t, lo, hi) -> np.ndarray:
    """arrival_error with a sign: + model later than the interval, - earlier, 0 inside."""
    err = arrival_error(t, lo, hi)
    return np.where(np.isfinite(t) & np.isfinite(hi) & (t > hi), err, -err)


def window_k_max(t_end_s: np.ndarray, window_h: float) -> int:
    """Last overpass that ends within window_h of t0; at least overpass 1 (window_metrics needs k = 1)."""
    k = int(np.searchsorted(t_end_s, window_h * 3600.0, side="right")) - 1
    if k < 1:
        raise SystemExit(f"no overpass after the first one ends within {window_h:g} h of t0")
    return k


def front_speed_m_min(t: np.ndarray, cell: float) -> np.ndarray:
    """Local spread rate of the modelled front: cell size / |grad t| (central differences), m/min."""
    tt = np.where(np.isfinite(t), t, np.nan)
    gy, gx = np.gradient(tt, cell)
    g = np.hypot(gx, gy)
    return np.where(g > 0, 60.0 / g, np.nan)


def ros_summary(v: np.ndarray) -> dict:
    v = v[np.isfinite(v) & (v > 0)]
    lo, hi, mean = MILAS_ROS
    return dict(n=int(v.size), median=float(np.median(v)), mean=float(v.mean()), p90=float(np.percentile(v, 90)),
                max=float(v.max()), frac_below_min=float((v < lo).mean()), frac_above_max=float((v > hi).mean()))


def evaluate(name: str, t: np.ndarray, ref: np.ndarray, lo: np.ndarray, hi: np.ndarray, first: np.ndarray,
             t_end_s: np.ndarray, cell: float) -> tuple[dict, pd.DataFrame, np.ndarray]:
    ha = cell**2 / 1e4
    t = np.where(np.isnan(t), np.inf, t)
    reached = np.sort(t[np.isfinite(t)])
    n_ref = int(ref.sum())
    res: dict = {"run": name}

    t_last = float(t_end_s[-1])
    res["at_last_overpass"] = dict(t_h=t_last / 3600, area_ha=float((t <= t_last).sum() * ha),
                                   **scores(t <= t_last, ref))
    if len(reached) >= n_ref:
        t_eq = float(reached[n_ref - 1])
        res["at_reference_area"] = dict(t_h=t_eq / 3600, area_ha=float(n_ref * ha), **scores(t <= t_eq, ref))
    else:
        res["at_reference_area"] = None

    ov = overpass_agreement(np.where(np.isfinite(t), t, np.nan), first, t_end_s)
    ov.insert(0, "run", name)
    res["overpass_iou_mean"] = float(ov["iou"].mean())

    obs = np.isfinite(hi)
    err = signed_arrival_error(np.where(np.isfinite(t), t, np.nan), lo, hi)
    ok = obs & np.isfinite(err)
    e = err[ok] / 3600
    res["arrival_error_h"] = dict(
        cells_observed=int(obs.sum()), cells_unreached=int((obs & ~np.isfinite(t)).sum()),
        mae=float(np.abs(e).mean()), median_abs=float(np.median(np.abs(e))), mean_signed=float(e.mean()),
        frac_inside=float((e == 0).mean()), frac_late=float((e > 0).mean()), frac_early=float((e < 0).mean()))
    res["front_speed_m_min"] = ros_summary(front_speed_m_min(t, cell)[ref & np.isfinite(t)])
    return res, ov, err


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=Path, nargs="*",
                    default=None)
    ap.add_argument("--config", type=Path, default=ROOT / "config.yaml", help="fire config (default: Marmaris)")
    ap.add_argument("--out", type=Path, help="default: <fire_model.output>/validation")
    ap.add_argument("--window-h", type=float, default=50.0,
                    help="metric window: overpasses ending within this many hours of t0 (default 50)")
    a = ap.parse_args()

    cfg = load_config(a.config)
    FM = ROOT / cfg["fire_model"]["output"]
    VIIRS = processed_dir(cfg, "viirs_arrival")
    if a.runs is None:
        a.runs = [p for p in (FM / "arrival_constant_30m.tif", FM / "arrival_hourly_30m.tif") if p.exists()]
    if not a.runs:
        raise SystemExit("no arrival rasters; run scripts/run_fire_model.py first")
    a.out = a.out or FM / "validation"
    cell = float(cfg["grid"]["cell_size_m"])
    ref = read(processed_dir(cfg, "burned_area") / "ref_burn_fraction_30m.tif") >= \
        float(cfg["reference"]["burn_fraction_threshold"])
    lo, hi = read(VIIRS / "arrival_interval.tif", 3), read(VIIRS / "arrival_interval.tif", 4)
    first = read(VIIRS / "first_overpass.tif").astype(int)
    ovp = pd.read_csv(VIIRS / "overpasses.csv")
    t0 = pd.Timestamp(cfg["ignition"]["t0_utc"])
    t_end_s = ((pd.to_datetime(ovp["t_end_utc"]) - t0).dt.total_seconds()).to_numpy()

    k_max = window_k_max(t_end_s, a.window_h)
    t_run_end = float(t_end_s[k_max]) + 3600.0

    a.out.mkdir(parents=True, exist_ok=True)
    results, tables, errors = [], [], {}
    for path in a.runs:
        name = path.stem.replace("arrival_", "").replace("_30m", "")
        t = read(path)
        res, ov, err = evaluate(name, t, ref, lo, hi, first, t_end_s, cell)
        tw = np.where(np.isfinite(t) & (t <= t_run_end), t, np.inf)
        res["window"] = dict(k_max=k_max, t_end_h=float(t_end_s[k_max]) / 3600, t_run_end_h=t_run_end / 3600,
                             **window_metrics(tw, lo, hi, first, t_end_s, k_max, t_run_end, cell,
                                              float(ovp["cum_cells_ha"].iloc[1])))
        results.append(res)
        tables.append(ov)
        errors[name] = (t, err)
    head = read(FM / "spread_30m.tif", 1) if (FM / "spread_30m.tif").exists() else None
    summary = dict(
        t0_utc=str(cfg["ignition"]["t0_utc"]), reference_ha=float(ref.sum() * cell**2 / 1e4),
        milas_ros_m_min=dict(zip(("min", "max", "mean"), MILAS_ROS)),
        head_ros_t0_m_min=ros_summary(head[ref]) if head is not None else None,
        runs=results)
    (a.out / "metrics.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    pd.concat(tables).to_csv(a.out / "overpasses.csv", index=False)

    for r in results:
        A, E, F = r["at_last_overpass"], r["at_reference_area"], r["arrival_error_h"]
        print(f"[{r['run']}] last overpass ({A['t_h']:.0f} h): {A['area_ha']:.0f} ha, IoU {A['iou']:.3f} "
              f"(P {A['precision']:.2f}, R {A['recall']:.2f})")
        if E:
            print(f"  reference area reached at {E['t_h']:.1f} h: IoU {E['iou']:.3f}")
        print(f"  overpass IoU mean {r['overpass_iou_mean']:.3f}; arrival error MAE {F['mae']:.1f} h, "
              f"median {F['median_abs']:.1f} h, signed mean {F['mean_signed']:+.1f} h; inside {F['frac_inside']:.0%}, "
              f"late {F['frac_late']:.0%}, early {F['frac_early']:.0%}; unreached {F['cells_unreached']} cells")
        w = r["window"]
        print(f"  window k <= {w['k_max']} ({w['t_end_h']:.1f} h): MAE {w['mae_h']:.1f} h, bias {w['bias_h']:+.1f} h; "
              f"without k = 0: MAE {w['mae_after_k0_h']:.1f} h, bias {w['bias_after_k0_h']:+.1f} h "
              f"({w['cells_after_k0']} cells)")
        s = r["front_speed_m_min"]
        print(f"  front speed m/min: median {s['median']:.2f}, mean {s['mean']:.2f}, p90 {s['p90']:.1f}, "
              f"max {s['max']:.0f}; > 23.5: {s['frac_above_max']:.1%}")
    if head is not None:
        s = summary["head_ros_t0_m_min"]
        print(f"head ROS at t0 on reference cells, m/min: median {s['median']:.1f}, mean {s['mean']:.1f}, "
              f"p90 {s['p90']:.1f}; > 23.5: {s['frac_above_max']:.1%}")

    plot_growth(a.out / "growth.png", results, tables, ovp, t_end_s, summary["reference_ha"], errors, cell)
    for name, (t, err) in errors.items():
        plot_error(a.out / f"arrival_error_{name}.png", name, err, ref, cell, cfg)
    print(f"-> {a.out}")


def _style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(INK2)
    ax.tick_params(colors=INK2, labelcolor=INK)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def plot_growth(png, results, tables, ovp, t_end_s, ref_ha, errors, cell):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ha = cell**2 / 1e4
    th = t_end_s / 3600
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5), constrained_layout=True)
    hours = np.linspace(0, max(th[-1], 1) * 1.02, 400)
    for i, r in enumerate(results):
        t = errors[r["run"]][0]
        ts = np.sort(t[np.isfinite(t)]) / 3600
        area = np.searchsorted(ts, hours, side="right") * ha
        ax1.plot(hours, area, color=COLORS[i], lw=2)
        dy = 7 * (2 * i - len(results) + 1)               # spread end labels apart vertically
        ax1.annotate(f"model, {r['run']} wind", (hours[-1], area[-1]), xytext=(4, dy), textcoords="offset points",
                     va="center", color=INK, fontsize=9)
        ov = tables[i]
        ax2.plot(th, ov["iou"], color=COLORS[i], lw=2, marker="o", ms=5, mec="white", mew=1.5)
        k = int(ov["iou"].to_numpy().argmax())            # label each series at its peak
        ax2.annotate(f"{r['run']} wind, peak {ov['iou'].iloc[k]:.2f}", (th[k], ov["iou"].iloc[k]), xytext=(6, 6),
                     textcoords="offset points", color=INK, fontsize=9)
    ax1.plot(th, ovp["cum_cells_ha"], color=INK, lw=0, marker="o", ms=6, mec="white", mew=1.5)
    ax1.annotate("VIIRS (cumulative, clipped to reference)", (th[1], ovp["cum_cells_ha"].iloc[1]), xytext=(8, -4),
                 textcoords="offset points", color=INK, fontsize=9, va="top")
    ax1.axhline(ref_ha, color=INK2, lw=1, ls="--")
    ax1.annotate(f"reference burned area {ref_ha:,.0f} ha", (0, ref_ha), xytext=(2, 4), textcoords="offset points",
                 color=INK2, fontsize=9)
    ax1.set_xlabel("hours since ignition (t0)", color=INK)
    ax1.set_ylabel("burned area (ha)", color=INK)
    ax1.set_title("Burned area over time", color=INK, loc="left")
    ax2.set_xlabel("hours since ignition (VIIRS overpass times)", color=INK)
    ax2.set_ylabel("IoU, modelled vs VIIRS burned area", color=INK)
    ax2.set_ylim(0, 1)
    ax2.set_title("Agreement at each VIIRS overpass", color=INK, loc="left")
    for ax in (ax1, ax2):
        _style(ax)
        ax.set_xlim(0, hours[-1] * 1.18)
    fig.savefig(png, dpi=110)


def plot_error(png, name, err, ref, cell, cfg):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap

    g = cfg["grid"]
    x0, y1 = float(g["origin_x"]) / 1000, float(g["origin_y"]) / 1000
    nr, nc = err.shape
    extent = (x0, x0 + nc * cell / 1000, y1 - nr * cell / 1000, y1)
    cmap = LinearSegmentedColormap.from_list("div", ["#257de0", "#efefef", "#ec4647"])   # early - inside - late
    eh = err / 3600
    lim = 48
    fig, ax = plt.subplots(figsize=(9, 9), constrained_layout=True)
    im = ax.imshow(np.clip(eh, -lim, lim), extent=extent, origin="upper", cmap=cmap, vmin=-lim, vmax=lim,
                   interpolation="nearest")
    ax.contour(np.linspace(extent[0], extent[1], nc), np.linspace(extent[3], extent[2], nr), ref.astype(float),
               levels=[0.5], colors=INK2, linewidths=0.6)
    ax.set_title(f"Arrival-time error vs VIIRS, {name} wind (h, clipped at ±{lim})\n"
                 "blue: model early, red: model late, gray: inside the VIIRS interval; "
                 "white: not observed or not reached", color=INK, fontsize=10, loc="left")
    ax.set_xlabel("UTM 35N easting (km)", color=INK)
    ax.set_ylabel("northing (km)", color=INK)
    fig.colorbar(im, ax=ax, shrink=0.7, label="model minus nearer interval bound (h)")
    fig.savefig(png, dpi=110)


if __name__ == "__main__":
    main()
