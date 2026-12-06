#!/usr/bin/env python3
"""Marmaris 2021 v0 fire run: inputs on the config.yaml grid -> Rothermel -> arrival-time GeoTIFF.

Uncalibrated, constant weather (fire-model-roadmap.md, phase 2). Settings: config.yaml `fire_model`.

Outputs (config `fire_model.output`, default data/processed/fire_model/):
  inputs_30m.tif     band 1 elevation (m), 2 slope (deg), 3 aspect (deg, downslope), 4 land-cover class
  fuel_30m.tif       fuel model number (Scott & Burgan, e.g. 165 = TU5; 0 = non-burnable)
  spread_30m.tif     band 1 head ROS (m/min), 2 direction of max spread (deg), 3 length-to-breadth ratio
  arrival_30m.tif    arrival time (s from ignition), NaN = never reached
  quicklook.png      arrival time (h) with the reference burned-area outline
A shape-only preview is printed: IoU with the reference at the time the modelled area equals the reference
area. It is not the validation (phase 5: VIIRS arrival intervals, timing).

Usage:
  python scripts/run_fire_model.py
  python scripts/run_fire_model.py --waf 0.3 --moisture 2 2 --lookup my_lookup.csv
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fire_model.inputs import (Grid, majority_to_grid, map_fuel, read_fuel_lookup, slope_aspect,  # noqa: E402
                               warp_to_grid, wind_at)
from fire_model.rothermel import Moisture, load_fuel_models  # noqa: E402
from fire_model.spread import arrival_time, surface_fire_grid  # noqa: E402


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
    ap.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    ap.add_argument("--waf", type=float, help="wind adjustment factor (default: config)")
    ap.add_argument("--moisture", type=int, nargs=2, metavar=("DEAD", "LIVE"), help="Scott & Burgan scenario 1-4")
    ap.add_argument("--lookup", type=Path, help="land cover -> fuel CSV (default: config)")
    ap.add_argument("--radius", type=int, help="stencil radius (default: config)")
    ap.add_argument("--rebuild", action="store_true", help="re-warp DEM and land cover")
    a = ap.parse_args()

    cfg = yaml.safe_load(a.config.read_text(encoding="utf-8"))
    fm = cfg["fire_model"]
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

    waf = a.waf if a.waf is not None else float(fm["wind_adjustment_factor"])
    ws10, wd10 = wind_at(ROOT / fm["wind_source"], 0.0)
    dead, live = a.moisture or fm["moisture_scenario"]
    moisture = Moisture.scott_burgan(dead, live)
    print(f"wind at t0: {ws10:.2f} m/s (10 m) from {wd10:.0f}°, WAF {waf} -> midflame {waf * ws10:.2f} m/s; "
          f"moisture D{dead}L{live}")

    ros, dmax, lb = surface_fire_grid(codes, models, moisture, wind_m_s=waf * ws10, wind_from_deg=wd10,
                                      slope_deg=slope, aspect_deg=aspect)
    write_tif(out / "spread_30m.tif", grid, [(ros * 60).astype("float32"), dmax.astype("float32"),
                                             lb.astype("float32")])
    burn = ros > 0
    print(f"head ROS (m/min) on burnable cells: median {np.median(ros[burn]) * 60:.1f}, "
          f"p90 {np.percentile(ros[burn], 90) * 60:.1f}; LB median {np.median(lb[burn]):.2f}")

    ip = cfg["ignition"]["point"]
    ign = grid.cell_of(ip["x"], ip["y"])
    if not burn[ign]:
        raise SystemExit(f"ignition cell {ign} is not burnable (land cover {lc[ign]}, fuel {codes[ign]})")
    radius = a.radius or int(fm["stencil_radius"])
    t = arrival_time(ros, dmax, lb, grid.cell_size_m, [ign], radius)
    write_tif(out / "arrival_30m.tif", grid, [np.where(np.isfinite(t), t, np.nan).astype("float32")],
              nodata=float("nan"), t0_utc=cfg["ignition"]["t0_utc"], ignition_cell=ign, waf=waf,
              moisture=f"D{dead}L{live}", wind_10m=f"{ws10:.2f} m/s from {wd10:.0f}", stencil_radius=radius,
              fuel_lookup=lookup_path.name, status="v0, uncalibrated, constant weather")
    print(f"arrival: -> {(out / 'arrival_30m.tif').relative_to(ROOT)}")

    preview(cfg, grid, t, ign, out)


def preview(cfg: dict, grid: Grid, t: np.ndarray, ign, out: Path) -> None:
    import rasterio

    ref_path = ROOT / "data/processed/burned_area/ref_burn_fraction_30m.tif"
    ref = None
    if ref_path.exists():
        with rasterio.open(ref_path) as src:
            ref = src.read(1) >= float(cfg["reference"]["burn_fraction_threshold"])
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
        print(f"preview: no {ref_path.relative_to(ROOT)} (run scripts/make_ref_raster.py)")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    x, y = grid.centres()
    xk, yk = x / 1000, y / 1000
    extent = (xk[0] - 0.015, xk[-1] + 0.015, yk[-1] - 0.015, yk[0] + 0.015)
    th = np.where(np.isfinite(t), t / 3600, np.nan)
    vmax = min(np.nanmax(th), 72)
    fig, ax = plt.subplots(figsize=(10, 10), constrained_layout=True)
    im = ax.imshow(np.where(th <= vmax, th, np.nan), extent=extent, origin="upper", cmap="inferno_r", vmin=0, vmax=vmax)
    ax.contour(xk, yk, th, levels=[1, 3, 6, 12, 24, 48], colors="k", linewidths=0.7)
    if ref is not None:
        ax.contour(xk, yk, ref.astype(float), levels=[0.5], colors="c", linewidths=1.2)
    ax.plot(xk[ign[1]], yk[ign[0]], "c*", ms=14)
    ax.set_xlabel("UTM 35N easting (km)")
    ax.set_ylabel("northing (km)")
    ax.set_title("Marmaris 2021, v0 (uncalibrated, constant weather): arrival time (h)\n"
                 "black: 1, 3, 6, 12, 24, 48 h; cyan: reference burned area (own Sentinel-2 dNBR)")
    fig.colorbar(im, ax=ax, shrink=0.7, label="arrival time (h)")
    fig.savefig(out / "quicklook.png", dpi=110)
    print(f"quick-look: -> {(out / 'quicklook.png').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
