#!/usr/bin/env python3
"""Interval-censored fire arrival times from VIIRS 375 m detections (data-sources.md, 2.1).

Method (after Coşkuner & Bilgili 2022):
  1. Keep nominal/high confidence detections.
  2. Group detections into overpasses: acquisitions (S-NPP, NOAA-20) less than `gap` apart are chained
     into one overpass k, timed at its last acquisition t_k.
  3. Cumulative burned mask M_k = M_{k-1} ∪ concave_hull(all pixel footprints up to k).
     Footprint = scan x track rectangle (km) centred on the detection, axis-aligned in EPSG:32635
     (approximation: the VIIRS scan direction is roughly east-west at this latitude).
  4. A grid cell whose centre first falls in M_k has arrival time in (t_{k-1}, t_k].
     For k = 0 the lower bound is open (NaN): ignition time is not fixed yet.
  5. arrival_error(): 0 inside the interval, otherwise distance to the nearer bound.

Times are UTC epoch seconds, plus seconds from ignition when t = 0 is known: ignition.t0_utc in config.yaml
(provisional, see data-sources.md 2.2) or --t0; --t0 none writes epoch bands only.

Usage:
  python scripts/make_viirs_arrival.py                       # defaults: data/raw/firms -> data/processed/viirs_arrival
  python scripts/make_viirs_arrival.py --t0 2021-07-29T09:00Z --hull-ratio 0.2
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import shapely

ROOT = Path(__file__).resolve().parent.parent
CRS = "EPSG:32635"


# ------------------------------------------------------------------ detections
def load_firms(firms_dir: Path, keep: tuple[str, ...] = ("n", "h")) -> pd.DataFrame:
    """All FIRMS VIIRS CSVs in a folder -> one table with UTC time and UTM x/y (m)."""
    import geopandas as gpd

    frames = [pd.read_csv(f) for f in sorted(firms_dir.glob("*.csv"))]
    frames = [f for f in frames if len(f)]
    if not frames:
        raise SystemExit(f"no detections in {firms_dir}")
    df = pd.concat(frames, ignore_index=True).drop_duplicates()
    df = df[df["confidence"].astype(str).isin(keep)].copy()
    df["t_utc"] = pd.to_datetime(
        df["acq_date"] + " " + df["acq_time"].astype(int).astype(str).str.zfill(4),
        format="%Y-%m-%d %H%M", utc=True)
    pts = gpd.GeoSeries(gpd.points_from_xy(df["longitude"], df["latitude"]), crs=4326).to_crs(CRS)
    df["x"], df["y"] = pts.x.to_numpy(), pts.y.to_numpy()
    return df.sort_values("t_utc").reset_index(drop=True)


def assign_overpasses(t_utc: pd.Series, gap_min: float = 60.0) -> np.ndarray:
    """Overpass index per detection: chain acquisition times that are <= gap_min apart."""
    times = np.sort(t_utc.unique())
    k_of_time, k = {}, 0
    for i, t in enumerate(times):
        if i and (t - times[i - 1]) > np.timedelta64(int(gap_min * 60), "s"):
            k += 1
        k_of_time[t] = k
    return t_utc.map(k_of_time).to_numpy()


def footprints(x, y, scan_km, track_km) -> np.ndarray:
    """Axis-aligned scan x track rectangles (array of shapely polygons) centred on the points."""
    hx, hy = np.asarray(scan_km) * 500.0, np.asarray(track_km) * 500.0
    return shapely.box(x - hx, y - hy, x + hx, y + hy)


# ------------------------------------------------------------------ masks
@dataclass
class Overpass:
    k: int
    t_start: pd.Timestamp
    t_end: pd.Timestamp
    satellites: str
    n_det: int
    mask: shapely.Geometry          # cumulative burned mask up to and including k


def cumulative_masks(df: pd.DataFrame, hull_ratio: float = 0.3) -> list[Overpass]:
    """Cumulative burned masks per overpass (df needs columns k, t_utc, x, y, scan, track, satellite)."""
    out: list[Overpass] = []
    fp_all = footprints(df["x"].to_numpy(), df["y"].to_numpy(), df["scan"], df["track"])
    prev = shapely.Polygon()
    for k, g in df.groupby("k", sort=True):
        upto = shapely.union_all(fp_all[df["k"].to_numpy() <= k])
        hull = shapely.concave_hull(upto, ratio=hull_ratio) if hull_ratio < 1 else shapely.convex_hull(upto)
        mask = shapely.union_all([prev, upto, hull])
        out.append(Overpass(int(k), g["t_utc"].min(), g["t_utc"].max(),
                            "+".join(sorted(g["satellite"].astype(str).unique())), len(g), mask))
        prev = mask
    return out


# ------------------------------------------------------------------ grid
@dataclass(frozen=True)
class Grid:
    origin_x: float     # upper-left corner
    origin_y: float
    cell: float
    nrows: int
    ncols: int

    @property
    def transform(self):
        from rasterio.transform import from_origin
        return from_origin(self.origin_x, self.origin_y, self.cell, self.cell)

    @classmethod
    def from_config(cls, cfg: dict) -> "Grid":
        g = cfg["grid"]
        if not g:
            raise SystemExit("grid is not set in the config")
        if g["crs"] != CRS:
            raise SystemExit(f"grid CRS {g['crs']} != {CRS}")
        return cls(float(g["origin_x"]), float(g["origin_y"]), float(g["cell_size_m"]),
                   int(g["nrows"]), int(g["ncols"]))


def first_overpass_index(overpasses: list[Overpass], grid: Grid) -> np.ndarray:
    """int16 raster: index k of the first mask covering the cell centre, -1 if never covered."""
    from rasterio.features import rasterize

    first = np.full((grid.nrows, grid.ncols), -1, dtype="int16")
    for op in overpasses:
        inside = rasterize([(op.mask, 1)], out_shape=first.shape, transform=grid.transform,
                           fill=0, dtype="uint8").astype(bool)
        first[inside & (first < 0)] = op.k
    return first


def interval_bounds(first: np.ndarray, t_end_epoch: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(lo, hi) epoch-second rasters from the first-overpass raster; NaN where unbounded/unburned."""
    lo = np.full(first.shape, np.nan)
    hi = np.full(first.shape, np.nan)
    burned = first >= 0
    hi[burned] = t_end_epoch[first[burned]]
    later = first >= 1
    lo[later] = t_end_epoch[first[later] - 1]
    return lo, hi


