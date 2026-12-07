"""scripts/calibrate_fire_model.py: calibration-window metrics and the sweep, on hand-made and synthetic inputs."""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import calibrate_fire_model as cal  # noqa: E402
from fire_model.rothermel import Moisture, load_fuel_models  # noqa: E402
from fire_model.spread import arrival_time  # noqa: E402

H = 3600.0


def test_window_metrics_by_hand():
    # 4 cells, overpasses end at 100, 200, 300 s; window k <= 1; run ends at 400 s; 100 m cells (1 ha each)
    t = np.array([100.0, 250.0, np.inf, 50.0])        # inside, 50 s late, never reached, burns outside the window
    first = np.array([0, 1, 1, -1])                    # VIIRS first sees cells 0, 1, 2; cell 3 never
    lo = np.array([np.nan, 100.0, 100.0, np.nan])
    hi = np.array([100.0, 200.0, 200.0, np.nan])
    m = cal.window_metrics(t, lo, hi, first, np.array([100.0, 200.0, 300.0]), 1, 400.0, 100.0, 4.0)
    # errors on observed cells: 0, 50 s, and 400 - 200 = 200 s (unreached: run end as penalty)
    assert m["mae_h"] == pytest.approx(250.0 / 3 / H)
    assert m["bias_h"] == pytest.approx(250.0 / 3 / H)              # both errors late: bias = + MAE
    assert m["frac_inside"] == pytest.approx(1 / 3) and m["unreached_frac"] == pytest.approx(1 / 3)
    # IoU at k = 0: model {0, 3} vs observed {0} = 1/2; at k = 1: {0, 3} vs {0, 1, 2} = 1/4
    assert (m["iou_k1"], m["iou_kmax"]) == pytest.approx((0.25, 0.25))
    assert m["iou_mean"] == pytest.approx(0.375)
    assert m["area_ratio_k1"] == pytest.approx(2.0 / 4.0)             # 2 ha burned by 200 s vs 4 ha observed


def test_window_metrics_early_model_has_negative_bias():
    t = np.array([10.0, 20.0])
    lo, hi, first = np.array([100.0, 100.0]), np.array([200.0, 200.0]), np.array([1, 1])
    m = cal.window_metrics(t, lo, hi, first, np.array([100.0, 200.0]), 1, 300.0, 100.0, 2.0)
    assert m["mae_h"] == pytest.approx(85.0 / H) and m["bias_h"] == pytest.approx(-85.0 / H)


def test_fuel_codes_maps_only_tree_and_shrub():
    lc = np.array([[10, 20], [80, 30]])
    codes = cal.fuel_codes(lc, {10: "TU5", 20: "SH5", 30: "GR2", 80: "NB"}, "SH7", "TL8")
    assert codes.tolist() == [["SH7", "TL8"], ["NB", "GR2"]]


# --------------------------------------------------------------------------- sweep on a synthetic world
N, CELL, IGN, RADIUS = 31, 30.0, (15, 15), 2
LOOKUP = {10: "TU5", 20: "SH5", 80: "NB"}
WIND0 = (3.0, 270.0)                                   # 3 m/s from the west
TRUTH = dict(waf=0.5, tree="SH5", shrub="SH5")


def _world():
    lc = np.full((N, N), 10)
    lc[:, 20:] = 20                                    # shrubland in the east
    lc[5:8, 3:8] = 80                                  # a non-burnable patch
    zero = np.zeros((N, N))
    models, moisture = load_fuel_models(), Moisture.scott_burgan(1, 1)
    return lc, zero, zero, models, moisture


