"""fire_model/timewarp.py: stretching arrival times to an observed area-growth curve."""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fire_model.timewarp import model_fraction, observed_growth, warp_to_growth  # noqa: E402


def test_observed_growth_starts_at_zero_and_drops_flat_steps():
    ts, fs = observed_growth([30.0, 10.0, 20.0, 40.0], [8.0, 2.0, 8.0, 10.0])   # unsorted; 20 -> 30 adds nothing
    assert ts.tolist() == [0.0, 10.0, 20.0, 40.0]
    assert np.allclose(fs, [0.0, 0.2, 0.8, 1.0])


@pytest.mark.parametrize("t, a", [([], []), ([0.0, 5.0], [1.0, 2.0]), ([5.0, 6.0], [2.0, 1.0]), ([5.0], [0.0]),
                                  ([5.0, 6.0], [1.0, np.nan]),          # missing final area: would warp all to 0
                                  ([5.0, np.nan], [1.0, 2.0]),          # unparseable time (NaT -> NaN)
                                  ([5.0, np.inf], [1.0, 2.0]),
                                  ([5.0, 6.0], [-1.0, 2.0])])
def test_observed_growth_rejects_bad_input(t, a):
    with pytest.raises(ValueError):
        observed_growth(t, a)


def test_model_fraction_is_the_empirical_cdf():
    t = np.array([[0.0, 10.0], [10.0, np.inf]])
    f = model_fraction(t)
    assert f[0, 0] == pytest.approx(1 / 3) and f[0, 1] == f[1, 0] == pytest.approx(1.0) and np.isnan(f[1, 1])


def test_warp_follows_the_observed_curve():
    t = np.arange(10, dtype=float) * 100.0                  # model: 10 cells, one every 100 s, last at 900 s
    obs_t, obs_a = [3600.0, 7200.0], [5.0, 10.0]           # half the area by 1 h, all by 2 h
    w = warp_to_growth(t, obs_t, obs_a)
    assert w[0] == 0.0                                      # ignition stays at 0
    assert w[4] == pytest.approx(3600.0)                    # 5th cell: fraction 0.5 -> 1 h
    assert w[9] == pytest.approx(7200.0)                    # last cell: fraction 1 -> 2 h
    assert np.all(np.diff(w) > 0)                           # order kept


def test_warp_keeps_order_unreached_cells_and_final_area_ratio():
    rng = np.random.default_rng(0)
    t = rng.uniform(0, 86400, (40, 40))
    t[0, 0] = 0.0
    t[rng.random(t.shape) < 0.2] = np.inf
    obs_t = np.array([1.4, 14.6, 26, 38, 50, 63, 74, 87, 98, 111, 121, 134, 145, 158]) * 3600
    obs_a = np.array([620, 6606, 7671, 8259, 8586, 9395, 9671, 10356, 10384, 10594, 10632, 10730, 10776, 10821.])
    w = warp_to_growth(t, obs_t, obs_a)
    assert np.array_equal(np.isfinite(w), np.isfinite(t))
    r = np.isfinite(t)
    order = np.argsort(t[r], kind="stable")
    assert np.all(np.diff(w[r][order]) >= 0)                # causality along the spread is kept
    assert w[r].max() == pytest.approx(obs_t[-1])
    n = r.sum()                                             # area fraction burned by each overpass matches
    for tk, ak in zip(obs_t, obs_a):
        assert (w[r] <= tk).sum() / n == pytest.approx(ak / obs_a[-1], abs=1.5 / n)


def test_pre_ignition_cells_map_to_zero():
    w = warp_to_growth(np.array([-50.0, 0.0, 100.0, 200.0]), [3600.0], [1.0])
    assert w[0] == 0.0 and w[1] == 0.0 and w[3] == pytest.approx(3600.0)