def close_first_interval(lo: np.ndarray, first: np.ndarray, t0_epoch: float) -> np.ndarray:
    """With a known ignition time, cells first seen at k = 0 arrived in (t0, t_0]: set their lower bound to t0."""
    lo = lo.copy()
    lo[first == 0] = t0_epoch
    return lo


# ------------------------------------------------------------------ metrics
def arrival_error(t_model, lo, hi) -> np.ndarray:
    """Interval-censored error (same units as inputs): 0 if lo < t <= hi, else distance to the nearer bound.

    lo = NaN means no lower bound. NaN where t_model or hi is NaN (not reached / not observed burned);
    count those cells separately.
    """
    t, lo, hi = (np.asarray(a, dtype=float) for a in (t_model, lo, hi))
    lo = np.where(np.isnan(lo), -np.inf, lo)
    err = np.where(t > hi, t - hi, np.where(t <= lo, lo - t, 0.0))
    return np.where(np.isnan(t) | np.isnan(hi), np.nan, err)


def overpass_agreement(t_model, first: np.ndarray, t_end_epoch: np.ndarray) -> pd.DataFrame:
    """Burned/unburned agreement at each overpass time: IoU of model (t_model <= t_k) vs observed (first <= k)."""
    t = np.asarray(t_model, dtype=float)
    rows = []
    for k, tk in enumerate(t_end_epoch):
        model = ~np.isnan(t) & (t <= tk)
        obs = (first >= 0) & (first <= k)
        union = (model | obs).sum()
        rows.append({"k": k, "t_end_epoch": tk, "iou": (model & obs).sum() / union if union else np.nan,
                     "obs_cells": int(obs.sum()), "model_cells": int(model.sum())})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ main
