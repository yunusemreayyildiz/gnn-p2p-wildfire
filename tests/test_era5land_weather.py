import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import make_era5land_weather as m  # noqa: E402


def test_relative_humidity_saturated_and_dry():
    assert m.relative_humidity(25.0, 25.0) == pytest.approx(100.0)
    # 33 °C with 14 °C dewpoint: es = 50.25 hPa, e = 15.96 hPa -> 31.8 % (Magnus, by hand)
    assert m.relative_humidity(33.0, 14.0) == pytest.approx(31.8, abs=0.3)
    assert m.relative_humidity(20.0, 21.0) == 100.0   # dewpoint above temperature is clipped


@pytest.mark.parametrize("u, v, expected_from", [
    (0.0, -5.0, 0.0),     # blowing south -> from north
    (-5.0, 0.0, 90.0),    # blowing west -> from east
    (0.0, 5.0, 180.0),    # blowing north -> from south
    (5.0, 0.0, 270.0),    # blowing east -> from west
    (3.0, -3.0, 315.0),   # blowing south-east -> from north-west
])
def test_wind_direction_is_meteorological(u, v, expected_from):
    speed, direction = m.wind_speed_dir(np.float64(u), np.float64(v))
    assert speed == pytest.approx(np.hypot(u, v))
    assert direction == pytest.approx(expected_from)


def test_deaccumulate_resets_after_00utc():
    # hours 22, 23, 00, 01, 02, 03: accumulation of the previous day ends at 00 UTC, restarts at 01 UTC
    hours = np.array([22, 23, 0, 1, 2, 3])
    acc = np.array([1.0, 1.5, 2.0, 0.25, 0.25, 0.75])
    out = m.deaccumulate(acc, hours)
    assert np.isnan(out[0])
    np.testing.assert_allclose(out[1:], [0.5, 0.5, 0.25, 0.0, 0.5])


def test_deaccumulate_grid_and_negative_noise():
    hours = np.array([1, 2, 3])
    acc = np.array([[0.1, 0.0], [0.3, 0.0], [0.299999, 0.0]])
    out = m.deaccumulate(acc, hours)
    np.testing.assert_allclose(out, [[0.1, 0.0], [0.2, 0.0], [0.0, 0.0]], atol=1e-12)


def test_nearest_land_cell_skips_sea():
    lats = np.array([36.9, 36.8])
    lons = np.array([28.1, 28.2])
    land = np.array([[True, False], [True, True]])
    # (36.88, 28.19) is closest to the sea cell (36.9, 28.2); nearest land is (36.8, 28.2) or (36.9, 28.1)
    i, j = m.nearest_land_cell(lats, lons, land, 36.88, 28.19)
    assert land[i, j]
    assert (i, j) == (0, 0)


def test_at_time_interpolates_wind_as_vectors():
    idx = pd.to_datetime(["2021-07-29 10:00", "2021-07-29 11:00"])
    # from north (u=0, v=-4) to from east (u=-4, v=0): halfway is from NE, speed sqrt(8) not 4
    point = pd.DataFrame({"t2m_c": [30.0, 32.0], "d2m_c": [10.0, 10.0], "rh_pct": [0.0, 0.0],
                          "u10": [0.0, -4.0], "v10": [-4.0, 0.0], "sp_hpa": [1000.0, 1000.0]}, index=idx)
    s = m.at_time(point, pd.Timestamp("2021-07-29 10:30"))
    assert s["t2m_c"] == pytest.approx(31.0)
    assert s["wd10_deg"] == pytest.approx(45.0)
    assert s["ws10_ms"] == pytest.approx(np.sqrt(8.0))
    assert s["rh_pct"] == pytest.approx(m.relative_humidity(31.0, 10.0))
