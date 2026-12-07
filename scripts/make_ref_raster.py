# make_ref_raster.py
# Referans yanık poligonunu config.yaml ızgarasında 30 m yanık oranı rasterına çevirir.
# Girdi: config.yaml -> reference.path (varsayılan: kendi Sentinel-2 dNBR poligonumuz)
# Çıktı: data/processed/burned_area/ref_burn_fraction_30m.tif
from pathlib import Path

import numpy as np
import geopandas as gpd
import rasterio
import yaml
from rasterio.features import rasterize
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "processed" / "burned_area" / "ref_burn_fraction_30m.tif"
cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
grid, refcfg = cfg["grid"], cfg["reference"]

CELL = float(grid["cell_size_m"])   # model hücresi (m)
SUB = 3                              # alt örnekleme: 30 m / 10 m (poligon vektör, çözünürlükten bağımsız)
CRS = grid["crs"]
x0, y1 = float(grid["origin_x"]), float(grid["origin_y"])   # sol üst köşe
nrow, ncol = int(grid["nrows"]), int(grid["ncols"])

ref = gpd.read_file(ROOT / refcfg["path"]).to_crs(CRS)
minx, miny, maxx, maxy = ref.total_bounds
if minx < x0 or maxx > x0 + ncol * CELL or miny < y1 - nrow * CELL or maxy > y1:
    raise SystemExit("referans poligon config.yaml ızgarasının dışına taşıyor")

# 10 m'de rasterize
fine = CELL / SUB
fine_transform = from_origin(x0, y1, fine, fine)
shapes = [(g, 1) for g in ref.geometry]
mask = rasterize(shapes, out_shape=(nrow * SUB, ncol * SUB),
                 transform=fine_transform, fill=0, dtype="uint8")

# 30 m'ye kapsama oranı (hücre içi yanık piksel yüzdesi)
frac = mask.reshape(nrow, SUB, ncol, SUB).mean(axis=(1, 3)).astype("float32")

transform = from_origin(x0, y1, CELL, CELL)
OUT.parent.mkdir(parents=True, exist_ok=True)
with rasterio.open(OUT, "w", driver="GTiff",
                   height=nrow, width=ncol, count=1, dtype="float32",
                   crs=CRS, transform=transform, nodata=-1) as dst:
    dst.write(frac, 1)
    dst.update_tags(reference=refcfg["source"], reference_path=str(refcfg["path"]))

print("Referans:", refcfg["path"])
print("Izgara:", nrow, "x", ncol, "| origin:", x0, y1)
print("Yanık alan (ha), kapsama toplamı:", frac.sum() * CELL**2 / 1e4)
for t in (0.3, 0.5, 0.7):
    print(f"eşik {t}: {(frac >= t).sum()} hücre, {(frac >= t).sum() * CELL**2 / 1e4:.0f} ha")


def iou(sim, ref_bool):
    """sim, ref_bool: aynı şekilde bool dizileri."""
    inter = np.logical_and(sim, ref_bool).sum()
    union = np.logical_or(sim, ref_bool).sum()
    return inter / union if union else np.nan
