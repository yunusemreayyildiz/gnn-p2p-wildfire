import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import shapely

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import make_viirs_arrival as m  # noqa: E402


def ts(*hhmm):
    return pd.Series(pd.to_datetime([f"2021-07-29 {h}" for h in hhmm], utc=True))


def test_overpasses_chain_acquisitions_within_gap():
    # 10:43 / 11:33 / 12:23 are 50 min apart (S-NPP, NOAA-20, S-NPP): one overpass at gap 60, three at gap 30
    t = ts("10:43", "10:43", "11:33", "12:23", "23:03")
    assert m.assign_overpasses(t, gap_min=60).tolist() == [0, 0, 0, 0, 1]
    assert m.assign_overpasses(t, gap_min=30).tolist() == [0, 0, 1, 2, 3]


def test_footprint_size_from_scan_track():
    fp = m.footprints(np.array([1000.0]), np.array([2000.0]), np.array([0.4]), np.array([0.6]))[0]
    assert fp.area == pytest.approx(400 * 600)
    assert fp.bounds == pytest.approx((800, 1700, 1200, 2300))


def detections(points_by_k):
    rows = []
    for k, pts in points_by_k.items():
        for x, y in pts:
            rows.append({"k": k, "t_utc": pd.Timestamp("2021-07-29", tz="UTC") + pd.Timedelta(hours=12 * k),
                         "x": x, "y": y, "scan": 0.375, "track": 0.375, "satellite": "N"})
    return pd.DataFrame(rows)


def test_cumulative_masks_are_monotone_and_hull_fills_gaps():
    df = detections({0: [(0, 0)], 1: [(1500, 0)], 2: [(0, 1500)]})
    ops = m.cumulative_masks(df, hull_ratio=1.0)
    for a, b in zip(ops, ops[1:]):
        assert b.mask.covers(a.mask)
    # convex hull of the three footprints covers a point between them that no footprint covers
    assert ops[2].mask.covers(shapely.Point(500, 500))
    assert not ops[1].mask.covers(shapely.Point(0, 1500))


def test_first_overpass_and_interval_bounds_on_grid():
    grid = m.Grid(origin_x=0.0, origin_y=300.0, cell=100.0, nrows=3, ncols=3)
    ops = [m.Overpass(0, None, None, "N", 1, shapely.box(0, 200, 100, 300)),   # top-left cell
           m.Overpass(1, None, None, "N", 1, shapely.box(0, 100, 200, 300))]   # top-left 2x2 block
    first = m.first_overpass_index(ops, grid)
    assert first.tolist() == [[0, 1, -1], [1, 1, -1], [-1, -1, -1]]
    lo, hi = m.interval_bounds(first, np.array([100.0, 200.0]))
    assert np.isnan(lo[0, 0]) and hi[0, 0] == 100.0           # first overpass: open lower bound
    assert lo[0, 1] == 100.0 and hi[0, 1] == 200.0
    assert np.isnan(lo[2, 2]) and np.isnan(hi[2, 2])          # never burned


def test_arrival_error_interval_censored():
    lo = np.array([100.0, 100.0, 100.0, np.nan, 100.0, 100.0])
    hi = np.array([200.0, 200.0, 200.0, 200.0, 200.0, np.nan])
    t = np.array([150.0, 250.0, 40.0, -1e6, np.nan, 150.0])
    err = m.arrival_error(t, lo, hi)
    assert err[:4].tolist() == [0.0, 50.0, 60.0, 0.0]
    assert np.isnan(err[4]) and np.isnan(err[5])
    # on either bound the distance is 0
    assert m.arrival_error([100.0, 200.0], [100.0, 100.0], [200.0, 200.0]).tolist() == [0.0, 0.0]


def test_overpass_agreement_perfect_model():
    first = np.array([[0, 1], [-1, 1]])
    t_end = np.array([100.0, 200.0])
    t_model = np.array([[50.0, 150.0], [np.nan, 180.0]])
    agr = m.overpass_agreement(t_model, first, t_end)
    assert agr["iou"].tolist() == [1.0, 1.0]
    assert agr["obs_cells"].tolist() == [1, 3]


def test_close_first_interval_sets_t0_only_for_first_overpass():
    first = np.array([[0, 1], [-1, 0]])
    lo, _ = m.interval_bounds(first, np.array([100.0, 200.0]))
    closed = m.close_first_interval(lo, first, 40.0)
    assert closed[0, 0] == 40.0 and closed[1, 1] == 40.0
    assert closed[0, 1] == 100.0 and np.isnan(closed[1, 0])
    assert np.isnan(lo[0, 0])  # input not modified
