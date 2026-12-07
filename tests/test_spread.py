"""fire_model/spread.py: ellipse, stencil geometry, arrival-time shapes (roadmap phase 1 test table)."""
import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fire_model.rothermel import Moisture, load_fuel_models, surface_fire  # noqa: E402
from fire_model.spread import (arrival_time, cell_of, crossed_cells, eccentricity,  # noqa: E402
                               length_to_breadth, ros_in_direction, stencil, surface_fire_grid)

FM = load_fuel_models()
D1L1 = Moisture.scott_burgan(1, 1)


def homogeneous(n, ros, dir_max, lb, ign, radius=4):
    return arrival_time(np.full((n, n), ros), dir_max, lb, 1.0, [ign], radius)


def shape_of(lb, dir_max, radius=4, head=100):
    """Point ignition, R_head = 1 m/s on 1 m cells, at t = head:
    (head reach / expected, width / expected, back reach - expected in cells)."""
    n = int(head * 2.3) + 20
    c = n // 2
    t = homogeneous(n, 1.0, dir_max, lb, (c, c), radius)
    rr, cc = np.mgrid[:n, :n]
    burnt = t <= head
    th = math.radians(dir_max)
    x, y = cc - c, c - rr
    along = x * math.sin(th) + y * math.cos(th)
    across = -x * math.cos(th) + y * math.sin(th)
    e = float(eccentricity(lb))
    width = head * (1 + (1 - e) / (1 + e)) / lb
    return along[burnt].max() / head, (across[burnt].max() - across[burnt].min() + 1) / width, \
        -along[burnt].min() - head * (1 - e) / (1 + e)


# --------------------------------------------------------------------------- ellipse
def test_length_to_breadth():
    assert float(length_to_breadth(0.0)) == pytest.approx(1.0)
    # same as Behave's mi/h form 0.936 e^(0.1147 U) + 0.461 e^(-0.0692 U) - 0.397
    for u in (1.0, 3.0, 6.0):
        mph = u / 0.44704
        assert float(length_to_breadth(u)) == pytest.approx(
            0.936 * math.exp(0.1147 * mph) + 0.461 * math.exp(-0.0692 * mph) - 0.397, rel=1e-3)
    assert float(length_to_breadth(30.0)) == 8.0


def test_ros_in_direction_geometry():
    lb = 3.0
    e = float(eccentricity(lb))
    assert float(ros_in_direction(1.0, 40, lb, 40)) == pytest.approx(1.0)
    assert float(ros_in_direction(1.0, 40, lb, 220)) == pytest.approx((1 - e) / (1 + e))
    assert float(ros_in_direction(1.0, 40, 1.0, 123)) == pytest.approx(1.0)


def test_ros_in_direction_matches_pyrothermel():
    pr = pytest.importorskip("pyrothermel")
    for code in ("GR2", "SH5", "TL8", "TU5"):
        for u, wdir, slope, aspect in [(0, 0, 20, 180), (2, 0, 0, 0), (5, 270, 15, 30), (12, 100, 0, 0)]:
            run = pr.PyrothermelRun(pr.FuelModel.from_existing(code), pr.MoistureScenario.from_existing(1, 1),
                                    u * 3.6, wind_direction=wdir, slope=slope, aspect=aspect)
            s = surface_fire(FM[code], D1L1, u, wdir, slope, aspect)
            lb = length_to_breadth(s.effective_wind_m_s)
            for az in (0, 37, 90, 150, 180, 260, 333):
                ref = run.run_surface_fire_in_direction_of_interest(az)["spread_rate"] / 3.6
                assert float(ros_in_direction(s.ros_m_s, s.dir_max_deg, lb, az)) == pytest.approx(ref, rel=1e-3)


# --------------------------------------------------------------------------- stencil geometry
def test_stencil_sizes():
    assert [len(stencil(r)) for r in (1, 2, 3, 4)] == [8, 16, 32, 48]