def _window_from_truth(lc, slope, aspect, models, moisture):
    """VIIRS-like window made from a run with the TRUTH settings, so that run must score MAE 0."""
    codes = cal.fuel_codes(lc, LOOKUP, TRUTH["tree"], TRUTH["shrub"])
    from fire_model.spread import surface_fire_grid
    f = surface_fire_grid(codes, models, moisture, wind_m_s=TRUTH["waf"] * WIND0[0], wind_from_deg=WIND0[1],
                          slope_deg=slope, aspect_deg=aspect)
    t = arrival_time(*f, CELL, [IGN], RADIUS)
    t_end_s = np.quantile(t[np.isfinite(t)], [0.1, 0.3, 0.5, 0.7])
    k_max = 2
    first = np.searchsorted(t_end_s, t, side="left")        # first overpass k with t <= t_end_s[k]
    first = np.where(np.isfinite(t) & (first < len(t_end_s)), first, -1)
    hi = np.where(first >= 0, t_end_s[np.clip(first, 0, None)], np.nan)
    lo = np.where(first > 0, t_end_s[np.clip(first - 1, 0, None)], np.nan)
    area_k1 = float((first[(first >= 0)] <= 1).sum() * CELL**2 / 1e4)
    return cal.Window(lo, hi, first, t_end_s, k_max, float(t_end_s[k_max]) + H, area_k1)


def _sweep(hourly_top, hourly, log=None):
    lc, slope, aspect, models, moisture = _world()
    win = _window_from_truth(lc, slope, aspect, models, moisture)
    return cal.sweep(lc, slope, aspect, LOOKUP, models, moisture, "D1L1", CELL, IGN, RADIUS, WIND0, hourly, win,
                     [0.3, 0.5], ["TU5", "SH5"], ["SH5"], hourly_top, log=log or (lambda msg: None)), win


def test_sweep_ranks_the_true_settings_first_and_reruns_the_best_hourly():
    log = []
    # hourly wind identical to the constant wind: the hourly re-runs must reproduce the constant metrics
    rows, _ = _sweep(2, ([0.0, 1800.0], [WIND0, WIND0]), log.append)
    const = [r for r in rows if r["weather"] == "constant"]
    hourly = [r for r in rows if r["weather"] == "hourly"]
    assert len(const) == 4 and len(hourly) == 2                      # 2 WAF x 2 tree x 1 shrub, then best 2
    best = min(const, key=lambda r: r["mae_h"])
    assert {k: best[k] for k in TRUTH} == TRUTH and best["mae_h"] == pytest.approx(0.0, abs=1e-9)
    assert best["iou_mean"] == pytest.approx(1.0) and best["area_ratio_k1"] == pytest.approx(1.0)
    assert all(r["mae_h"] > 0.01 for r in const if r is not best)    # the other settings really are worse
    ranked = sorted(const, key=lambda r: r["mae_h"])[:2]
    assert [(r["waf"], r["tree"], r["shrub"]) for r in hourly] == [(r["waf"], r["tree"], r["shrub"]) for r in ranked]
    for h, c in zip(hourly, ranked):
        assert h["mae_h"] == pytest.approx(c["mae_h"], abs=1e-6) and h["iou_mean"] == pytest.approx(c["iou_mean"])
    assert all(r["moisture"] == "D1L1" for r in rows)
    assert any("constant wind: 4 runs" in m for m in log) and any("best 2" in m for m in log)


def test_sweep_meta_records_commit_command_and_settings():
    from fire_model.export import code_commit
    meta = cal.sweep_meta(["--waf", "0.5", "--hourly-top", "0"], dict(waf=[0.5], tree=["SH5"]), 4)
    assert meta["code_commit"] == code_commit()                       # "-dirty" when the code is uncommitted
    assert meta["command"] == "python scripts/calibrate_fire_model.py --waf 0.5 --hourly-top 0"
    assert meta["n_runs"] == 4 and meta["waf"] == [0.5] and meta["tree"] == ["SH5"] and meta["created_utc"]


def test_sweep_without_hourly_runs_needs_no_hourly_wind():
    rows, _ = _sweep(0, None)
    assert len(rows) == 4 and {r["weather"] for r in rows} == {"constant"}
    with pytest.raises(ValueError, match="hourly wind"):
        _sweep(1, None)
