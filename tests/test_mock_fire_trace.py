import math
import sys
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import make_mock_fire_trace as m  # noqa: E402
from generated.pyarrow_schemas import SCHEMAS  # noqa: E402

E = math.sqrt(1 - 1 / 4)  # eccentricity for lb_ratio = 2
CFG = m.FireConfig("T", 0.0, 0.0, 90.0, 60.0, lb_ratio=2.0, duration_s=1e5)  # head: 1 m/s, due east


def nodes_df(points):
    return pd.DataFrame({"node_id": range(len(points)),
                         "x": [p[0] for p in points], "y": [p[1] for p in points]})


def by_node(rows, model):
    return {r["node_id"]: r for r in rows if r["failure_model"] == model}


def ring(n=30, radius=2000.0):
    return [(radius * math.cos(2 * math.pi * i / n), radius * math.sin(2 * math.pi * i / n)) for i in range(n)]


def test_arrival_follows_ellipse():
    pts = [(1000, 0), (-1000, 0), (0, 1000), (1e6, 0)]   # head, back, flank, out of reach
    f = by_node(m.build_fire_trace(nodes_df(pts), "D", [CFG]), "fire")
    assert f[0]["t_arrival_s"] == pytest.approx(1000.0)
    assert f[2]["t_arrival_s"] == pytest.approx(1000 / (1 - E))
    assert f[1]["t_arrival_s"] == pytest.approx(1000 * (1 + E) / (1 - E))
    assert f[0]["t_arrival_s"] < f[2]["t_arrival_s"] < f[1]["t_arrival_s"]
    assert f[3]["t_arrival_s"] is None and f[3]["t_fail_s"] is None and f[3]["fail_mode"] == "none"


def test_delta_shifts_failure_not_arrival():
    pts = [(1000, 0)]
    f = by_node(m.build_fire_trace(nodes_df(pts), "D", [CFG], delta_s=100.0), "fire")[0]
    assert f["t_arrival_s"] == pytest.approx(1000.0) and f["t_fail_s"] == pytest.approx(900.0)
    f = by_node(m.build_fire_trace(nodes_df(pts), "D", [CFG], delta_s=1e9), "fire")[0]
    assert f["t_fail_s"] == 0.0


def test_random_matches_fire_count_and_times():
    cfg = m.FireConfig("T", 0.0, 0.0, 90.0, 60.0, lb_ratio=2.0, duration_s=5000.0)
    rows = m.build_fire_trace(nodes_df(ring()), "D", [cfg], seed=1)
    fire, rnd = by_node(rows, "fire"), by_node(rows, "random")
    ft = sorted(r["t_fail_s"] for r in fire.values() if r["t_fail_s"] is not None)
    rt = sorted(r["t_fail_s"] for r in rnd.values() if r["t_fail_s"] is not None)
    assert 0 < len(ft) < 30
    assert ft == rt
    assert all(r["t_arrival_s"] is None and r["flame_length_m"] is None for r in rnd.values())
    assert all((r["fail_mode"] == "random") == (r["t_fail_s"] is not None) for r in rnd.values())


def test_no_fire_reach_means_no_random_failures():
    cfg = m.FireConfig("T", 0.0, 0.0, 90.0, 60.0, duration_s=1.0)
    rows = m.build_fire_trace(nodes_df(ring()), "D", [cfg])
    assert all(r["t_fail_s"] is None and r["fail_mode"] == "none" for r in rows)


def test_row_invariants_and_unique_keys():
    rows = m.build_fire_trace(nodes_df(ring()), "D", [CFG, m.FireConfig("U", 0, 0, 10, 20)])
    assert len(rows) == 2 * 2 * 30
    keys = [(r["fire_id"], r["deployment_id"], r["failure_model"], r["node_id"]) for r in rows]
    assert len(keys) == len(set(keys))
    for r in by_node(rows, "fire").values():
        pass
    for r in rows:
        if r["failure_model"] == "fire" and r["t_arrival_s"] is not None:
            assert r["t_fail_s"] <= r["t_arrival_s"] and r["fail_mode"] == "fire"


def test_deterministic_and_seed_sensitive():
    cfg = m.FireConfig("T", 0.0, 0.0, 90.0, 60.0, lb_ratio=2.0, duration_s=1e5)
    n = nodes_df(ring())
    assert m.build_fire_trace(n, "D", [cfg], seed=1) == m.build_fire_trace(n, "D", [cfg], seed=1)
    assert m.build_fire_trace(n, "D", [cfg], seed=1) != m.build_fire_trace(n, "D", [cfg], seed=2)


def test_conforms_to_pyarrow_schema():
    rows = m.build_fire_trace(m.make_mock_nodes("D", 20, 0), "D", m.FIRES)
    assert pa.Table.from_pylist(rows, schema=SCHEMAS["fire_trace"]).num_rows == len(rows)


def test_invalid_config_rejected():
    with pytest.raises(ValueError):
        m.FireConfig("T", 0, 0, 0, 10.0, lb_ratio=0.5)