@pytest.mark.parametrize("move", stencil(4))
def test_crossed_cells(move):
    cells, corners = crossed_cells(*move)
    assert sum(f for _, _, f in cells) == pytest.approx(1.0)
    assert cells[0][:2] == (0, 0) and cells[-1][:2] == move
    # consecutive cells share an edge, or a corner listed in `corners`
    sides = {frozenset(c) for c in corners}
    for (r1, c1, _), (r2, c2, _) in zip(cells[:-1], cells[1:]):
        if abs(r2 - r1) + abs(c2 - c1) == 2:
            assert frozenset({(r2, c1), (r1, c2)}) in sides
        else:
            assert abs(r2 - r1) + abs(c2 - c1) == 1


# --------------------------------------------------------------------------- shapes
def test_flat_no_wind_is_a_circle():
    n, c = 221, 110
    rr, cc = np.mgrid[:n, :n]
    dist = np.hypot(rr - c, cc - c)
    ring = (dist > 80) & (dist < 100)
    for radius, tol in ((2, 0.03), (4, 0.01)):
        t = homogeneous(n, 0.1, 0.0, 1.0, (c, c), radius)
        speed = dist[ring] / t[ring]
        assert speed.max() == pytest.approx(0.1, rel=1e-9)        # exact along stencil directions
        assert speed.min() > 0.1 * (1 - tol), radius


@pytest.mark.parametrize("lb", [1.5, 2.0, 3.0])
def test_constant_wind_along_axis_gives_the_ellipse(lb):
    head, width, back = shape_of(lb, 90.0)
    assert head == pytest.approx(1.0, abs=0.01)
    assert width == pytest.approx(1.0, abs=0.10)                 # roadmap: LB within 10 %
    assert abs(back) <= 1.0                                      # back reach is only a few cells


def test_stencil_bias_bounds():
    """Pins the off-axis bias documented in spread.py (LB 2, default radius)."""
    heads, widths = [], []
    for wdir in range(0, 46, 5):
        h, w, _ = shape_of(2.0, float(wdir), head=80)
        heads.append(h)
        widths.append(w)
    assert min(heads) > 0.95 and max(heads) <= 1.0 + 1e-9
    assert max(abs(w - 1) for w in widths) < 0.04


def test_upslope_faster_than_downslope():
    n, c = 121, 60
    codes = np.full((n, n), "SH5")
    ros, dmax, lb = surface_fire_grid(codes, FM, D1L1, slope_deg=20, aspect_deg=180)  # faces south
    t = arrival_time(ros, dmax, lb, 30.0, [(c, c)])
    assert t[c - 40, c] < t[c + 40, c]           # north (upslope) burns first
    assert t[c, c - 40] == pytest.approx(t[c, c + 40])


@pytest.mark.parametrize("radius", [1, 2, 4])
def test_non_burnable_line_stops_the_fire(radius):
    n = 61
    rr, cc = np.mgrid[:n, :n]
    # (one-cell-wide wall, far side, a cell of the wall to open); ignition (40, 10) is on the near side
    cases = [(cc == 30, cc > 30, (50, 30)),       # straight north-south line
             (rr == cc, cc > rr, (50, 50))]       # diagonal staircase
    for wall, far, gap in cases:
        ros = np.where(wall, 0.0, 0.2)
        t = arrival_time(ros, 90.0, 3.0, 30.0, [(40, 10)], radius)   # wind pushes east, into the wall
        assert np.isinf(t[far]).all()
        assert np.isinf(t[wall]).all()
        ros[gap] = 0.2
        assert np.isfinite(arrival_time(ros, 90.0, 3.0, 30.0, [(40, 10)], radius)[far]).all()


def test_arrival_is_causal_and_starts_at_zero():
    rng = np.random.default_rng(1)
    n = 80
    ros = rng.uniform(0.02, 0.3, (n, n))
    ros[rng.random((n, n)) < 0.1] = 0.0           # scattered non-burnable cells
    ros[40, 40] = 0.2
    dirs = rng.uniform(0, 360, (n, n))
    lb = rng.uniform(1, 4, (n, n))
    t = arrival_time(ros, dirs, lb, 30.0, [(40, 40)])
    assert t[40, 40] == 0.0
    reached = np.isfinite(t)
    assert reached.sum() > 0.8 * n * n
    assert np.isinf(t[ros == 0]).all()
    rr, cc = np.mgrid[:n, :n]
    dist = 30.0 * np.hypot(rr - 40, cc - 40)
    # nothing arrives faster than the fastest head fire could carry it
    assert (t[reached] >= dist[reached] / ros.max() - 1e-9).all()


