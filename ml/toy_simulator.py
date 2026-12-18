"""
toy_simulator.py  (v0.2, targets schemas.yaml v0.1)

Synthetic toy "multiverse" for the fire-aware sensor network testbed. It is a
stand-in for the real fire model + network model (OMNeT++/INET-FLoRa, SimPy as
backup) and writes exactly the tables defined in schemas.yaml, so real
simulator output can later replace it without touching the evaluation code.

Output layout under --output-dir:
    scenario_manifest.parquet            (schema table: scenario_manifest)
    telemetry/network_telemetry.parquet  (schema table: network_telemetry)
    labels/link_failure_labels.parquet   (schema table: link_failure_labels)
    fire_trace.parquet                   (schema table: fire_trace)
    deployments/<deployment_id>/nodes.csv(schema table: nodes)
    toy_scenario_summary.csv             (NOT a schema table: wind/seed/positive
                                          ratios per scenario, for reports only)

What this toy generates (and what it does not)
- One fire per fire_id. Spread follows a wind-driven ellipse with the ignition
  point at a focus (a toy approximation, not Rothermel). Wind direction, wind
  speed, head-fire speed, ignition point and node placement all differ per
  scenario and are drawn from explicit seeds.
- Routing is a shortest-path tree to a single sink (protocol = "tree"). Node
  failures come from the fire only (failure_model = "fire"). The "random"
  failure model, energy depletion and multiple sinks are NOT generated here.
- Split is assigned at fire_id level (schema rule).

Design decisions taken for the open schema TODO(decision) items (toy only)
- t_fail_s = t_arrival_s (no radiant-heat margin).
- Label definition is node-level sink reachability. y_disconnect is True if a
  node that is connected at time t loses its route to the sink in (t, t+H].
- Two horizons are written (60 s and 120 s); evaluation picks one.
- Label rows exist only for nodes that are connected at t (prediction
  candidates). Nodes that are already disconnected are not label rows, so they
  drop out of an inner join with telemetry. Rows whose horizon would run past the
  end of the simulation (t + H > T_sim) are not labelled (no right-censoring).
- t_disconnect_s is the exact (continuous) time of the loss of reachability and
  is null if the node does not lose it within the simulated period [0, T_sim].
- cause: "fire" if the node itself burns at t_disconnect_s, "topology" if it is
  alive but lost its route because other nodes burned, "none" for negatives.
  "energy" and "random" never occur in the toy.
- The sink is assumed hardened (it does not fail) unless sink_can_fail=True, and
  sink rows are not written to telemetry/labels: the sink is the destination of
  reachability, not a prediction candidate.

Telemetry never contains fire-derived columns. The only coupling between fire
and telemetry is causal: links and queues degrade as the fire front approaches
(internal "stress" derived from time-to-arrival), plus fire-independent
transient fades so that simple PDR heuristics produce false alarms. Stress and
arrival times are never exported to telemetry.

All randomness comes from seeded numpy Generators (no global RNG state), so a
given master_seed reproduces the dataset exactly.

Example:
    python toy_simulator.py --output-dir generated/toy_multiverse --n-scenarios 20
"""

from __future__ import annotations

import argparse
import math
import warnings
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd

SCHEMA_VERSION = "0.1"
PROTOCOL = "tree"
FAILURE_MODEL = "fire"
# Placeholders: the toy has no git history for the fire/network models.
CODE_COMMIT_FIRE_MODEL = "toy-simulator"
CODE_COMMIT_NETWORK_MODEL = "toy-simulator"

SINK_ID = 0
DEFAULT_HORIZONS_S = (60.0, 120.0)

# Fire-model constants (toy values, calibrated so that part of the deployment
# burns within the simulated period and part survives).
WIND_SPEED_RANGE_MPS = (3.0, 12.0)
ROS_HEAD_RANGE_MPS = (1.5, 3.0)
LB_PER_MPS_WIND = 0.06

# Network-model constants (toy values).
OWN_PKTS_PER_S = 1.0         # own packets generated per second per sensor
E_TX_PER_PKT_J = 0.005       # transmit energy per packet
E_IDLE_PER_WINDOW_J = 0.05   # idle drain per window
BATTERY_INIT_J = 1000.0
TX_POWER_DBM = 14.0

