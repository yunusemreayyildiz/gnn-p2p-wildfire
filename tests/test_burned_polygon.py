import sys
from pathlib import Path

import numpy as np
import pytest
import shapely

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import make_burned_polygon as m  # noqa: E402


def stack(nir, swir22, scl):
    nir, swir22, scl = (np.atleast_2d(np.asarray(v, dtype="uint16")) for v in (nir, swir22, scl))
    return np.stack([nir, np.zeros_like(nir), swir22, scl])


def test_dnbr_value_and_validity():
    # healthy vegetation before (NBR 0.6), burn scar after (NBR -0.2): dNBR 0.8
    pre = stack([[4000, 4000, 4000]], [[1000, 1000, 1000]], [[4, 4, 6]])
    post = stack([[2000, 2000, 2000]], [[3000, 3000, 3000]], [[2, 9, 2]])
    d = m.dnbr(pre, post)
    assert d[0, 0] == pytest.approx(0.8, abs=1e-6)
    assert np.isnan(d[0, 1])  # cloud (SCL 9) in post
    assert np.isnan(d[0, 2])  # water (SCL 6) in pre


def test_keep_seeded_uses_8_connectivity():
    burned = np.array([[1, 0, 0, 0],
                       [0, 1, 0, 1],
                       [0, 0, 0, 1]], bool)
    seed = np.zeros_like(burned)
    seed[0, 0] = True
    kept = m.keep_seeded(burned, seed)
    # diagonal neighbour (1,1) joins the seeded patch; the right-hand patch is dropped
    assert kept.tolist() == [[True, False, False, False],
                             [False, True, False, False],
                             [False, False, False, False]]


def test_clean_polygons_drops_small_parts_and_fills_small_holes():
    big = shapely.box(0, 0, 1000, 1000)                     # 100 ha
    small_hole = shapely.box(100, 100, 150, 150)             # 0.25 ha
    large_hole = shapely.box(500, 500, 700, 700)             # 4 ha
    tiny = shapely.box(2000, 2000, 2050, 2050)               # 0.25 ha, separate
    geom = shapely.MultiPolygon([big.difference(small_hole).difference(large_hole), tiny])
    out = m.clean_polygons(geom, min_ha=1.0, hole_ha=1.0)
    assert len(out.geoms) == 1
    assert len(out.geoms[0].interiors) == 1
    assert out.area == pytest.approx(big.area - large_hole.area)
