"""fire_model/inputs.py: terrain derivatives, fuel lookup, wind interpolation, warping onto the grid."""
import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fire_model.inputs import (Grid, buffer_mask, majority_to_grid, map_fuel, read_fuel_lookup, slope_aspect,  # noqa: E402
                               read_wind_series, warp_to_grid, wind_at)
from fire_model.rothermel import load_fuel_models  # noqa: E402

CELL = 30.0


def plane(rise_east=0.0, rise_north=0.0, n=9):
    """Elevation of a plane on a north-up grid (row 0 = north)."""
    rr, cc = np.mgrid[:n, :n]
    return cc * CELL * rise_east + (n - 1 - rr) * CELL * rise_north


@pytest.mark.parametrize("rise_east, rise_north, aspect", [
    (math.tan(math.radians(20)), 0.0, 270.0),    # rises to the east -> faces west
    (-math.tan(math.radians(20)), 0.0, 90.0),
    (0.0, math.tan(math.radians(20)), 180.0),    # rises to the north -> faces south
    (0.0, -math.tan(math.radians(20)), 0.0),
])
def test_slope_aspect_of_planes(rise_east, rise_north, aspect):
    slope, asp = slope_aspect(plane(rise_east, rise_north), CELL)
    assert np.allclose(slope[1:-1, 1:-1], 20.0)
    assert np.allclose((asp[1:-1, 1:-1] - aspect + 180) % 360 - 180, 0.0, atol=1e-9)


def test_slope_aspect_diagonal_and_flat():
    t = math.tan(math.radians(30)) / math.sqrt(2)
    slope, asp = slope_aspect(plane(t, t), CELL)            # rises to the north-east -> faces south-west
    assert np.allclose(slope[1:-1, 1:-1], 30.0)
    assert np.allclose(asp[1:-1, 1:-1], 225.0)
    slope, asp = slope_aspect(np.full((5, 5), 100.0), CELL)
    assert (slope == 0).all() and (asp == 0).all()


def test_worldcover_lookup_uses_known_fuels():
    lookup = read_fuel_lookup(ROOT / "fire_model" / "fuel_lookup_worldcover.csv")
    models = load_fuel_models()
    assert {10, 20, 30, 40, 50, 60, 80}.issubset(lookup)
    assert all(code in models or code == "NB" for code in lookup.values())
    assert lookup[50] == "NB" and lookup[80] == "NB"         # built-up, water


def test_map_fuel_defaults_to_non_burnable():
    codes = map_fuel(np.array([[10, 20], [0, 99]]), {10: "TU5", 20: "SH5"})
    assert codes.tolist() == [["TU5", "SH5"], ["NB", "NB"]]


def test_wind_at_interpolates_components(tmp_path):
    # hour 0: 4 m/s from the west (u = +4); hour 1: 4 m/s from the south (v = +4)
    p = tmp_path / "w.csv"
    p.write_text("t_s,u10,v10\n0,4,0\n3600,0,4\n", encoding="utf-8")
    assert wind_at(p, 0) == pytest.approx((4.0, 270.0))
    assert wind_at(p, 3600) == pytest.approx((4.0, 180.0))
    speed, direction = wind_at(p, 1800)
    assert speed == pytest.approx(math.hypot(2, 2)) and direction == pytest.approx(225.0)
    with pytest.raises(ValueError):
        wind_at(p, 7200)


def test_read_wind_series_cleans_the_csv(tmp_path):
    # unsorted, a missing value and a repeated hour: same wind as the clean file
    p = tmp_path / "w.csv"
    p.write_text("t_s,u10,v10\n3600,0,4\n1800,,1\n0,4,0\n3600,9,9\n", encoding="utf-8")
    df = read_wind_series(p)
    assert df["t_s"].tolist() == [0, 3600] and df["u10"].tolist() == [4, 0]   # first of the repeated hour kept
    assert wind_at(p, 1800) == pytest.approx((math.hypot(2, 2), 225.0))
    p.write_text("t_s,u10,v10\n0,,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no rows"):
        read_wind_series(p)


def test_grid_from_config():
    import yaml
    g = Grid.from_config(yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")))
    assert g.shape == (755, 723) and g.crs == "EPSG:32635"
    x, y = g.centres()
    assert g.cell_of(x[5], y[7]) == (7, 5)
    ip = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["ignition"]["point"]
    r, c = g.cell_of(ip["x"], ip["y"])
    assert 0 <= r < g.nrows and 0 <= c < g.ncols


def write_raster(path, arr, transform, crs, nodata=None):
    rasterio = pytest.importorskip("rasterio")
    with rasterio.open(path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1,
                       dtype=arr.dtype, crs=crs, transform=transform, nodata=nodata) as dst:
        dst.write(arr, 1)


def test_warp_identity_and_tile_mosaic(tmp_path):
    pytest.importorskip("rasterio")
    from rasterio.transform import from_origin
    g = Grid("EPSG:32635", 30.0, 600000.0, 4070000.0, 4, 6)
    z = np.arange(24, dtype="float32").reshape(4, 6)
    # two tiles: left half and right half of the grid
    write_raster(tmp_path / "a.tif", z[:, :3].copy(), from_origin(600000, 4070000, 30, 30), g.crs)
    write_raster(tmp_path / "b.tif", z[:, 3:].copy(), from_origin(600090, 4070000, 30, 30), g.crs)
    out = warp_to_grid([tmp_path / "a.tif", tmp_path / "b.tif"], g, "nearest")
    assert np.array_equal(out, z)


def test_majority_resampling(tmp_path):
    pytest.importorskip("rasterio")
    from rasterio.transform import from_origin
    g = Grid("EPSG:32635", 30.0, 600000.0, 4070000.0, 2, 2)
    fine = np.full((6, 6), 10, dtype="uint8")                   # 10 m classes
    fine[0:3, 3:6] = 20                                         # whole upper-right cell shrubland
    fine[3:6, 0:3] = [[80, 80, 10], [80, 80, 10], [10, 10, 10]]  # 4 water vs 5 tree -> tree
    write_raster(tmp_path / "lc.tif", fine, from_origin(600000, 4070000, 10, 10), g.crs, nodata=0)
    assert majority_to_grid(tmp_path / "lc.tif", g).tolist() == [[10, 20], [10, 10]]


def test_buffer_mask_is_a_disc_dilation():
    m = np.zeros((11, 11), dtype=bool)
    m[5, 5] = True
    assert (buffer_mask(m, 0, 30.0) == m).all() and buffer_mask(m, 0, 30.0) is not m
    b = buffer_mask(m, 60.0, 30.0)
    i, j = np.nonzero(b)
    d2 = ((i - 5) ** 2 + (j - 5) ** 2) * 900.0
    assert (d2 <= 3600.0).all() and b.sum() == 13             # centres within 60 m: 1 + 4 + 4 + 4
    assert b[5, 7] and b[3, 5] and not b[4, 7] and not b[7, 7]  # (1, 2) is 67 m away
    assert (buffer_mask(m, 59.0, 30.0) == buffer_mask(m, 42.5, 30.0)).all()   # 42.4 m diagonal included


def test_buffer_mask_at_the_edge_and_bad_buffer():
    m = np.zeros((4, 6), dtype=bool)
    m[0, 0] = m[3, 5] = True
    b = buffer_mask(m, 30.0, 30.0)
    assert b.sum() == 6 and b[0, 1] and b[1, 0] and b[3, 4] and b[2, 5]       # no wrap-around
    with pytest.raises(ValueError):
        buffer_mask(m, -1.0, 30.0)