def main() -> None:
    import geopandas as gpd
    import rasterio

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=ROOT / "config.yaml", help="fire config (default: Marmaris)")
    ap.add_argument("--firms", type=Path, help="default: <paths.raw>/firms")
    ap.add_argument("--out", type=Path, help="default: <paths.processed>/viirs_arrival")
    ap.add_argument("--gap-min", type=float, default=60.0, help="max gap between acquisitions of one overpass")
    ap.add_argument("--hull-ratio", type=float, default=0.3, help="shapely concave_hull ratio (1 = convex)")
    ap.add_argument("--keep-low", action="store_true", help="also keep low-confidence detections")
    ap.add_argument("--t0", help="ignition time (UTC, ISO 8601); also writes seconds from ignition "
                                 "(default: ignition.t0_utc in --config; 'none' to skip)")
    # Default = reference.path in config.yaml, the same polygon as the IoU reference, so both metrics agree
    # on which cells burned (currently our own Sentinel-2 dNBR polygon from make_burned_polygon.py).
    ap.add_argument("--reference", type=Path, default=None,
                    help="final burned perimeter used for clipping and the summary (default: reference.path in --config)")
    ap.add_argument("--no-clip", dest="clip", action="store_false",
                    help="keep the raw VIIRS masks (by default they are clipped to --reference: footprints and "
                         "hulls over-cover, and arrival intervals only mean something in cells that burned)")
    a = ap.parse_args()
    import sys
    sys.path.insert(0, str(ROOT))
    from fire_model.config import load_config, processed_dir, raw_dir
    cfg = load_config(a.config)
    a.firms = a.firms or raw_dir(cfg, "firms")
    a.out = a.out or processed_dir(cfg, "viirs_arrival")
    if a.reference is None:
        a.reference = ROOT / cfg["reference"]["path"]
    if a.t0 is None:
        a.t0 = (cfg.get("ignition") or {}).get("t0_utc")
    elif a.t0.lower() == "none":
        a.t0 = None
    if a.clip and not a.reference.exists():
        raise SystemExit(f"{a.reference} not found: run `python scripts/make_burned_polygon.py` first")

    df = load_firms(a.firms, ("n", "h", "l") if a.keep_low else ("n", "h"))
    df["k"] = assign_overpasses(df["t_utc"], a.gap_min)
    ops = cumulative_masks(df, a.hull_ratio)
    if a.clip:
        ref_geom = shapely.union_all(gpd.read_file(a.reference).to_crs(CRS).geometry.to_numpy())
        for op in ops:
            op.mask = shapely.intersection(op.mask, ref_geom)
    grid = Grid.from_config(cfg)
    t_end = np.array([op.t_end.timestamp() for op in ops])
    first = first_overpass_index(ops, grid)
    lo, hi = interval_bounds(first, t_end)
    t0 = None
    if a.t0:
        ts0 = pd.Timestamp(a.t0)
        t0 = (ts0.tz_convert("UTC") if ts0.tzinfo else ts0.tz_localize("UTC")).timestamp()
        if t0 >= t_end[0]:
            raise SystemExit(f"--t0 {a.t0} is not before the first overpass ({ops[0].t_end})")
        lo = close_first_interval(lo, first, t0)

    a.out.mkdir(parents=True, exist_ok=True)
    prof = dict(driver="GTiff", height=grid.nrows, width=grid.ncols, crs=CRS, transform=grid.transform,
                compress="deflate", tiled=True)
    with rasterio.open(a.out / "first_overpass.tif", "w", count=1, dtype="int16", nodata=-1, **prof) as d:
        d.write(first, 1)
    bands, names = [lo, hi], ["t_lo_utc_epoch_s", "t_hi_utc_epoch_s"]
    if t0 is not None:
        bands += [lo - t0, hi - t0]
        names += ["t_lo_s_from_ignition", "t_hi_s_from_ignition"]
    with rasterio.open(a.out / "arrival_interval.tif", "w", count=len(bands), dtype="float64",
                       nodata=np.nan, **prof) as d:
        for i, b in enumerate(bands, 1):
            d.write(b, i)
        d.descriptions = tuple(names)
        d.update_tags(method="data-sources.md 2.1; interval (lo, hi]; lo NaN = open (first overpass)",
                      gap_min=a.gap_min, hull_ratio=a.hull_ratio, keep_low=a.keep_low, t0=a.t0 or "unset",
                      clipped_to=a.reference.name if a.clip else "none")

    cell_ha = grid.cell ** 2 / 1e4
    table = pd.DataFrame([{
        "k": op.k, "t_start_utc": op.t_start.isoformat(), "t_end_utc": op.t_end.isoformat(),
        "satellites": op.satellites, "n_detections": op.n_det,
        "mask_area_ha": round(op.mask.area / 1e4, 1),
        "new_cells": int((first == op.k).sum()), "cum_cells_ha": round(float(((first >= 0) & (first <= op.k)).sum() * cell_ha), 1),
    } for op in ops])
    table.to_csv(a.out / "overpasses.csv", index=False)
    gpd.GeoDataFrame(table, geometry=[op.mask for op in ops], crs=CRS).to_file(
        a.out / "cumulative_masks.gpkg", driver="GPKG")

    print(table.to_string(index=False))
    print(f"\n{len(df)} detections, {len(ops)} overpasses -> {a.out}")
    burned = first >= 0
    print(f"burned cells: {burned.sum()} ({burned.sum() * cell_ha:.0f} ha); "
          f"k=0 cells: {(first == 0).sum()} " + ("(lower bound = t0)" if t0 is not None else "(open lower bound, no --t0)"))
    width_h = (hi - lo)[np.isfinite(hi - lo)] / 3600
    if width_h.size:
        print(f"interval width (h): median {np.median(width_h):.1f}, max {width_h.max():.1f}")
    if a.reference.exists():
        from rasterio.features import rasterize
        ref = gpd.read_file(a.reference).to_crs(CRS)
        r = rasterize([(g, 1) for g in ref.geometry], out_shape=first.shape, transform=grid.transform,
                      fill=0, dtype="uint8").astype(bool)
        print(f"final VIIRS mask vs {a.reference.name}: IoU {(burned & r).sum() / (burned | r).sum():.3f}, "
              f"VIIRS-only {(burned & ~r).sum() * cell_ha:.0f} ha, reference-only {(r & ~burned).sum() * cell_ha:.0f} ha")


if __name__ == "__main__":
    main()