# --------------------------------------------------------------------------
# Expected schema (columns, enums, nullability) used by validate_tables().
# --------------------------------------------------------------------------
MANIFEST_COLUMNS = [
    "scenario_id", "fire_id", "deployment_id", "protocol", "failure_model",
    "seed", "fire_seed", "split", "code_commit_fire_model",
    "code_commit_network_model", "schema_version",
]
TELEMETRY_COLUMNS = [
    "schema_version", "scenario_id", "seed", "t", "node_id", "window_s",
    "is_alive", "battery_j", "tx_energy_j", "parent_id", "hop_to_sink",
    "n_neighbors", "rssi_mean_dbm", "snr_mean_db", "pdr_window", "pkts_tx",
    "pkts_rx", "pkts_fwd", "pkts_drop", "queue_len", "latency_mean_s",
]
TELEMETRY_NULLABLE = {
    "parent_id", "hop_to_sink", "rssi_mean_dbm", "snr_mean_db", "pdr_window",
    "latency_mean_s",
}
LABEL_COLUMNS = [
    "scenario_id", "node_id", "t", "horizon_s", "y_disconnect",
    "t_disconnect_s", "cause",
]
FIRE_TRACE_COLUMNS = [
    "fire_id", "deployment_id", "failure_model", "node_id", "t_arrival_s",
    "flame_length_m", "t_fail_s", "fail_mode",
]
NODES_COLUMNS = [
    "deployment_id", "node_id", "x", "y", "elevation_m", "role", "fuel_model",
    "tx_power_dbm", "battery_init_j", "sf_init",
]
# Columns that must never appear in network_telemetry (schema convention
# "no_fire_info_in_telemetry" plus label fields).
FORBIDDEN_TELEMETRY_COLUMNS = {
    "fire_id", "t_arrival_s", "flame_length_m", "t_fail_s", "fail_mode",
    "y_disconnect", "t_disconnect_s", "cause", "horizon_s",
    "is_connected_to_sink",
}


# --------------------------------------------------------------------------
# Data containers
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class FireParams:
    fire_id: str
    fire_seed: int
    wind_dir_deg: float        # direction the fire is driven toward (0 = +x, CCW)
    wind_speed_mps: float
    ros_head_mps: float        # head-fire rate of spread
    length_to_breadth: float   # ellipse length-to-breadth ratio (>= 1)
    ignition_xy: tuple[float, float]


@dataclass
class ScenarioData:
    scenario_id: str
    fire_id: str
    deployment_id: str
    seed: int
    telemetry: pd.DataFrame
    labels: pd.DataFrame
    fire_trace: pd.DataFrame
    nodes: pd.DataFrame
    graph: nx.Graph


# --------------------------------------------------------------------------
# Fire model (toy): wind-driven ellipse, ignition at a focus
# --------------------------------------------------------------------------
def make_fire_params(
    fire_id: str,
    fire_seed: int,
    wind_dir_deg: float,
    area_size: float = 1000.0,
) -> FireParams:
    """
    Draw fire parameters for one fire_id. Ignition is placed on the upwind side
    of the area (opposite to the wind direction) so that every wind direction
    produces a fire that sweeps across the deployment.
    """
    rng = np.random.default_rng(fire_seed)
    wind_speed = float(rng.uniform(*WIND_SPEED_RANGE_MPS))
    ros_head = float(rng.uniform(*ROS_HEAD_RANGE_MPS))
    length_to_breadth = 1.0 + LB_PER_MPS_WIND * wind_speed

    theta = math.radians(wind_dir_deg)
    u = np.array([math.cos(theta), math.sin(theta)])
    perp = np.array([-u[1], u[0]])
    center = np.array([area_size / 2.0, area_size / 2.0])
    ignition = center - 0.55 * area_size * u + rng.uniform(-0.3, 0.3) * area_size * perp
    ignition = np.clip(ignition, 0.0, area_size)

    return FireParams(
        fire_id=fire_id,
        fire_seed=int(fire_seed),
        wind_dir_deg=float(wind_dir_deg % 360.0),
        wind_speed_mps=wind_speed,
        ros_head_mps=ros_head,
        length_to_breadth=length_to_breadth,
        ignition_xy=(float(ignition[0]), float(ignition[1])),
    )


def fire_arrival(coords: np.ndarray, fire: FireParams) -> tuple[np.ndarray, np.ndarray]:
    """
    Arrival time of the fire front at each node and the local rate of spread.

    With the ignition at a focus of the ellipse, the rate of spread along the
    ray at angle phi from the wind direction is
        R(phi) = R_head * (1 - e) / (1 - e * cos(phi)),  e = sqrt(1 - 1/LB^2),
    so the arrival time at distance d along that ray is d / R(phi).
    """
    d = coords - np.asarray(fire.ignition_xy)
    dist = np.hypot(d[:, 0], d[:, 1])
    theta = math.radians(fire.wind_dir_deg)
    u = np.array([math.cos(theta), math.sin(theta)])
    cos_phi = np.where(dist > 0, (d @ u) / np.where(dist > 0, dist, 1.0), 1.0)
    e = math.sqrt(1.0 - 1.0 / fire.length_to_breadth ** 2)
    ros = fire.ros_head_mps * (1.0 - e) / (1.0 - e * cos_phi)
    return dist / ros, ros