def test_monotonic_along_the_head_ray():
    t = homogeneous(101, 0.1, 90.0, 2.5, (50, 10))
    ray = t[50, 10:]
    assert np.all(np.diff(ray) > 0)


def test_multiple_ignitions_take_the_minimum():
    a = homogeneous(41, 0.1, 0.0, 1.0, (20, 5))
    b = homogeneous(41, 0.1, 0.0, 1.0, (20, 35))
    both = arrival_time(np.full((41, 41), 0.1), 0.0, 1.0, 1.0, [(20, 5), (20, 35)])
    assert np.allclose(both, np.minimum(a, b))


# --------------------------------------------------------------------------- grid helpers
def test_surface_fire_grid_matches_point_calls():
    codes = np.array([["SH5", "TL8"], ["NB", "TU5"]])
    ros, dmax, lb = surface_fire_grid(codes, FM, D1L1, wind_m_s=3, wind_from_deg=270)
    assert ros[1, 0] == 0.0 and lb[1, 0] == 1.0
    for (r, c), code in np.ndenumerate(codes):
        if code in FM:
            s = surface_fire(FM[code], D1L1, 3, 270)
            assert ros[r, c] == pytest.approx(float(s.ros_m_s))
            assert lb[r, c] == pytest.approx(float(length_to_breadth(s.effective_wind_m_s)))


def test_invalid_ignition():
    ros = np.full((5, 5), 0.1)
    ros[2, 2] = 0.0
    with pytest.raises(ValueError):
        arrival_time(ros, 0, 1, 30.0, [(2, 2)])
    with pytest.raises(ValueError):
        arrival_time(ros, 0, 1, 30.0, [(9, 0)])
    with pytest.raises(ValueError):
        arrival_time(ros, 0, 1, 30.0, [])


def test_cell_of_uses_the_upper_left_origin():
    # config.yaml grid: origin (597030, 4081800), 30 m
    assert cell_of(597030.0 + 15, 4081800.0 - 15, 597030.0, 4081800.0, 30.0) == (0, 0)
    assert cell_of(608670.0, 4076660.0, 597030.0, 4081800.0, 30.0) == (171, 388)


# --------------------------------------------------------------------------- unsteady weather
def _world(n=81):
    rng = np.random.default_rng(5)
    ros = rng.uniform(0.02, 0.2, (n, n))
    ros[20:60, 50] = 0.0                                   # wall with open ends
    ros[30:34, 20:24] = 0.0                                # lake
    dmax = np.full((n, n), 60.0)
    lb = rng.uniform(1.0, 3.0, (n, n))
    return ros, dmax, lb


@pytest.mark.parametrize("breaks", [[0.0], [0.0, 600.0, 1800.0, 3600.0], list(np.arange(0.0, 20000.0, 450.0))])
def test_unsteady_with_constant_fields_equals_arrival_time(breaks):
    from fire_model.spread import arrival_time_unsteady
    ros, dmax, lb = _world()
    ign = [(40, 10), (70, 70)]
    ref, ref_pred = arrival_time(ros, dmax, lb, 30.0, ign, 3, return_predecessors=True)
    t_end = float(np.nanmax(np.where(np.isfinite(ref), ref, np.nan))) + 1.0
    t, pred, interval = arrival_time_unsteady(lambda i: (ros, dmax, lb), breaks, t_end, 30.0, ign, 3)
    assert np.allclose(np.where(np.isfinite(ref), ref, -1), np.where(np.isfinite(t), t, -1), rtol=1e-9, atol=1e-6)
    reached = np.isfinite(t) & (pred >= 0)
    assert (t.ravel()[pred[reached]] <= t[reached]).all()            # predecessors burned earlier
    assert ((interval >= 0) == np.isfinite(t)).all()
    b = np.asarray(breaks)
    ok = np.isfinite(t)
    assert (b[interval[ok]] <= t[ok] + 1e-9).all()                   # ignited inside its interval


