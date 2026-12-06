#!/usr/bin/env python3
"""Mock fire_trace generator (NOT Rothermel).

Arrival times come from an analytic elliptical spread (ignition at the rear focus,
straight-line distance, no terrain or fuel). The output contract (fire_trace schema)
is what the real fire model must reproduce; replace fire_rows() when it exists.

Random-failure rows: same failure count and same time multiset as the fire run,
nodes chosen uniformly at random. TODO(decision): matching method.

Usage: python scripts/make_mock_fire_trace.py data_mock_fire --n-nodes 60
"""
from __future__ import annotations

import argparse
import math
import random
import sys
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from generated.pyarrow_schemas import SCHEMAS  # noqa: E402

FLAME_A, FLAME_B = 0.5, 0.25                 # placeholder: flame = A + B * ROS[m/min]
BOX = (598000.0, 4062000.0, 618000.0, 4080000.0)   # placeholder deployment box, EPSG:32635


@dataclass(frozen=True)
class FireConfig:
    fire_id: str
    ignition_x: float
    ignition_y: float
    head_bearing_deg: float      # direction of fastest spread, clockwise from north
    ros_head_m_min: float
    lb_ratio: float = 2.0        # length-to-breadth ratio, >= 1 (1 = circle)
    duration_s: float = 6 * 3600.0

    def __post_init__(self) -> None:
        if self.lb_ratio < 1 or self.ros_head_m_min <= 0 or self.duration_s <= 0:
            raise ValueError(f"invalid fire config: {self}")


# Placeholder scenarios. F03 is intentionally slow/short so it may reach no node.
FIRES = [
    FireConfig("F01", 603000.0, 4070000.0, 90.0, 30.0, 2.5, 6 * 3600.0),
    FireConfig("F02", 603000.0, 4070000.0, 200.0, 20.0, 2.0, 4 * 3600.0),
    FireConfig("F03", 603000.0, 4070000.0, 45.0, 5.0, 1.5, 3600.0),
]


def ros_m_s(cfg: FireConfig, bearing_rad: float) -> float:
    """Spread rate toward `bearing_rad` (clockwise from north), ellipse with rear-focus ignition."""
    e = math.sqrt(1.0 - 1.0 / cfg.lb_ratio**2)
    phi = bearing_rad - math.radians(cfg.head_bearing_deg)
    r = cfg.ros_head_m_min * (1.0 - e) / (1.0 - e * math.cos(phi))
    return r / 60.0


def _row(fire_id, deployment_id, model, node_id, arr, flame, fail, mode) -> dict:
    return dict(fire_id=fire_id, deployment_id=deployment_id, failure_model=model, node_id=node_id,
                t_arrival_s=arr, flame_length_m=flame, t_fail_s=fail, fail_mode=mode)


def fire_rows(nodes: pd.DataFrame, deployment_id: str, cfg: FireConfig, delta_s: float) -> list[dict]:
    rows = []
    for node_id, x, y in zip(nodes["node_id"], nodes["x"], nodes["y"]):
        dx, dy = float(x) - cfg.ignition_x, float(y) - cfg.ignition_y
        dist = math.hypot(dx, dy)
        r = ros_m_s(cfg, math.atan2(dx, dy)) if dist > 0 else cfg.ros_head_m_min / 60.0
        t_arr = dist / r
        if t_arr <= cfg.duration_s:
            flame = FLAME_A + FLAME_B * r * 60.0
            rows.append(_row(cfg.fire_id, deployment_id, "fire", int(node_id), t_arr, flame,
                             max(0.0, t_arr - delta_s), "fire"))
        else:
            rows.append(_row(cfg.fire_id, deployment_id, "fire", int(node_id), None, None, None, "none"))
    return rows


def random_rows(node_ids: list[int], fire: list[dict], fire_id: str, deployment_id: str,
                rng: random.Random) -> list[dict]:
    times = [r["t_fail_s"] for r in fire if r["t_fail_s"] is not None]
    chosen = rng.sample(sorted(node_ids), len(times))
    rng.shuffle(times)
    fail = dict(zip(chosen, times))
    return [_row(fire_id, deployment_id, "random", n, None, None, fail.get(n),
                 "random" if n in fail else "none") for n in sorted(node_ids)]


def build_fire_trace(nodes: pd.DataFrame, deployment_id: str, fires: list[FireConfig],
                     delta_s: float = 0.0, seed: int = 0) -> list[dict]:
    ids = [int(n) for n in nodes["node_id"]]
    rows: list[dict] = []
    for cfg in fires:
        fr = fire_rows(nodes, deployment_id, cfg, delta_s)
        rng = random.Random(f"{seed}:{cfg.fire_id}")
        rows += fr + random_rows(ids, fr, cfg.fire_id, deployment_id, rng)
    return rows


def make_mock_nodes(deployment_id: str, n: int, seed: int) -> pd.DataFrame:
    """Temporary synthetic deployment (schema-valid nodes.csv); real nodes.csv comes later."""
    rng = random.Random(seed)
    xmin, ymin, xmax, ymax = BOX
    rows = [dict(deployment_id=deployment_id, node_id=0, x=(xmin + xmax) / 2, y=(ymin + ymax) / 2,
                 elevation_m=300.0, role="sink", fuel_model="TU1", tx_power_dbm=14.0,
                 battery_init_j=2000.0, sf_init=9)]
    for i in range(1, n):
        rows.append(dict(deployment_id=deployment_id, node_id=i, x=round(rng.uniform(xmin, xmax), 1),
                         y=round(rng.uniform(ymin, ymax), 1), elevation_m=round(rng.uniform(50, 600), 1),
                         role="sensor", fuel_model="TU1", tx_power_dbm=14.0, battery_init_j=2000.0, sf_init=9))
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--nodes", type=Path, help="existing nodes csv; otherwise a synthetic one is generated")
    ap.add_argument("--n-nodes", type=int, default=60)
    ap.add_argument("--deployment-id", default="D1")
    ap.add_argument("--delta-s", type=float, default=0.0, help="radiant-heat margin before arrival (open decision)")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    if a.nodes:
        nodes = pd.read_csv(a.nodes)
    else:
        nodes = make_mock_nodes(a.deployment_id, a.n_nodes, a.seed)
        (a.out / "nodes").mkdir(parents=True, exist_ok=True)
        nodes.to_csv(a.out / "nodes" / f"{a.deployment_id}.csv", index=False)

    rows = build_fire_trace(nodes, a.deployment_id, FIRES, a.delta_s, a.seed)
    a.out.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMAS["fire_trace"]), a.out / "fire_trace.parquet")

    for cfg in FIRES:
        k = sum(r["fire_id"] == cfg.fire_id and r["failure_model"] == "fire" and r["t_fail_s"] is not None
                for r in rows)
        print(f"{cfg.fire_id}: {k}/{len(nodes)} nodes reached")
    print(f"fire_trace written to {a.out}")


if __name__ == "__main__":
    main()