"""fire_model/export.py: deployment, fire / random fire_trace rows, flame length, schema conformance."""
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fire_model.export import (Deployment, byram_flame_length, deploy_nodes, fire_rows,  # noqa: E402
                               flame_length_at_arrival, random_rows, sinks, spread_azimuth,
                               write_dataset)
from fire_model.inputs import Grid  # noqa: E402
from fire_model.rothermel import Moisture, load_fuel_models, surface_fire  # noqa: E402
from fire_model.spread import arrival_time, surface_fire_grid  # noqa: E402
from generated.models import FireTrace, Nodes  # noqa: E402

N = 61
GRID = Grid("EPSG:32635", 30.0, 600000.0, 4070000.0, N, N)
BOX = (600000.0, 4070000.0 - N * 30.0, 600000.0 + N * 30.0, 4070000.0)
MODELS = load_fuel_models()
MOIST = Moisture.scott_burgan(1, 1)


def as_records(df: pd.DataFrame) -> list[dict]:
    return [{k: (None if pd.isna(v) else v) for k, v in r.items()} for r in df.to_dict("records")]


@pytest.fixture(scope="module")
def run():
    """Small wind-driven TU5 fire with a non-burnable strip on the east edge."""
    codes = np.full((N, N), "TU5")
    codes[:, -5:] = "NB"
    ros, dmax, lb, heat = surface_fire_grid(codes, MODELS, MOIST, wind_m_s=2.0, wind_from_deg=270.0, with_heat=True)
    ign = (N // 2, 10)
    t, pred = arrival_time(ros, dmax, lb, GRID.cell_size_m, [ign], 4, return_predecessors=True)
    return codes, ros, dmax, lb, heat, ign, t, pred


# --------------------------------------------------------------------------- spread additions
def test_with_heat_matches_rothermel(run):
    codes, ros, dmax, lb, heat, *_ = run
    s = surface_fire(MODELS["TU5"], MOIST, 2.0, 270.0)
    assert heat[0, 0] == pytest.approx(float(s.heat_per_area_kj_m2))
    assert heat[0, -1] == 0
    # Byram: I = H * R at the head reproduces the Rothermel head intensity and flame length
    assert heat[0, 0] * ros[0, 0] == pytest.approx(float(s.intensity_kw_m), rel=1e-9)
    assert byram_flame_length(heat[0, 0] * ros[0, 0]) == pytest.approx(float(s.flame_length_m), rel=1e-3)


def test_predecessors_are_consistent(run):
    *_, ign, t, pred = run
    assert pred[ign] == -1
    assert (pred[~np.isfinite(t)] == -1).all()
    reached = np.isfinite(t) & (pred >= 0)
    assert reached.sum() == np.isfinite(t).sum() - 1
    # the fire reaches every cell later than its predecessor
    assert (t.ravel()[pred[reached]] < t[reached]).all()
    # same arrival times as without predecessors
    codes, ros, dmax, lb, *_ = run
    assert np.array_equal(t, arrival_time(ros, dmax, lb, GRID.cell_size_m, [ign], 4))


def test_spread_azimuth():
    pred = np.full((3, 3), -1)
    pred[0, 1] = 1 * 3 + 1          # from the centre to the north cell -> 0
    pred[1, 2] = 1 * 3 + 1          # -> east, 90
    pred[2, 1] = 1 * 3 + 1          # -> south, 180
    pred[2, 0] = 0 * 3 + 2          # from the north-east corner to the south-west corner -> 225
    az = spread_azimuth(pred)
    assert az[0, 1] == pytest.approx(0) and az[1, 2] == pytest.approx(90)
    assert az[2, 1] == pytest.approx(180) and az[2, 0] == pytest.approx(225)
    assert np.isnan(az[1, 1])


def test_flame_length_head_versus_back(run):
    codes, ros, dmax, lb, heat, ign, t, pred = run
    fl = flame_length_at_arrival(ros, dmax, lb, heat, pred)
    head = byram_flame_length(heat[0, 0] * ros[0, 0])
    r = ign[0]
    assert fl[ign] == pytest.approx(head)
    assert fl[r, ign[1] + 20] == pytest.approx(head, rel=0.05)      # downwind: head fire
    assert fl[r, ign[1] - 8] < 0.6 * head                           # upwind: backing fire
    assert (fl[np.isfinite(t)] > 0).all()


# --------------------------------------------------------------------------- deployment
def test_grid_deployment(run):
    codes = run[0]
    elev = np.arange(N * N, dtype="float32").reshape(N, N)
    dep = Deployment("D1", BOX, "grid", spacing_m=300.0)
    nodes = deploy_nodes(dep, GRID, elev, codes, far_from=(600000.0, 4070000.0))
    assert nodes["node_id"].tolist() == list(range(len(nodes)))
    assert (nodes["role"] == "sink").sum() == 1 and nodes.loc[0, "role"] == "sink"
    assert (nodes["fuel_model"] == "TU5").all()                      # nodes on the NB strip are skipped
    sink = nodes.iloc[0]
    d = np.hypot(nodes["x"] - 600000.0, nodes["y"] - 4070000.0)
    assert d[0] == d.max()                                           # sink furthest from `far_from`
    r = np.floor((4070000.0 - sink["y"]) / 30).astype(int)
    c = np.floor((sink["x"] - 600000.0) / 30).astype(int)
    assert sink["elevation_m"] == pytest.approx(elev[r, c])
    for rec in as_records(nodes):
        Nodes(**rec)


def test_random_deployment_is_seeded(run):
    codes = run[0]
    elev = np.zeros((N, N), dtype="float32")
    a = deploy_nodes(Deployment("D2", BOX, "random", n_nodes=40, seed=3), GRID, elev, codes)
    b = deploy_nodes(Deployment("D2", BOX, "random", n_nodes=40, seed=3), GRID, elev, codes)
    c = deploy_nodes(Deployment("D2", BOX, "random", n_nodes=40, seed=4), GRID, elev, codes)
    assert len(a) == 40 and a.equals(b) and not a.equals(c)
    assert (a["fuel_model"] != "NB").all()
    assert a["x"].between(BOX[0], BOX[2]).all() and a["y"].between(BOX[1], BOX[3]).all()


def test_deployment_errors(run):
    codes = run[0]
    elev = np.zeros((N, N), dtype="float32")
    with pytest.raises(ValueError):
        Deployment("D", (1, 0, 0, 1))
    with pytest.raises(ValueError):
        Deployment("D", BOX, "hexagonal")
    with pytest.raises(ValueError):                                   # sink on the non-burnable strip
        deploy_nodes(Deployment("D", BOX, sink_xy=(BOX[2] - 15, BOX[3] - 15), spacing_m=300), GRID, elev, codes)
    with pytest.raises(ValueError):                                   # box entirely non-burnable
        deploy_nodes(Deployment("D", (BOX[2] - 140, BOX[1], BOX[2], BOX[3]), spacing_m=30), GRID, elev, codes)


# --------------------------------------------------------------------------- fire_trace
def test_fire_and_random_rows(run, tmp_path):
    codes, ros, dmax, lb, heat, ign, t, pred = run
    elev = np.zeros((N, N), dtype="float32")
    nodes = deploy_nodes(Deployment("D1", BOX, "grid", spacing_m=210.0), GRID, elev, codes)
    flame = flame_length_at_arrival(ros, dmax, lb, heat, pred)
    duration = float(np.nanpercentile(np.where(np.isfinite(t), t, np.nan), 50))
    fire = fire_rows(nodes, GRID, "F1", t, flame, duration, fail_margin_s=60.0)
    assert len(fire) == len(nodes)
    failed = [r for r in fire if r["fail_mode"] == "fire"]
    survived = [r for r in fire if r["fail_mode"] == "none"]
    assert failed and survived
    for r in failed:
        assert r["t_arrival_s"] <= duration and r["flame_length_m"] > 0
        assert r["t_fail_s"] == pytest.approx(max(0.0, r["t_arrival_s"] - 60.0))
    assert all(r["t_arrival_s"] is None and r["t_fail_s"] is None for r in survived)

    rnd = random_rows(fire, seed=1)
    assert random_rows(fire, seed=1) == rnd and random_rows(fire, seed=2) != rnd
    assert [r["node_id"] for r in rnd] == sorted(r["node_id"] for r in fire)
    assert sorted(r["t_fail_s"] for r in rnd if r["t_fail_s"] is not None) == \
        sorted(r["t_fail_s"] for r in failed)
    assert all(r["t_arrival_s"] is None and r["flame_length_m"] is None for r in rnd)
    assert {r["fail_mode"] for r in rnd} == {"random", "none"}
    with pytest.raises(ValueError):
        random_rows(fire + fire_rows(nodes, GRID, "F2", t, flame), seed=0)

    for rec in fire + rnd:
        FireTrace(**rec)

    # written files pass the validator's schema and fire_trace checks
    write_dataset(tmp_path, nodes, fire + rnd)
    sys.path.insert(0, str(ROOT / "scripts"))
    import validate_dataset as v
    rep = v.Report()
    nd = v.read_nodes_checked(rep, tmp_path / "nodes" / "D1.csv")
    ft = v.read_parquet_checked(rep, tmp_path / "fire_trace.parquet", "fire_trace")
    assert nd is not None and ft is not None
    v.check_pk(rep, "nodes", nd, "nodes")
    v.check_pk(rep, "fire_trace", ft, "fire_trace")
    v.check_fire_trace(rep, ft)
    v.check_failure_count_fairness(rep, ft)
    assert rep.total("error") == 0 and rep.total("warning") == 0
    assert len(nd) == len(nodes) and len(ft) == 2 * len(nodes)


def _fire(times: dict[int, float | None]) -> list[dict]:
    return [dict(fire_id="F", deployment_id="D", failure_model="fire", node_id=n, t_arrival_s=t, flame_length_m=None,
                 t_fail_s=t, fail_mode="none" if t is None else "fire") for n, t in times.items()]


def _fails(rows: list[dict]) -> dict[int, float]:
    return {r["node_id"]: r["t_fail_s"] for r in rows if r["t_fail_s"] is not None}


def test_random_rows_keep_sink_that_survives():
    # Half the nodes fail in the fire run, the sink (0) survives. Without `keep` some seeds fail the sink.
    fire = _fire({n: (100.0 * n if n % 2 else None) for n in range(20)})
    fire_times = sorted(_fails(fire).values())
    assert any(0 in _fails(random_rows(fire, seed=s)) for s in range(50))
    for s in range(50):
        rnd = random_rows(fire, seed=s, keep=[0])
        assert 0 not in _fails(rnd)
        assert sorted(_fails(rnd).values()) == fire_times
        assert next(r for r in rnd if r["node_id"] == 0)["fail_mode"] == "none"
        FireTrace(**rnd[0])


def test_random_rows_keep_sink_that_fails():
    # The sink fails in the fire run: it fails at the same time in the random run, the others are matched.
    fire = _fire({0: 500.0, 1: 100.0, 2: 200.0, 3: None, 4: None, 5: None})
    for s in range(20):
        rnd = random_rows(fire, seed=s, keep=[0])
        f = _fails(rnd)
        assert f[0] == 500.0 and sorted(f.values()) == [100.0, 200.0, 500.0]
        assert next(r for r in rnd if r["node_id"] == 0)["fail_mode"] == "random"


def test_random_rows_keep_rejects_unknown_node():
    with pytest.raises(ValueError):
        random_rows(_fire({0: None, 1: 10.0}), keep=[7])


def test_sinks():
    nodes = pd.DataFrame(dict(node_id=[0, 1, 2], role=["sink", "sensor", "sensor"]))
    assert sinks(nodes) == [0]


def test_fail_margin_clips_at_zero(run):
    codes, ros, dmax, lb, heat, ign, t, pred = run
    x, y = GRID.centres()
    nodes = pd.DataFrame(dict(deployment_id="D", node_id=[0], x=[x[ign[1]]], y=[y[ign[0]]]))
    (row,) = fire_rows(nodes, GRID, "F", t, np.ones_like(t), fail_margin_s=600.0)
    assert row["t_arrival_s"] == 0 and row["t_fail_s"] == 0
    with pytest.raises(ValueError):
        fire_rows(nodes, GRID, "F", t, np.ones_like(t), fail_margin_s=-1)


def test_byram_si_constant():
    # 0.45 ft * (I / 3.4614 kW/m per Btu/ft/s)^0.46 == 0.0775 m * I^0.46
    btu_ft_s = 1.055056 / 0.3048
    assert 0.45 * 0.3048 * btu_ft_s ** -0.46 == pytest.approx(0.0775, rel=2e-3)
    assert math.isclose(byram_flame_length(0.0), 0.0)
