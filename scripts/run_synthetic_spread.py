#!/usr/bin/env python3
"""Synthetic fire spread runs: quick-look plot of arrival-time contours (fire-model-roadmap.md, phase 1).

Four 6 x 6 km worlds on 30 m cells, one fuel model, Scott & Burgan D1L1 moisture, point ignition:
  a) flat, no wind                       -> circle
  b) flat, constant wind                 -> ellipse; dashed: exact ellipse from the ignition at the rear focus
  c) uniform 20° slope facing south      -> faster upslope (north)
  d) wind + non-burnable road with a gap, and a lake downwind of the ignition

Outputs (default data/synthetic/): spread_quicklook.png and spread_runs.npz (arrival times in s, inf = unburnt).

Usage:
  python scripts/run_synthetic_spread.py
  python scripts/run_synthetic_spread.py --fuel SH5 --wind 4 --wind-from 250 --radius 2
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fire_model.rothermel import Moisture, load_fuel_models  # noqa: E402
from fire_model.spread import arrival_time, ros_in_direction, surface_fire_grid  # noqa: E402

N = 201
CELL = 30.0
NICE_MIN = (5, 10, 15, 20, 30, 60, 120, 180, 240, 360, 480, 720, 1440, 2880)


def run(codes, models, moisture, ign, radius, **weather):
    ros, dmax, lb = surface_fire_grid(codes, models, moisture, **weather)
    return arrival_time(ros, dmax, lb, CELL, [ign], radius), ros, dmax, lb


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "data/synthetic")
    ap.add_argument("--fuel", default="TU5")
    ap.add_argument("--wind", type=float, default=3.0, help="midflame wind (m/s)")
    ap.add_argument("--wind-from", type=float, default=250.0, help="degrees, direction the wind blows from")
    ap.add_argument("--slope", type=float, default=20.0, help="degrees, panel c")
    ap.add_argument("--radius", type=int, default=4, help="stencil radius (4 = 48 neighbours)")
    ap.add_argument("--step-min", type=float, default=None, help="contour interval (min); default: per panel")
    a = ap.parse_args()

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    models = load_fuel_models()
    if a.fuel not in models:
        raise SystemExit(f"unknown fuel {a.fuel}; choose from {sorted(models)}")
    moist = Moisture.scott_burgan(1, 1)
    codes = np.full((N, N), a.fuel)
    c = N // 2
    rr, cc = np.mgrid[:N, :N]

    head_wind = (a.wind_from + 180.0) % 360.0
    hr, hc = -math.cos(math.radians(head_wind)), math.sin(math.radians(head_wind))   # downwind step in (row, col)
    back = (round(c - 40 * hr), round(c - 40 * hc))

    # d) road: one-cell diagonal line with a gap; lake: disc 900 m downwind of the ignition, clear of the road,
    #    so the fire has to split around it and leaves a shadow behind it
    codes_d = codes.copy()
    road = (rr - cc == -20) & (np.abs(rr - 70) > 3)
    codes_d[road] = "NB"
    codes_d[np.hypot(rr - (back[0] + 30 * hr), cc - (back[1] + 30 * hc)) < 12] = "NB"
    runs = {
        "a": ("a) flat, no wind", *run(codes, models, moist, (c, c), a.radius)),
        "b": (f"b) wind {a.wind:g} m/s from {a.wind_from:g}°", *run(codes, models, moist, back, a.radius,
                                                                   wind_m_s=a.wind, wind_from_deg=a.wind_from)),
        "c": (f"c) {a.slope:g}° slope facing south", *run(codes, models, moist, (c, c), a.radius,
                                                         slope_deg=a.slope, aspect_deg=180.0)),
        "d": ("d) wind + road (gap) + lake", *run(codes_d, models, moist, back, a.radius,
                                                   wind_m_s=a.wind, wind_from_deg=a.wind_from)),
    }

    extent = (0, N * CELL / 1000, 0, N * CELL / 1000)   # km, north up
    x = (np.arange(N) + 0.5) * CELL / 1000
    y = (N - np.arange(N) - 0.5) * CELL / 1000
    fig, axes = plt.subplots(2, 2, figsize=(12, 11), constrained_layout=True)
    for ax, (key, (title, t, ros, dmax, lb)) in zip(axes.flat, runs.items()):
        # show the fire until it first touches the grid edge; ~8 contours at a round interval
        edge = np.concatenate([t[0], t[-1], t[:, 0], t[:, -1]])
        t_show = np.min(edge[np.isfinite(edge)]) / 60
        step = a.step_min or next(v for v in NICE_MIN if v >= t_show / 8)
        levels = np.arange(step, t_show + 1e-9, step)
        tm = np.where(np.isfinite(t) & (t / 60 <= t_show), t / 60, np.nan)
        im = ax.imshow(tm, extent=extent, origin="upper", cmap="inferno_r", vmin=0, vmax=t_show)
        # black on the light (early) part of inferno_r, white on the dark (late) part
        ax.contour(x, y, tm, levels=levels, colors=["k" if v < 0.55 * t_show else "w" for v in levels],
                   linewidths=0.6)
        nb = ros == 0
        if nb.any():
            ax.imshow(np.where(nb, 1.0, np.nan), extent=extent, origin="upper", cmap="Blues", vmin=0, vmax=1.5)
        ign = tuple(np.argwhere(t == 0)[0])
        ax.plot(x[ign[1]], y[ign[0]], "c*", ms=12)
        if key == "b":   # exact ellipse (ignition at the rear focus) at the last contour
            az = np.linspace(0, 360, 361)
            r = ros_in_direction(ros[ign], dmax[ign], lb[ign], az) * levels[-1] * 60 / 1000
            ax.plot(x[ign[1]] + r * np.sin(np.radians(az)), y[ign[0]] + r * np.cos(np.radians(az)), "c--", lw=1.5,
                    label=f"exact ellipse at {levels[-1]:g} min")
            ax.legend(loc="lower right", fontsize=8)
        ax.set_xlim(extent[:2])
        ax.set_ylim(extent[2:])
        ax.set_title(f"{title}\nLB {lb[ign]:.2f}, head ROS {ros[ign] * 60:.1f} m/min; contours every {step:g} min",
                     fontsize=10)
        ax.set_xlabel("km east")
        ax.set_ylabel("km north")
        fig.colorbar(im, ax=ax, shrink=0.8, label="arrival time (min)")
    fig.suptitle(f"{a.fuel}, D1L1, {CELL:g} m cells, stencil radius {a.radius}")

    a.out.mkdir(parents=True, exist_ok=True)
    png = a.out / "spread_quicklook.png"
    fig.savefig(png, dpi=110)
    np.savez_compressed(a.out / "spread_runs.npz", **{k: v[1] for k, v in runs.items()})
    print("->", png)
    for k, (title, t, *_) in runs.items():
        burnt = np.isfinite(t)
        print(f"  {title}: {burnt.sum() * CELL**2 / 1e4:.0f} ha reached, max {np.max(t[burnt]) / 3600:.1f} h")


if __name__ == "__main__":
    main()