# --------------------------------------------------------------------------
# Deployment and routing
# --------------------------------------------------------------------------
def place_nodes(
    deployment_seed: int,
    n_nodes: int,
    area_size: float,
    comm_radius: float,
    max_attempts: int = 500,
) -> tuple[np.ndarray, list[list[int]]]:
    """
    Random sensor placement with the sink at the area center. A placement is
    accepted only if every sensor can reach the sink at t = 0 (so that every
    sensor is a prediction candidate at the start).
    """
    rng = np.random.default_rng(deployment_seed)
    for _ in range(max_attempts):
        coords = rng.uniform(100.0, area_size - 100.0, size=(n_nodes, 2))
        coords[SINK_ID] = np.array([area_size / 2.0, area_size / 2.0])
        dmat = np.linalg.norm(coords[:, None, :] - coords[None, :, :], axis=-1)
        adj = [
            [j for j in range(n_nodes) if j != i and dmat[i, j] <= comm_radius]
            for i in range(n_nodes)
        ]
        hop, _ = bfs_tree(adj, np.ones(n_nodes, dtype=bool))
        if (hop >= 0).all():
            return coords, adj
    raise RuntimeError(
        f"Could not find a fully connected placement in {max_attempts} attempts "
        f"(seed={deployment_seed}). Increase comm_radius or n_nodes."
    )


