"""scripts/evaluate_fire_model.py: metric helpers."""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import evaluate_fire_model as ev  # noqa: E402


def test_signed_arrival_error():
    lo = np.array([np.nan, 100.0, 100.0, 100.0, 100.0])
    hi = np.array([50.0, 200.0, 200.0, 200.0, np.nan])
    t = np.array([60.0, 150.0, 80.0, 260.0, 150.0])
    err = ev.signed_arrival_error(t, lo, hi)
    assert err[:4].tolist() == [10.0, 0.0, -20.0, 60.0]       # late, inside, early, late
    assert np.isnan(err[4])                                    # not observed
    assert np.isnan(ev.signed_arrival_error(np.array([np.nan]), np.array([0.0]), np.array([1.0]))[0])


def test_front_speed_of_a_plane_wave():
    cell, v = 30.0, 0.05                                       # front moving east at 0.05 m/s = 3 m/min
    t = np.tile(np.arange(20) * cell / v, (10, 1))
    s = ev.front_speed_m_min(t, cell)
    assert np.allclose(s, 3.0)
    t[:, 10:] = np.inf                                         # unreached cells give NaN, not 0 or inf
    s = ev.front_speed_m_min(t, cell)
    assert np.isnan(s[:, 10:]).all() and np.allclose(s[:, :9], 3.0)


def test_scores_and_ros_summary():
    model = np.array([True, True, False, False])
    ref = np.array([True, False, True, False])
    sc = ev.scores(model, ref)
    assert sc == pytest.approx(dict(iou=1 / 3, precision=0.5, recall=0.5))
    r = ev.ros_summary(np.array([0.05, 1.0, 2.0, 30.0, np.nan, 0.0]))
    assert r["n"] == 4 and r["frac_below_min"] == 0.25 and r["frac_above_max"] == 0.25


def test_evaluate_perfect_model():
    # model arrival exactly at the interval upper bounds -> zero error, IoU 1 at every overpass
    first = np.array([[0, 1], [1, -1]])
    t_end = np.array([100.0, 200.0])
    lo = np.where(first == 1, 100.0, np.nan)
    hi = np.where(first == 0, 100.0, np.where(first == 1, 200.0, np.nan))
    t = np.where(first >= 0, hi, np.nan)
    ref = first >= 0
    res, ov, err = ev.evaluate("x", t, ref, lo, hi, first, t_end, 30.0)
    assert (ov["iou"] == 1).all()
    assert res["arrival_error_h"]["mae"] == 0 and res["arrival_error_h"]["frac_inside"] == 1
    assert res["at_last_overpass"]["iou"] == 1 and res["at_reference_area"]["iou"] == 1


def test_calibration_window_metrics():
    import calibrate_fire_model as cal
    first = np.array([[0, 1], [2, -1]])                      # k = 2 lies outside a k_max = 1 window
    t_end = np.array([100.0, 200.0, 300.0])
    lo = np.where(first == 1, 100.0, np.where(first == 2, 200.0, np.nan))
    hi = np.where(first >= 0, t_end[np.maximum(first, 0)], np.nan)
    t = np.array([[100.0, np.inf], [250.0, np.inf]])         # (1, 0) unreached by the run end (400 s)
    m = cal.window_metrics(t, lo, hi, first, t_end, 1, 400.0, 30.0, viirs_area_k1_ha=0.18)
    # window cells: (0,0) inside -> 0; (0,1) unreached -> penalty arrival 400 s, 200 s late
    assert m["mae_h"] == pytest.approx((0 + 200) / 2 / 3600)
    assert m["bias_h"] == pytest.approx(m["mae_h"]) and m["frac_inside"] == 0.5
    assert m["unreached_frac"] == 0.5
    assert m["area_ratio_k1"] == pytest.approx(0.09 / 0.18)    # one 30 m cell burnt by 200 s
    # without k = 0 only (0,1) is left: unreached, 200 s late
    assert m["cells_after_k0"] == 1
    assert m["mae_after_k0_h"] == pytest.approx(200 / 3600) and m["bias_after_k0_h"] == pytest.approx(200 / 3600)


def test_window_without_k0_removes_the_free_first_overpass():
    import calibrate_fire_model as cal
    # a wide first overpass (0..10 h) that any model scores 0 on, then one cell first seen at k = 1, 2 h early
    H = 3600.0
    t_end = np.array([10 * H, 20 * H])
    first = np.array([0, 0, 0, 1])
    lo = np.array([np.nan, np.nan, np.nan, 10 * H])
    hi = np.array([10 * H, 10 * H, 10 * H, 20 * H])
    t = np.array([1 * H, 5 * H, 9 * H, 8 * H])
    m = cal.window_metrics(t, lo, hi, first, t_end, 1, 21 * H, 30.0, viirs_area_k1_ha=0.36)
    assert m["mae_h"] == pytest.approx(0.5)                     # 2 h over 4 cells: looks good
    assert m["mae_after_k0_h"] == pytest.approx(2.0) and m["bias_after_k0_h"] == pytest.approx(-2.0)


def test_window_without_k0_is_nan_when_only_k0_cells():
    import calibrate_fire_model as cal
    first = np.array([0, 0])
    hi = np.array([100.0, 100.0])
    m = cal.window_metrics(np.array([50.0, 60.0]), np.full(2, np.nan), hi, first, np.array([100.0, 200.0]), 1,
                           300.0, 30.0, viirs_area_k1_ha=1.0)
    assert m["cells_after_k0"] == 0 and np.isnan(m["mae_after_k0_h"])


def test_window_k_max():
    H = 3600.0
    t_end = np.array([1 * H, 15 * H, 49.6 * H, 60 * H])
    assert ev.window_k_max(t_end, 50.0) == 2
    with pytest.raises(SystemExit):
        ev.window_k_max(t_end, 10.0)
