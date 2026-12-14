# make_ref_raster.py
# Referans yanık poligonunu config ızgarasında 30 m yanık oranı rasterına çevirir.
# Girdi: --config (varsayılan config.yaml = Marmaris; ör. configs/milas_2021.yaml) -> reference.path, grid
# Çıktı: <paths.processed>/burned_area/ref_burn_fraction_30m.tif
#   python scripts/make_ref_raster.py
#   python scripts/make_ref_raster.py --config configs/milas_2021.yaml
import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fire_model.config import load_config, processed_dir  # noqa: E402

SUB = 3                              # alt örnekleme: 30 m / 10 m (poligon vektör, çözünürlükten bağımsız)


def main() -> None:
    import geopandas as gpd
    import rasterio
    from rasterio.features import rasterize
    from rasterio.transform import from_origin

    ap = argparse.ArgumentParser(description="Referans yanık poligonu -> 30 m yanık oranı rasterı")
    ap.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    a = ap.parse_args()
    cfg = load_config(a.config)
    grid, refcfg = cfg["grid"], cfg["reference"]
    if not grid:
        raise SystemExit(f"{a.config}: grid is not set")
    out = processed_dir(cfg, "burned_area") / "ref_burn_fraction_30m.tif"

    cell = float(grid["cell_size_m"])   # model hücresi (m)
    crs = grid["crs"]
    x0, y1 = float(grid["origin_x"]), float(grid["origin_y"])   # sol üst köşe
    nrow, ncol = int(grid["nrows"]), int(grid["ncols"])

    ref = gpd.read_file(ROOT / refcfg["path"]).to_crs(crs)
    minx, miny, maxx, maxy = ref.total_bounds
    if minx < x0 or maxx > x0 + ncol * cell or miny < y1 - nrow * cell or maxy > y1:
        raise SystemExit("referans poligon config ızgarasının dışına taşıyor")

    # 10 m'de rasterize
    fine = cell / SUB
    mask = rasterize([(g, 1) for g in ref.geometry], out_shape=(nrow * SUB, ncol * SUB),
                     transform=from_origin(x0, y1, fine, fine), fill=0, dtype="uint8")

    # 30 m'ye kapsama oranı (hücre içi yanık piksel yüzdesi)
    frac = mask.reshape(nrow, SUB, ncol, SUB).mean(axis=(1, 3)).astype("float32")

    out.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(out, "w", driver="GTiff", height=nrow, width=ncol, count=1, dtype="float32",
                       crs=crs, transform=from_origin(x0, y1, cell, cell), nodata=-1) as dst:
        dst.write(frac, 1)
        dst.update_tags(reference=refcfg["source"], reference_path=str(refcfg["path"]))

    print("Referans:", refcfg["path"])
    print("Izgara:", nrow, "x", ncol, "| origin:", x0, y1)
    print("Yanık alan (ha), kapsama toplamı:", frac.sum() * cell**2 / 1e4)
    for t in (0.3, 0.5, 0.7):
        print(f"eşik {t}: {(frac >= t).sum()} hücre, {(frac >= t).sum() * cell**2 / 1e4:.0f} ha")
    print("->", out)


def iou(sim, ref_bool):
    """sim, ref_bool: aynı şekilde bool dizileri."""
    inter = np.logical_and(sim, ref_bool).sum()
    union = np.logical_or(sim, ref_bool).sum()
    return inter / union if union else np.nan


if __name__ == "__main__":
    main()