def bfs_tree(adj: list[list[int]], alive: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """
    Shortest-path tree to the sink over alive nodes. Returns hop count and
    parent per node (-1 if unreachable). Neighbors are visited in ascending
    node_id order, so the tree is deterministic.
    """
    n = len(adj)
    hop = np.full(n, -1, dtype=int)
    parent = np.full(n, -1, dtype=int)
    if not alive[SINK_ID]:
        return hop, parent
    hop[SINK_ID] = 0
    queue = deque([SINK_ID])
    while queue:
        u = queue.popleft()
        for v in adj[u]:
            if alive[v] and hop[v] < 0:
                hop[v] = hop[u] + 1
                parent[v] = u
                queue.append(v)
    return hop, parent


def disconnect_schedule(
    adj: list[list[int]],
    t_fail: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Exact time at which each node loses its route to the sink, and why.

    Connectivity only changes when a node fails, so failures are processed in
    time order. Returns (t_disc, cause); t_disc = inf if the node never loses
    reachability, 0.0 if it is unreachable from the start.
    """
    n = len(adj)
    alive = np.ones(n, dtype=bool)
    hop, _ = bfs_tree(adj, alive)
    reach = hop >= 0
    t_disc = np.full(n, np.inf)
    cause = np.full(n, "none", dtype=object)
    t_disc[~reach] = 0.0

    for tau in np.unique(t_fail[np.isfinite(t_fail)]):
        failing = np.where(t_fail == tau)[0]
        alive[failing] = False
        hop, _ = bfs_tree(adj, alive)
        new_reach = hop >= 0
        for i in np.where(reach & ~new_reach)[0]:
            t_disc[i] = tau
            cause[i] = "fire" if i in failing else "topology"
        reach = new_reach
    return t_disc, cause


# --------------------------------------------------------------------------
# One scenario
# --------------------------------------------------------------------------
def generate_single_scenario(
    scenario_id: str,
    fire: FireParams,
    deployment_id: str,
    deployment_seed: int,
    net_seed: int,
    n_nodes: int = 25,
    area_size: float = 1000.0,
    comm_radius: float = 320.0,
    n_steps: int = 30,
    step_dt_s: float = 10.0,
    horizons_s: tuple[float, ...] = DEFAULT_HORIZONS_S,
    sink_can_fail: bool = False,
    fade_prob: float = 0.05,
    stress_tau_s: float = 20.0,
) -> ScenarioData:
    """
    Generate telemetry, labels, fire_trace and nodes for one scenario.

    Telemetry is sampled at t = dt, 2*dt, ..., n_steps*dt (t is the END of each
    aggregation window of length window_s = dt). T_sim = n_steps * dt.
    """
    coords, adj = place_nodes(deployment_seed, n_nodes, area_size, comm_radius)
    rng = np.random.default_rng(net_seed)
    dt = float(step_dt_s)
    t_sim = n_steps * dt

    arrival, ros_local = fire_arrival(coords, fire)

    # Failure times: sensors burn on arrival (within the simulated period).
    t_fail = np.where(arrival <= t_sim, arrival, np.inf)
    if not sink_can_fail:
        t_fail[SINK_ID] = np.inf

    t_disc, cause_node = disconnect_schedule(adj, t_fail)

    n_own = max(1, int(round(OWN_PKTS_PER_S * dt)))
    sensors = np.arange(n_nodes)[np.arange(n_nodes) != SINK_ID]
    battery = np.full(n_nodes, BATTERY_INIT_J)

    cols: dict[str, list] = {c: [] for c in TELEMETRY_COLUMNS}
    reach_grid = np.zeros((n_steps, n_nodes), dtype=bool)
    t_grid = dt * np.arange(1, n_steps + 1)

    for k, t in enumerate(t_grid):
        alive = t < t_fail
        hop, parent = bfs_tree(adj, alive)
        connected = hop >= 0
        reach_grid[k] = connected

        # Internal degradation driver. Never exported.
        stress = np.exp(-np.clip(arrival - t, 0.0, None) / stress_tau_s)
        fade = rng.random(n_nodes) < fade_prob
        fade_level = rng.uniform(0.3, 0.8, n_nodes)
        s_eff = np.maximum(stress, np.where(fade, fade_level, 0.0))

        rx = np.zeros(n_nodes, dtype=int)
        tx = np.zeros(n_nodes, dtype=int)
        fwd = np.zeros(n_nodes, dtype=int)
        drop = np.zeros(n_nodes, dtype=int)
        delivered = np.zeros(n_nodes, dtype=int)
        queue = np.zeros(n_nodes, dtype=int)
        pdr = np.full(n_nodes, np.nan)

        # Connected sensors, deepest first so children are processed before parents.
        order = [i for i in np.argsort(-hop, kind="stable") if i != SINK_ID and connected[i]]
        for i in order:
            rx_i = int(rx[i])
            p_drop = float(np.clip(0.02 + 0.5 * s_eff[i], 0.0, 0.9))
            drop[i] = rng.binomial(rx_i, p_drop)
            fwd[i] = rx_i - drop[i]
            tx[i] = n_own + fwd[i]
            link_s = max(s_eff[i], s_eff[parent[i]])
            q = float(np.clip(0.98 - 0.8 * link_s + rng.normal(0.0, 0.03), 0.02, 1.0))
            delivered[i] = rng.binomial(tx[i], q)
            pdr[i] = delivered[i] / tx[i]
            rx[parent[i]] += delivered[i]
            queue[i] = rng.poisson(1.0 + 12.0 * s_eff[i] + 0.05 * rx_i)
        rx_final = rx.copy()

        # Alive sensors with no route: they keep sending their own packets, which
        # queue up and are never delivered.
        for i in sensors:
            if alive[i] and not connected[i]:
                tx[i] = n_own
                drop[i] = rng.poisson(1.0 + 6.0 * s_eff[i])
                pdr[i] = 0.0
                queue[i] = rng.poisson(6.0 + 12.0 * s_eff[i])

        tx_energy = np.where(alive, E_TX_PER_PKT_J * tx, 0.0)
        battery = np.where(alive, np.maximum(battery - tx_energy - E_IDLE_PER_WINDOW_J, 0.0), battery)

        for i in sensors:
            if alive[i]:
                heard_pool = sum(1 for j in adj[i] if alive[j])
                p_hear = float(np.clip(0.98 - 0.5 * s_eff[i], 0.2, 1.0))
                n_heard = int(rng.binomial(heard_pool, p_hear))
                rssi = (-60.0 - 40.0 * s_eff[i] + rng.normal(0.0, 2.0)) if n_heard > 0 else np.nan
                snr = (25.0 - 30.0 * s_eff[i] + rng.normal(0.0, 1.5)) if n_heard > 0 else np.nan
                if connected[i] and delivered[i] > 0:
                    latency = 0.04 * hop[i] + 0.01 * queue[i] + abs(rng.normal(0.0, 0.01))
                else:
                    latency = np.nan
                row_pdr = pdr[i] if tx[i] > 0 else np.nan
                row_vals = dict(
                    parent_id=int(parent[i]) if connected[i] else None,
                    hop_to_sink=int(hop[i]) if connected[i] else None,
                    n_neighbors=n_heard,
                    rssi_mean_dbm=rssi,
                    snr_mean_db=snr,
                    pdr_window=row_pdr,
                    pkts_tx=int(tx[i]),
                    pkts_rx=int(rx_final[i]),
                    pkts_fwd=int(fwd[i]),
                    pkts_drop=int(drop[i]),
                    queue_len=int(queue[i]),
                    latency_mean_s=latency,
                )
            else:
                row_vals = dict(
                    parent_id=None, hop_to_sink=None, n_neighbors=0,
                    rssi_mean_dbm=np.nan, snr_mean_db=np.nan, pdr_window=np.nan,
                    pkts_tx=0, pkts_rx=0, pkts_fwd=0, pkts_drop=0, queue_len=0,
                    latency_mean_s=np.nan,
                )
            cols["schema_version"].append(SCHEMA_VERSION)
            cols["scenario_id"].append(scenario_id)
            cols["seed"].append(net_seed)
            cols["t"].append(float(t))
            cols["node_id"].append(int(i))
            cols["window_s"].append(dt)
            cols["is_alive"].append(bool(alive[i]))
            cols["battery_j"].append(float(battery[i]))
            cols["tx_energy_j"].append(float(tx_energy[i]))
            for name, value in row_vals.items():
                cols[name].append(value)

    telemetry = pd.DataFrame(cols)
    telemetry = _cast_telemetry(telemetry)

    # Internal consistency: the routing trees sampled at each t must agree with
    # the exact disconnect schedule used for labels.
    expected = t_grid[:, None] < t_disc[None, :]
    if not np.array_equal(reach_grid[:, sensors], expected[:, sensors]):
        raise RuntimeError(f"{scenario_id}: sampled connectivity disagrees with disconnect schedule.")

    labels = _build_labels(scenario_id, sensors, t_grid, t_disc, cause_node, horizons_s, t_sim)
    fire_trace = _build_fire_trace(fire, deployment_id, arrival, ros_local, t_fail, t_sim)
    nodes = _build_nodes(deployment_id, coords)

    graph = nx.Graph()
    for i in range(n_nodes):
        graph.add_node(i, pos=coords[i])
    for i in range(n_nodes):
        for j in adj[i]:
            if i < j:
                graph.add_edge(i, j, dist=float(np.linalg.norm(coords[i] - coords[j])))

    return ScenarioData(
        scenario_id=scenario_id,
        fire_id=fire.fire_id,
        deployment_id=deployment_id,
        seed=int(net_seed),
        telemetry=telemetry,
        labels=labels,
        fire_trace=fire_trace,
        nodes=nodes,
        graph=graph,
    )


def _cast_telemetry(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["seed"] = df["seed"].astype("int32")
    df["t"] = df["t"].astype("float64")
    df["node_id"] = df["node_id"].astype("int32")
    df["window_s"] = df["window_s"].astype("float32")
    df["is_alive"] = df["is_alive"].astype(bool)
    for c in ["battery_j", "tx_energy_j", "rssi_mean_dbm", "snr_mean_db", "pdr_window", "latency_mean_s"]:
        df[c] = df[c].astype("float32")
    df["parent_id"] = pd.array(df["parent_id"].tolist(), dtype="Int32")
    df["hop_to_sink"] = pd.array(df["hop_to_sink"].tolist(), dtype="Int16")
    df["n_neighbors"] = df["n_neighbors"].astype("int16")
    for c in ["pkts_tx", "pkts_rx", "pkts_fwd", "pkts_drop"]:
        df[c] = df[c].astype("int32")
    df["queue_len"] = df["queue_len"].astype("int16")
    return df[TELEMETRY_COLUMNS]


def _build_labels(
    scenario_id: str,
    sensors: np.ndarray,
    t_grid: np.ndarray,
    t_disc: np.ndarray,
    cause_node: np.ndarray,
    horizons_s: tuple[float, ...],
    t_sim: float,
) -> pd.DataFrame:
    frames = []
    for horizon in horizons_s:
        for t in t_grid:
            if t + horizon > t_sim + 1e-9:
                continue  # horizon would run past the end of the simulation
            connected = t < t_disc[sensors]
            idx = sensors[connected]
            if idx.size == 0:
                continue
            y = t_disc[idx] <= t + horizon
            td = np.where(np.isfinite(t_disc[idx]), t_disc[idx], np.nan)
            cause = np.where(y, cause_node[idx], "none")
            frames.append(pd.DataFrame({
                "scenario_id": scenario_id,
                "node_id": idx.astype("int32"),
                "t": np.float64(t),
                "horizon_s": np.float32(horizon),
                "y_disconnect": y.astype(bool),
                "t_disconnect_s": td.astype("float64"),
                "cause": cause.astype(object),
            }))
    if not frames:
        return pd.DataFrame({c: [] for c in LABEL_COLUMNS})
    return pd.concat(frames, ignore_index=True)[LABEL_COLUMNS]


def _build_fire_trace(
    fire: FireParams,
    deployment_id: str,
    arrival: np.ndarray,
    ros_local: np.ndarray,
    t_fail: np.ndarray,
    t_sim: float,
) -> pd.DataFrame:
    n = len(arrival)
    reached = arrival <= t_sim
    failed = np.isfinite(t_fail)
    return pd.DataFrame({
        "fire_id": fire.fire_id,
        "deployment_id": deployment_id,
        "failure_model": FAILURE_MODEL,
        "node_id": np.arange(n, dtype="int32"),
        "t_arrival_s": np.where(reached, arrival, np.nan).astype("float64"),
        # Placeholder: toy flame length from the local rate of spread.
        "flame_length_m": np.where(reached, 0.9 * np.sqrt(ros_local), np.nan).astype("float32"),
        "t_fail_s": np.where(failed, t_fail, np.nan).astype("float64"),
        "fail_mode": np.where(failed, "fire", "none").astype(object),
    })[FIRE_TRACE_COLUMNS]


def _build_nodes(deployment_id: str, coords: np.ndarray) -> pd.DataFrame:
    n = len(coords)
    role = np.where(np.arange(n) == SINK_ID, "sink", "sensor").astype(object)
    return pd.DataFrame({
        "deployment_id": deployment_id,
        "node_id": np.arange(n, dtype="int32"),
        "x": coords[:, 0].astype("float64"),   # toy local metres, not UTM
        "y": coords[:, 1].astype("float64"),
        "elevation_m": np.zeros(n, dtype="float32"),  # toy has no DEM
        "role": role,
        "fuel_model": "TOY",
        "tx_power_dbm": np.float32(TX_POWER_DBM),
        "battery_init_j": np.float32(BATTERY_INIT_J),
        "sf_init": pd.array([None] * n, dtype="Int8"),
    })[NODES_COLUMNS]


# --------------------------------------------------------------------------
# Schema validation
# --------------------------------------------------------------------------
def validate_tables(
    manifest: pd.DataFrame,
    telemetry: pd.DataFrame,
    labels: pd.DataFrame,
    fire_trace: pd.DataFrame,
    nodes: pd.DataFrame,
) -> None:
    """Check the generated tables against the parts of schemas.yaml the toy covers."""
    def need_cols(df, expected, name):
        if list(df.columns) != list(expected):
            raise ValueError(f"{name}: columns {list(df.columns)} != schema {list(expected)}")

    def pk_unique(df, key, name):
        if df.duplicated(key).any():
            raise ValueError(f"{name}: duplicate primary key {key}")

    def no_nulls(df, nullable, name):
        for c in df.columns:
            if c not in nullable and df[c].isna().any():
                raise ValueError(f"{name}.{c}: non-nullable column contains nulls")

    def enum(df, col, values, name):
        bad = set(df[col].dropna().unique()) - set(values)
        if bad:
            raise ValueError(f"{name}.{col}: values outside schema enum: {sorted(bad)}")

    need_cols(manifest, MANIFEST_COLUMNS, "scenario_manifest")
    need_cols(telemetry, TELEMETRY_COLUMNS, "network_telemetry")
    need_cols(labels, LABEL_COLUMNS, "link_failure_labels")
    need_cols(fire_trace, FIRE_TRACE_COLUMNS, "fire_trace")
    need_cols(nodes, NODES_COLUMNS, "nodes")

    leaked = FORBIDDEN_TELEMETRY_COLUMNS & set(telemetry.columns)
    if leaked:
        raise ValueError(f"network_telemetry contains forbidden columns: {sorted(leaked)}")

    pk_unique(manifest, ["scenario_id"], "scenario_manifest")
    pk_unique(telemetry, ["scenario_id", "node_id", "t"], "network_telemetry")
    pk_unique(labels, ["scenario_id", "node_id", "t", "horizon_s"], "link_failure_labels")
    pk_unique(fire_trace, ["fire_id", "deployment_id", "failure_model", "node_id"], "fire_trace")
    pk_unique(nodes, ["deployment_id", "node_id"], "nodes")

    no_nulls(manifest, {"fire_seed"}, "scenario_manifest")
    no_nulls(telemetry, TELEMETRY_NULLABLE, "network_telemetry")
    no_nulls(labels, {"t_disconnect_s"}, "link_failure_labels")
    no_nulls(fire_trace, {"t_arrival_s", "flame_length_m", "t_fail_s"}, "fire_trace")
    no_nulls(nodes, {"sf_init"}, "nodes")

    enum(manifest, "protocol", ["flooding", "tree", "heed_like"], "scenario_manifest")
    enum(manifest, "failure_model", ["fire", "random"], "scenario_manifest")
    enum(manifest, "split", ["train", "val", "test"], "scenario_manifest")
    enum(labels, "cause", ["fire", "random", "energy", "topology", "none"], "link_failure_labels")
    enum(fire_trace, "fail_mode", ["fire", "random", "none"], "fire_trace")
    enum(nodes, "role", ["sensor", "sink"], "nodes")

    # Schema rule: split is assigned at fire_id level.
    per_fire = manifest.groupby("fire_id")["split"].nunique()
    if (per_fire > 1).any():
        raise ValueError(f"Split leakage: fire_id in several splits: {per_fire[per_fire > 1].index.tolist()[:5]}")

    # Foreign keys.
    if not set(telemetry["scenario_id"]) <= set(manifest["scenario_id"]):
        raise ValueError("network_telemetry has scenario_id missing from scenario_manifest")
    keys_tel = telemetry[["scenario_id", "node_id", "t"]].drop_duplicates()
    merged = labels[["scenario_id", "node_id", "t"]].drop_duplicates().merge(
        keys_tel, how="left", indicator=True)
    if (merged["_merge"] != "both").any():
        raise ValueError("link_failure_labels has rows without a matching network_telemetry row")


# --------------------------------------------------------------------------
# Multi-scenario dataset
# --------------------------------------------------------------------------
def assign_fire_splits(n_fires: int, master_seed: int) -> list[str]:
    """Assign train/val/test per fire_id (~60/20/20, at least one fire per split)."""
    if n_fires < 5:
        raise ValueError("Need at least 5 fires for a train/val/test split.")
    n_val = max(1, round(0.2 * n_fires))
    n_test = max(1, round(0.2 * n_fires))
    n_train = n_fires - n_val - n_test
    labels = ["train"] * n_train + ["val"] * n_val + ["test"] * n_test
    order = np.random.default_rng(master_seed).permutation(n_fires)
    return [labels[i] for i in order]


def generate_multi_scenario_dataset(
    output_dir: str | Path = "generated/toy_multiverse",
    n_scenarios: int = 20,
    deployments_per_fire: int = 1,
    master_seed: int = 2026,
    horizons_s: tuple[float, ...] = DEFAULT_HORIZONS_S,
    n_steps: int = 30,
    step_dt_s: float = 10.0,
    n_nodes: int = 25,
    area_size: float = 1000.0,
    comm_radius: float = 320.0,
    sink_can_fail: bool = False,
    fade_prob: float = 0.05,
) -> pd.DataFrame:
    """
    Generate n_scenarios scenarios (n_scenarios / deployments_per_fire distinct
    fires), each with its own wind direction and seeds, split at fire_id level,
    and write the schema tables. Returns the scenario_manifest.
    """
    if n_scenarios % deployments_per_fire:
        raise ValueError("n_scenarios must be divisible by deployments_per_fire.")
    n_fires = n_scenarios // deployments_per_fire

    out = Path(output_dir)
    (out / "telemetry").mkdir(parents=True, exist_ok=True)
    (out / "labels").mkdir(parents=True, exist_ok=True)

    # Wind directions spread evenly around the circle with jitter, then split
    # assignment is shuffled so each split covers a mix of directions.
    rng = np.random.default_rng(master_seed)
    step = 360.0 / n_fires
    wind_dirs = (np.arange(n_fires) * step + rng.uniform(0.0, step)
                 + rng.uniform(-0.25 * step, 0.25 * step, n_fires)) % 360.0
    fire_splits = assign_fire_splits(n_fires, master_seed)

    manifest_rows, summary_rows = [], []
    telem_frames, label_frames, trace_frames, node_frames = [], [], [], []
    dep_counter = 0

    for f in range(n_fires):
        fire_id = f"F{f + 1:02d}"
        fire = make_fire_params(fire_id, master_seed + 2000 + f, float(wind_dirs[f]), area_size)
        for _ in range(deployments_per_fire):
            dep_counter += 1
            deployment_id = f"D{dep_counter:02d}"
            net_seed = master_seed + 1000 + dep_counter
            dep_seed = master_seed + 3000 + dep_counter
            scenario_id = f"{fire_id}_{deployment_id}_S{net_seed}_{PROTOCOL}"

            sc = generate_single_scenario(
                scenario_id=scenario_id, fire=fire, deployment_id=deployment_id,
                deployment_seed=dep_seed, net_seed=net_seed, n_nodes=n_nodes,
                area_size=area_size, comm_radius=comm_radius, n_steps=n_steps,
                step_dt_s=step_dt_s, horizons_s=horizons_s,
                sink_can_fail=sink_can_fail, fade_prob=fade_prob,
            )
            split = fire_splits[f]
            manifest_rows.append({
                "scenario_id": scenario_id,
                "fire_id": fire_id,
                "deployment_id": deployment_id,
                "protocol": PROTOCOL,
                "failure_model": FAILURE_MODEL,
                "seed": net_seed,
                "fire_seed": fire.fire_seed,
                "split": split,
                "code_commit_fire_model": CODE_COMMIT_FIRE_MODEL,
                "code_commit_network_model": CODE_COMMIT_NETWORK_MODEL,
                "schema_version": SCHEMA_VERSION,
            })
            row = {
                "scenario_id": scenario_id, "fire_id": fire_id, "split": split,
                "wind_dir_deg": round(fire.wind_dir_deg, 1),
                "wind_speed_mps": round(fire.wind_speed_mps, 2),
                "ros_head_mps": round(fire.ros_head_mps, 2),
                "ignition_x": round(fire.ignition_xy[0], 1),
                "ignition_y": round(fire.ignition_xy[1], 1),
                "n_sensors_failed": int(np.isfinite(sc.fire_trace["t_fail_s"]).sum()),
                "seed": net_seed, "fire_seed": fire.fire_seed,
            }
            for h in horizons_s:
                lab = sc.labels[sc.labels["horizon_s"] == np.float32(h)]
                n_pos = int(lab["y_disconnect"].sum())
                row[f"rows_h{int(h)}"] = int(len(lab))
                row[f"positives_h{int(h)}"] = n_pos
                row[f"positive_ratio_h{int(h)}"] = round(n_pos / len(lab), 4) if len(lab) else float("nan")
            summary_rows.append(row)

            telem_frames.append(sc.telemetry)
            label_frames.append(sc.labels)
            trace_frames.append(sc.fire_trace)
            node_frames.append(sc.nodes)

    manifest = pd.DataFrame(manifest_rows)
    manifest["seed"] = manifest["seed"].astype("int32")
    manifest["fire_seed"] = pd.array(manifest["fire_seed"].tolist(), dtype="Int32")
    telemetry = pd.concat(telem_frames, ignore_index=True)
    labels = pd.concat(label_frames, ignore_index=True)
    fire_trace = pd.concat(trace_frames, ignore_index=True)
    nodes_all = pd.concat(node_frames, ignore_index=True)

    validate_tables(manifest, telemetry, labels, fire_trace, nodes_all)

    manifest.to_parquet(out / "scenario_manifest.parquet", index=False)
    telemetry.to_parquet(out / "telemetry" / "network_telemetry.parquet", index=False)
    labels.to_parquet(out / "labels" / "link_failure_labels.parquet", index=False)
    fire_trace.to_parquet(out / "fire_trace.parquet", index=False)
    for dep_id, df_nodes in nodes_all.groupby("deployment_id", sort=False):
        dep_dir = out / "deployments" / str(dep_id)
        dep_dir.mkdir(parents=True, exist_ok=True)
        df_nodes.to_csv(dep_dir / "nodes.csv", index=False)

    summary = pd.DataFrame(summary_rows)
    summary.to_csv(out / "toy_scenario_summary.csv", index=False)

    _print_report(out, manifest, summary, labels, horizons_s)
    return manifest


def _print_report(out, manifest, summary, labels, horizons_s) -> None:
    print("=== TOY MULTIVERSE GENERATED ===")
    print(f"Output dir: {out}")
    print(f"Scenarios: {len(manifest)}  Fires: {manifest['fire_id'].nunique()}")
    print(manifest["split"].value_counts().rename_axis("split").to_string())
    print("\n--- Positive ratio per split and horizon (label rows) ---")
    lab = labels.merge(manifest[["scenario_id", "split"]], on="scenario_id")
    for h in horizons_s:
        sub = lab[lab["horizon_s"] == np.float32(h)]
        for split in ["train", "val", "test"]:
            s = sub[sub["split"] == split]
            n_pos = int(s["y_disconnect"].sum())
            ratio = n_pos / len(s) if len(s) else float("nan")
            print(f"H={h:g}s {split:5s}: rows={len(s):6,d} positives={n_pos:5,d} ratio={ratio:.4f}")
            if len(s) and (n_pos == 0 or n_pos == len(s)):
                warnings.warn(f"H={h:g}s split '{split}' has a single class.", RuntimeWarning)
    print("\n--- Per-scenario summary (wind / seeds / positives) ---")
    print(summary.to_string(index=False))


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Generate the schema-v0.1 toy multiverse.")
    p.add_argument("--output-dir", default="generated/toy_multiverse")
    p.add_argument("--n-scenarios", type=int, default=20)
    p.add_argument("--deployments-per-fire", type=int, default=1)
    p.add_argument("--master-seed", type=int, default=2026)
    p.add_argument("--horizons-s", type=float, nargs="+", default=list(DEFAULT_HORIZONS_S))
    p.add_argument("--n-steps", type=int, default=30)
    p.add_argument("--step-dt-s", type=float, default=10.0)
    p.add_argument("--sink-can-fail", action="store_true")
    p.add_argument("--fade-prob", type=float, default=0.05)
    return p.parse_args()


if __name__ == "__main__":
    a = parse_args()
    generate_multi_scenario_dataset(
        output_dir=a.output_dir,
        n_scenarios=a.n_scenarios,
        deployments_per_fire=a.deployments_per_fire,
        master_seed=a.master_seed,
        horizons_s=tuple(a.horizons_s),
        n_steps=a.n_steps,
        step_dt_s=a.step_dt_s,
        sink_can_fail=a.sink_can_fail,
        fade_prob=a.fade_prob,
    )