def test_unsteady_cuts_at_t_end_and_follows_the_wind():
    from fire_model.spread import arrival_time_unsteady
    n = 61
    ros = np.full((n, n), 0.1)
    lb = np.full((n, n), 3.0)
    east, north = np.full((n, n), 90.0), np.full((n, n), 0.0)
    fields = lambda i: (ros, east if i == 0 else north, lb)       # head east for 1 h, then north
    t, pred, interval = arrival_time_unsteady(fields, [0.0, 3600.0], 7200.0, 30.0, [(30, 30)], 4)
    assert np.isfinite(t).any() and (t[np.isfinite(t)] <= 7200.0).all()
    c = 30
    east_reach = np.isfinite(t[c, c + 1:]).sum()          # head east for 1 h: 0.1 m/s * 3600 s = 12 cells
    north_reach = np.isfinite(t[:c, c]).sum()             # ~0 in hour 1 (flank, LB 3), then head north for 1 h
    assert 11 <= east_reach <= 13 and 11 <= north_reach <= 13
    # the second hour's wind is not applied retroactively: a steady north wind from t = 0 reaches twice as far
    steady = arrival_time(ros, north, lb, 30.0, [(30, 30)], 4)
    assert np.isfinite(np.where(steady <= 7200, steady, np.inf)[:c, c]).sum() >= 2 * north_reach - 2
    # 12 cells north: hour 1 at the flank rate (progress carried over), the rest at the head rate
    flank = float(ros_in_direction(0.1, 90.0, 3.0, 0.0)) * 3600.0
    assert t[c - 12, c] == pytest.approx(3600.0 + (12 * 30.0 - flank) / 0.1, abs=30.0)
    assert (interval[np.isfinite(t)] <= 1).all() and (interval[c, c + 1:][np.isfinite(t[c, c + 1:])] == 0).all()
    with pytest.raises(ValueError):
        arrival_time_unsteady(fields, [10.0, 20.0], 100.0, 30.0, [(30, 30)])


def test_on_step_reports_every_reached_cell_once_including_ignition():
    """on_step masks are exactly interval == i, so flame recorded via on_step (as in run_fire_model.py
    --weather hourly) has no NaN at reached cells -- in particular not at the ignition cells -- and with
    constant fields equals the constant-weather flame."""
    from fire_model.export import flame_length_at_arrival
    from fire_model.spread import arrival_time_unsteady
    ros, dmax, lb = _world()
    heat = np.full(ros.shape, 5000.0)
    ign = [(40, 10), (70, 70)]
    breaks = [0.0, 600.0, 1800.0, 3600.0]
    flame = np.full(ros.shape, np.nan)
    masks = {}

    def record(i, new, f, pred_now):
        masks[i] = new.copy()
        flame[new] = flame_length_at_arrival(*f, pred_now)[new]

    t, pred, interval = arrival_time_unsteady(lambda i: (ros, dmax, lb, heat), breaks, 3600.0, 30.0, ign, 3,
                                              on_step=record)
    for i, m in masks.items():
        assert (m == (interval == i)).all()
    assert all(masks[0][rc] for rc in ign)
    reached = np.isfinite(t)
    assert not np.isnan(flame[reached]).any() and np.isnan(flame[~reached]).all()
    _, ref_pred = arrival_time(ros, dmax, lb, 30.0, ign, 3, return_predecessors=True)
    ref_flame = flame_length_at_arrival(ros, dmax, lb, heat, ref_pred)
    for rc in ign:                                       # no predecessor: head-fire flame, as in constant mode
        assert flame[rc] == pytest.approx(ref_flame[rc])
    assert np.allclose(flame[reached], ref_flame[reached])

    # ignition cell walled in: interval 0 has no front, but the ignition cell is still reported
    walled = np.zeros_like(ros)
    walled[40, 10] = 0.1
    seen = {}
    arrival_time_unsteady(lambda i: (walled, dmax, lb), [0.0, 600.0], 1200.0, 30.0, [(40, 10)], 3,
                          on_step=lambda i, new, f, p: seen.setdefault(i, new.copy()))
    assert seen[0][40, 10] and seen[0].sum() == 1 and not seen[1].any()
