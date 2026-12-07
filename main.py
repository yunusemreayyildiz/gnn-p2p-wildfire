# main.py
# Referans yanık poligonundaki boşlukları (yanmamış adalar) inceler ve doldurma varyantlarını yazar.
# Girdi: config.yaml -> reference.path (kendi Sentinel-2 dNBR poligonumuz, scripts/make_burned_polygon.py)
# Çıktı: data/processed/burned_area/ref_variant_{raw,fill_lt1ha,filled_all}.gpkg
# Not: make_burned_polygon.py 1 ha altındaki boşlukları zaten dolduruyor (--hole-ha), bu yüzden
#      "raw" ile "fill_lt1ha" burada aynı çıkar; daha küçük boşluklar için onu --hole-ha 0 ile çalıştır.
from pathlib import Path

import geopandas as gpd
import numpy as np
import yaml
from shapely.geometry import MultiPolygon, Polygon

ROOT = Path(__file__).resolve().parent
cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
ref_path = ROOT / cfg["reference"]["path"]
out_dir = ref_path.parent

ref = gpd.read_file(ref_path).to_crs(32635)
parts = [p for g in ref.geometry for p in getattr(g, "geoms", [g])]
print("Referans:", cfg["reference"]["path"])
print("Parça sayısı:", len(parts), "| alan (ha):", round(sum(p.area for p in parts) / 1e4, 1))

hole_ha = np.array([Polygon(h).area / 1e4 for p in parts for h in p.interiors])
print("Boşluk sayısı:", len(hole_ha))
if len(hole_ha):
    print("Medyan (ha):", round(float(np.median(hole_ha)), 2), "| max (ha):", round(float(hole_ha.max()), 1))
    for t in (0.1, 0.5, 1, 5):
        m = hole_ha >= t
        print(f">= {t} ha: {m.sum()} boşluk, {hole_ha[m].sum():.1f} ha")


def fill_below(p, thr_ha):
    keep = [h for h in p.interiors if Polygon(h).area / 1e4 >= thr_ha]
    return Polygon(p.exterior, keep)


variants = {
    "raw": MultiPolygon(parts),
    "fill_lt1ha": MultiPolygon([fill_below(p, 1.0) for p in parts]),
    "filled_all": MultiPolygon([Polygon(p.exterior) for p in parts]),
}
for name, g in variants.items():
    print(name, round(g.area / 1e4, 1), "ha")
    gpd.GeoDataFrame({"variant": [name], "source": [cfg["reference"]["source"]]}, geometry=[g], crs=32635)\
        .to_file(out_dir / f"ref_variant_{name}.gpkg", driver="GPKG")
