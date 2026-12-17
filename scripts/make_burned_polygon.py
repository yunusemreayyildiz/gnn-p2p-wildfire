#!/usr/bin/env python3
"""Own burned-area polygon from Sentinel-2 dNBR (licence-clean replacement for the İTÜ layer).

Steps:
  1. NBR = (B8A - B12) / (B8A + B12) for the pre and post scenes from `fetch_data.py s2`;
     pixels are valid only if SCL is vegetation, bare soil or dark area (burn scars) in both scenes.
  2. dNBR offset: median dNBR of valid pixels far (> --far-m) from any VIIRS detection
     (unburned background, phenology); subtracted from dNBR.
  3. Burned = offset-corrected dNBR > --threshold. Default 0.1 = lower bound of "low severity"
     in Key & Benson (2006); chosen from the literature, not tuned against the İTÜ layer.
  4. Keep only 8-connected burned patches that touch a VIIRS detection footprint (removes
     agricultural and phenological false positives far from the fire).
  5. Same clean-up as the İTÜ reference (main.py, "fill_lt1ha"): drop patches < 1 ha, fill holes < 1 ha.

Paths default to the fire of --config (default config.yaml = Marmaris; e.g. configs/milas_2021.yaml).

Usage:
  python scripts/make_burned_polygon.py
  python scripts/make_burned_polygon.py --config configs/milas_2021.yaml
  python scripts/make_burned_polygon.py --threshold 0.15 --out data/processed/burned_area_t015
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import shapely

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
from fire_model.config import load_config, processed_dir, raw_dir  # noqa: E402
CRS = "EPSG:32635"
VALID_SCL = (2, 4, 5)   # dark area (burn scars), vegetation, bare soil; excludes water, cloud, shadow, no-data


def nbr(nir08: np.ndarray, swir22: np.ndarray) -> np.ndarray:
    nir08, swir22 = nir08.astype("float32"), swir22.astype("float32")
    with np.errstate(invalid="ignore", divide="ignore"):
        return (nir08 - swir22) / (nir08 + swir22)


def dnbr(pre: np.ndarray, post: np.ndarray, bands=("nir08", "swir16", "swir22", "scl")) -> np.ndarray:
    """dNBR from two (band, row, col) stacks in `bands` order; NaN where either scene is not valid land."""
    i = {b: k for k, b in enumerate(bands)}
    ok = np.isin(pre[i["scl"]], VALID_SCL) & np.isin(post[i["scl"]], VALID_SCL)
    d = nbr(pre[i["nir08"]], pre[i["swir22"]]) - nbr(post[i["nir08"]], post[i["swir22"]])
    return np.where(ok & np.isfinite(d), d, np.nan).astype("float32")


def keep_seeded(burned: np.ndarray, seed: np.ndarray) -> np.ndarray:
    """Keep 8-connected components of `burned` that overlap `seed` (both bool rasters)."""
    from scipy import ndimage

    lab, n = ndimage.label(burned, structure=np.ones((3, 3), bool))
    hit = np.unique(lab[seed & burned])
    return np.isin(lab, hit[hit > 0])


def clean_polygons(geom, min_ha: float = 1.0, hole_ha: float = 1.0):
    """Drop parts smaller than min_ha and fill holes smaller than hole_ha (areas in m² CRS units)."""
    parts = []
    for p in getattr(geom, "geoms", [geom]):
        if p.is_empty or p.area / 1e4 < min_ha:
            continue
        holes = [h for h in p.interiors if shapely.Polygon(h).area / 1e4 >= hole_ha]
        parts.append(shapely.Polygon(p.exterior, holes))
    return shapely.MultiPolygon(parts) if parts else shapely.MultiPolygon()


def main() -> None:
    import glob

    import geopandas as gpd
    import rasterio
    from rasterio.features import rasterize, shapes

    import make_viirs_arrival as va

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=ROOT / "config.yaml", help="fire config (default: Marmaris)")
    ap.add_argument("--s2", type=Path, help="default: <paths.raw>/s2")
    ap.add_argument("--firms", type=Path, help="default: <paths.raw>/firms")
    ap.add_argument("--out", type=Path, help="default: <paths.processed>/burned_area")
    ap.add_argument("--threshold", type=float, default=0.1, help="offset-corrected dNBR threshold (Key & Benson low severity)")
    ap.add_argument("--far-m", type=float, default=3000.0, help="distance from VIIRS detections for the offset sample")
    ap.add_argument("--min-ha", type=float, default=1.0)
    ap.add_argument("--hole-ha", type=float, default=1.0)
    a = ap.parse_args()
    cfg = load_config(a.config)
    a.s2 = a.s2 or raw_dir(cfg, "s2")
    a.firms = a.firms or raw_dir(cfg, "firms")
    a.out = a.out or processed_dir(cfg, "burned_area")

    pre_p, post_p = (sorted(glob.glob(str(a.s2 / f"s2_{x}_*.tif"))) for x in ("pre", "post"))
    if not pre_p or not post_p:
        raise SystemExit("run `python scripts/fetch_data.py s2` first")
    with rasterio.open(pre_p[-1]) as s:
        pre, T, shape, bands = s.read(), s.transform, s.shape, s.descriptions
        assert str(s.crs) == CRS
    with rasterio.open(post_p[0]) as s:
        post = s.read()
    d = dnbr(pre, post, bands)

    # VIIRS footprints (all confidences: this is only a seed / exclusion zone, not a timing product)
    det = va.load_firms(a.firms, ("n", "h", "l"))
    fp = shapely.union_all(va.footprints(det["x"].to_numpy(), det["y"].to_numpy(), det["scan"], det["track"]))
    seed = rasterize([(fp, 1)], out_shape=shape, transform=T, fill=0, dtype="uint8").astype(bool)
    near = rasterize([(fp.buffer(a.far_m), 1)], out_shape=shape, transform=T, fill=0, dtype="uint8").astype(bool)
    offset = float(np.nanmedian(d[~near]))
    dc = d - offset

    burned = np.nan_to_num(dc, nan=-9) > a.threshold
    kept = keep_seeded(burned, seed)
    geom = shapely.union_all([shapely.geometry.shape(g) for g, v in
                              shapes(kept.astype("uint8"), mask=kept, transform=T, connectivity=8) if v == 1])
    geom = clean_polygons(geom, a.min_ha, a.hole_ha)

    a.out.mkdir(parents=True, exist_ok=True)
    pre_date, post_date = Path(pre_p[-1]).stem.split("_")[-1], Path(post_p[0]).stem.split("_")[-1]
    with rasterio.open(a.out / "dnbr_20m.tif", "w", driver="GTiff", height=shape[0], width=shape[1], count=1,
                       dtype="float32", crs=CRS, transform=T, nodata=np.nan, compress="deflate", tiled=True) as dst:
        dst.write(dc, 1)
        dst.update_tags(description="offset-corrected dNBR = NBR_pre - NBR_post - offset",
                        pre=pre_date, post=post_date, offset=f"{offset:.4f}")
    attrs = {"source": ["Sentinel-2 L2A dNBR (own)"], "pre": [pre_date], "post": [post_date],
             "threshold": [a.threshold], "offset": [round(offset, 4)], "min_ha": [a.min_ha],
             "hole_ha": [a.hole_ha], "area_ha": [round(geom.area / 1e4, 1)]}
    gpd.GeoDataFrame(attrs, geometry=[geom], crs=CRS).to_file(a.out / "s2_burned_2021.gpkg", driver="GPKG")

    print(f"scenes {pre_date} -> {post_date}; valid land {np.isfinite(d).mean():.3f} of AOI")
    print(f"offset (median dNBR > {a.far_m:.0f} m from VIIRS) = {offset:+.4f}")
    px_ha = abs(T.a * T.e) / 1e4
    print(f"dNBR > {a.threshold}: {burned.sum() * px_ha:.0f} ha; seeded by VIIRS: {kept.sum() * px_ha:.0f} ha; "
          f"polygon after clean-up: {geom.area / 1e4:.0f} ha, {len(geom.geoms)} part(s)")
    refs = [("EFFIS", raw_dir(cfg, "effis") / f"effis_{cfg['event']['name']}.gpkg")]
    if cfg["event"]["id"] == "MAR2021":
        refs.insert(0, ("ITU", ROOT / "data/marmaris_2021.geojson"))
    for name, p in refs:
        if p.exists():
            r = shapely.union_all(gpd.read_file(p).to_crs(CRS).geometry.to_numpy())
            inter, uni = geom.intersection(r).area, geom.union(r).area
            print(f"vs {name:5s} ({r.area / 1e4:6.0f} ha): IoU {inter / uni:.3f}, "
                  f"own-only {(geom.area - inter) / 1e4:5.0f} ha, {name}-only {(r.area - inter) / 1e4:5.0f} ha")
    print(f"-> {a.out}")


if __name__ == "__main__":
    main()
