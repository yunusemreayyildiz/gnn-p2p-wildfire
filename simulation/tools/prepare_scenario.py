#!/usr/bin/env python3
"""
Prepare OMNeT++ topology and fire-trace inputs from raw scenario data.

Reads a node deployment CSV (UTM 35N), a fire_trace Parquet table, and a
fire_run.json metadata file, then writes OMNeT++-ready local coordinate
inputs into simulation/data_in/ without modifying any upstream files.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import deque
from pathlib import Path
from typing import Any
import pandas as pd


#Adds command line parameters which can be added while running the code. (If not written, default values will be used)
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Convert UTM scenario data into OMNeT++ topology and fire-trace inputs.")
    parser.add_argument(
        "--nodes-csv", type=Path, default=Path("data/nodes/D1.csv"),
        help="Path to deployment nodes CSV (default: data/nodes/D1.csv).",
    )
    parser.add_argument(
        "--fire-trace", type=Path, default=Path("data/fire_trace.parquet"),
        help="Path to fire trace node failure Parquet file (default: data/fire_trace.parquet).",
    )
    parser.add_argument(
        "--fire-run", type=Path, default=Path("data/fire_run.json"),
        help="Path to fire_run.json configuration file (default: data/fire_run.json).",
    )
    parser.add_argument(
        "--output-dir", type=Path, default=Path("simulation/data_in"),
        help="Destination directory for generated OMNeT++ inputs (default: simulation/data_in).",
    )
    #Temporary setting before leader election implementation
    parser.add_argument(
        "--n-sinks", type=int, default=1,
        help="Total number of sink nodes (default: 1, preserving dataset sink(s)).",
    )

    #Path-loss default values (matches with WildfirePathLoss.ned and MeshLoRaRadio.ned)
    parser.add_argument("--tx-power-dbm", type=float, default=14.0)
    parser.add_argument("--d0-m", type=float, default=1000.0)
    parser.add_argument("--pathloss-b", type=float, default=128.95)
    parser.add_argument("--pathloss-n", type=float, default=3.0)
    parser.add_argument("--antenna-gain-db", type=float, default=2.0)
    parser.add_argument("--rx-sensitivity-dbm", type=float, default=-130.0)
    args = parser.parse_args()

    if args.n_sinks < 1:
        parser.error("--n-sinks must be >= 1")
    return args

#Assigns sinks from CSV file and optionally add more sinks by max-min 2D distance if provided.
def assign_sinks(nodes: pd.DataFrame, n_sinks: int) -> pd.DataFrame:

    df = nodes.copy()
    existing_sinks = df.loc[df["role"] == "sink", "node_id"].astype(int).tolist() #Get node ids of sink nodes from CSV
    if not existing_sinks:
        raise ValueError("Input nodes CSV contains no sink node (role == 'sink').")
    if n_sinks < len(existing_sinks):
        raise ValueError("Requested --n-sinks={} is smaller than existing sink count ({}).".format(n_sinks, len(existing_sinks)))
    if n_sinks > len(df):
        raise ValueError("Requested --n-sinks={} exceeds total node count ({}).".format(n_sinks, len(df)))

    selected = list(existing_sinks)

    #Make a lookup table where node ID key corresponds to XY coordinate of that node.
    xy = {
        int(row.node_id): (float(row.x_omnet_m), float(row.y_omnet_m))
        for row in df.itertuples(index=False)
    }

    #If optionally more sinks are wanted, assign more nodes as sink by using max-min algorithm.
    while len(selected) < n_sinks:
        best_id = None
        best_dist = -1.0
        for nid in sorted(xy):
            if nid in selected:
                continue
            nx, ny = xy[nid]
            min_d = min(math.hypot(nx - xy[sid][0], ny - xy[sid][1]) for sid in selected)
            if min_d > best_dist:
                best_dist = min_d
                best_id = nid
        assert best_id is not None
        selected.append(best_id)

    selected_set = set(selected)
    df["role"] = df["node_id"].apply(lambda nid: "sink" if int(nid) in selected_set else "sensor")
    return df

#Builds 3D neighbor graph, runs BFS from all sinks and returns connection statistics.
def compute_connectivity(nodes: pd.DataFrame, sink_ids: list[int], d_max_m: float) -> dict[str, Any]:
    n = len(nodes)
    coords = list( zip( nodes["x_omnet_m"].astype(float).tolist(), nodes["y_omnet_m"].astype(float).tolist(), nodes["z_omnet_m"].astype(float).tolist() ) )
    adj: list[list[int]] = [[] for _ in range(n)] #Creates adjacency list where neighbors of each node is stored in a lists.
    for i in range(n):
        x1, y1, z1 = coords[i]
        for j in range(i + 1, n):
            x2, y2, z2 = coords[j]
            d3 = math.sqrt((x1 - x2) ** 2 + (y1 - y2) ** 2 + (z1 - z2) ** 2)
            if d3 <= d_max_m: #If enumerated node is within calculated radio range, add it as neighbor.
                adj[i].append(j)
                adj[j].append(i)

    degrees = [len(neighbors) for neighbors in adj]
    dist_hops: dict[int, int] = {}
    queue: deque[int] = deque()
    for sid in sink_ids:
        dist_hops[sid] = 0
        queue.append(sid)

    #Run BFS search starting from sinks and find isolated nodes
    while queue:
        u = queue.popleft()
        for v in adj[u]:
            if v not in dist_hops:
                dist_hops[v] = dist_hops[u] + 1
                queue.append(v)

    #Farthest node by 3D distance from the primary sink (first sink ID)
    primary_sink = sink_ids[0]
    px, py, pz = coords[primary_sink]
    farthest_id = -1
    farthest_dist_m = -1.0
    for i, (x, y, z) in enumerate(coords):
        d3 = math.sqrt((x - px) ** 2 + (y - py) ** 2 + (z - pz) ** 2)
        if d3 > farthest_dist_m:
            farthest_dist_m = d3
            farthest_id = i

    #Return network connection statistics
    hop_values = list(dist_hops.values())
    return {
        "reachable_count": len(dist_hops),
        "all_connected": len(dist_hops) == n,
        "min_degree": min(degrees),
        "avg_degree": round(sum(degrees) / n, 3),
        "max_degree": max(degrees),
        "max_hops_to_sink": max(hop_values) if hop_values else None,
        "mean_hops_to_sink": round(sum(hop_values) / len(hop_values), 3) if hop_values else None,
        "primary_sink_id": primary_sink,
        "farthest_node_from_sink0_id": farthest_id,
        "farthest_node_from_sink0_dist_m": round(farthest_dist_m, 2),
    }

#Writes OmNet++ INI file assigning positions, roles and radio/battery parameters.
def write_topology_ini(path: Path, config_name: str, nodes: pd.DataFrame, area_width_m: float, area_height_m: float, deployment_id: str) -> None:
    lines: list[str] = [
        "# --- Generated Topology Config for Deployment {} ---".format(deployment_id),
        "# * Generated automatically by simulation/tools/prepare_scenario.py",
        "# * Coordinates are local OMNeT++ meters (origin at NW corner, +Y south, +Z elevation).",
        "",
        "[Config {}]".format(config_name),
        "*.numNodes = {}".format(len(nodes)),
        "*.areaWidth = {:.1f}m".format(area_width_m),
        "*.areaHeight = {:.1f}m".format(area_height_m),
        "",
    ]

    for row in nodes.itertuples(index=False):
        nid = int(row.node_id)
        lines.extend(
            [
                "*.node[{}].role = \"{}\"".format(nid, row.role),
                "*.node[{}].mobility.initialX = {:.2f}m".format(nid, float(row.x_omnet_m)),
                "*.node[{}].mobility.initialY = {:.2f}m".format(nid, float(row.y_omnet_m)),
                "*.node[{}].mobility.initialZ = {:.2f}m".format(nid, float(row.z_omnet_m)),
                "*.node[{}].LoRaNic.radio.initialLoRaTP = {:.1f}dBm".format(nid, float(row.tx_power_dbm)),
                "*.node[{}].LoRaNic.radio.initialLoRaSF = {}".format(nid, int(row.sf_init)),
                "*.node[{}].LoRaNic.mac.batteryInitJ = {:.1f}J".format(nid, float(row.battery_init_j)),
                "",
            ]
        )

    path.write_text("\n".join(lines), encoding="utf-8")

#Exports CSV file per failure model with -1.0/0.0 sentinel encoding for nulls.
def write_fire_traces(fire_trace: pd.DataFrame, deployment_id: str, sink_ids: list[int], output_dir: Path) -> dict[str, Any]:
    sub_dep = fire_trace[fire_trace["deployment_id"] == deployment_id].copy()
    if sub_dep.empty:
        raise ValueError("No rows in fire_trace for deployment_id='{}'.".format(deployment_id))

    sink_set = set(sink_ids)
    summaries: dict[str, Any] = {}
    for model in sorted(sub_dep["failure_model"].unique().tolist()):
        fm = sub_dep[sub_dep["failure_model"] == model].sort_values("node_id").copy()
        node_ids = fm["node_id"].astype(int).tolist()
        if node_ids != list(range(len(fm))):
            raise ValueError("fire_trace failure_model='{}' node_ids are not contiguous 0..N-1.".format(model))

        failed_mask = fm["t_fail_s"].notna()
        failed_times = fm.loc[failed_mask, "t_fail_s"].astype(float)
        sink_failures = [
            {
                "node_id": int(r.node_id),
                "t_fail_s": round(float(r.t_fail_s), 3),
            }
            for r in fm.loc[failed_mask & fm["node_id"].isin(sink_set)].itertuples(index=False)
        ]

        out_df = pd.DataFrame(
            {
                "node_id": fm["node_id"].astype(int),
                "t_fail_s": fm["t_fail_s"].fillna(-1.0).astype(float).round(3),
                "t_arrival_s": fm["t_arrival_s"].fillna(-1.0).astype(float).round(3),
                "flame_length_m": fm["flame_length_m"].fillna(0.0).astype(float).round(3),
                "fail_mode": fm["fail_mode"].astype(str),
            }
        )
        out_path = output_dir / f"{deployment_id}_fire_trace_{model}.csv"
        out_df.to_csv(out_path, index=False)

        summaries[model] = {
            "csv_file": out_path.name,
            "total_rows": len(out_df),
            "failed_nodes": int(failed_mask.sum()),
            "surviving_nodes": int((~failed_mask).sum()),
            "t_fail_min_s": round(float(failed_times.min()), 3) if not failed_times.empty else None,
            "t_fail_max_s": round(float(failed_times.max()), 3) if not failed_times.empty else None,
            "any_sink_fails": len(sink_failures) > 0,
            "sink_failures": sink_failures,
        }

    return summaries


def main() -> None:
    args = parse_args()

    # --- Load upstream metadata, nodes, and fire trace data ---
    with args.fire_run.open("r", encoding="utf-8") as f:
        fire_run = json.load(f)             #default: data/fire_run.json
    nodes_raw = pd.read_csv(args.nodes_csv) #default: data/nodes/D1.csv
    fire_trace = pd.read_parquet(args.fire_trace) #default: data/fire_trace.parquet

    #For now only 1 deployment id is expected; in case of more scenarios in future, the handle will be improved.
    deployment_ids = nodes_raw["deployment_id"].unique().tolist()
    if len(deployment_ids) != 1:
        raise ValueError(f"Expected exactly 1 deployment_id in nodes CSV, found: {deployment_ids}")
    deployment_id = str(deployment_ids[0])

    #Sort and verify contiguous node_id 0..N-1
    nodes = nodes_raw.sort_values("node_id").reset_index(drop=True)
    expected_ids = list(range(len(nodes)))
    actual_ids = nodes["node_id"].astype(int).tolist()
    if actual_ids != expected_ids:
        raise ValueError("node_id values must be strictly contiguous 0..{}.".format(len(nodes) - 1))

    #Extract bounding box and transform UTM 35N (a meter-based map coordinate grid) to local OMNeT++ meters
    x_min, y_min, x_max, y_max = [float(v) for v in fire_run["deployment"]["box"]]
    width_m = x_max - x_min
    height_m = y_max - y_min

    nodes["utm_x"] = nodes["x"].astype(float)
    nodes["utm_y"] = nodes["y"].astype(float)
    nodes["x_omnet_m"] = nodes["utm_x"] - x_min
    nodes["y_omnet_m"] = y_max - nodes["utm_y"]
    nodes["z_omnet_m"] = nodes["elevation_m"].astype(float)

    #Boundary check (because OmNet++ canvas starts from (0,0) and goes to positive coords
    if not ((nodes["x_omnet_m"] >= 0.0) & (nodes["x_omnet_m"] <= width_m)).all():
        raise ValueError("One or more nodes have x_omnet_m outside [0, area_width_m].")
    if not ((nodes["y_omnet_m"] >= 0.0) & (nodes["y_omnet_m"] <= height_m)).all():
        raise ValueError("One or more nodes have y_omnet_m outside [0, area_height_m].")

    #Preserve original sinks or expand deterministically for multi-sink runs
    nodes = assign_sinks(nodes, args.n_sinks)
    sink_ids = sorted(nodes.loc[nodes["role"] == "sink", "node_id"].astype(int).tolist())

    #Compute deterministic 3D SF9 radio range and static reachability (calculates the max distance which packet can be decoded)
    d_max_m = args.d0_m * ( 10.0 ** ( (args.tx_power_dbm - args.pathloss_b + args.antenna_gain_db - args.rx_sensitivity_dbm) / (10.0 * args.pathloss_n) ) )
    connectivity = compute_connectivity(nodes, sink_ids, d_max_m)

    #Prepare output paths
    args.output_dir.mkdir(parents=True, exist_ok=True)
    if args.n_sinks == 1:
        topo_filename = "{}_topology.ini".format(deployment_id)
        config_name = "Topology_{}".format(deployment_id)
        nodes_out_name = "{}_nodes_omnet.csv".format(deployment_id)
        meta_out_name = "{}_metadata.json".format(deployment_id)
    else:
        topo_filename = "{}_s{}_topology.ini".format(deployment_id, args.n_sinks)
        config_name = "Topology_{}_S{}".format(deployment_id, args.n_sinks)
        nodes_out_name = "{}_s{}_nodes_omnet.csv".format(deployment_id, args.n_sinks)
        meta_out_name = "{}_s{}_metadata.json".format(deployment_id, args.n_sinks)

    #Write topology INI
    topo_path = args.output_dir / topo_filename
    write_topology_ini(topo_path, config_name, nodes, width_m, height_m, deployment_id)

    #Write transformed nodes to CSV
    nodes_out_cols = [
        "node_id",
        "role",
        "x_omnet_m",
        "y_omnet_m",
        "z_omnet_m",
        "utm_x",
        "utm_y",
        "fuel_model",
        "tx_power_dbm",
        "battery_init_j",
        "sf_init",
    ]
    nodes_out_path = args.output_dir / nodes_out_name
    nodes_out = nodes[nodes_out_cols].copy()
    for col in ("x_omnet_m", "y_omnet_m", "z_omnet_m", "utm_x", "utm_y"):
        nodes_out[col] = nodes_out[col].round(3)
    nodes_out.to_csv(nodes_out_path, index=False)

    #Write fire-trace CSVs per failure model
    failure_summaries = write_fire_traces(fire_trace, deployment_id, sink_ids, args.output_dir)

    #Write metadata JSON
    ign_x_utm, ign_y_utm = [float(v) for v in fire_run["ignition_xy"]]
    fire_ids = fire_run.get("fire_ids", [])
    metadata = {
        "deployment_id": deployment_id,
        "fire_id": fire_ids[0] if fire_ids else None,
        "event_id": fire_run.get("event_id"),
        "crs": fire_run.get("crs"),
        "t0_utc": fire_run.get("t0_utc"),
        "duration_s": fire_run.get("duration_s"),
        "box_utm": [x_min, y_min, x_max, y_max],
        "area_width_m": round(width_m, 2),
        "area_height_m": round(height_m, 2),
        "ignition_omnet_xy": [round(ign_x_utm - x_min, 2), round(y_max - ign_y_utm, 2)],
        "n_nodes": len(nodes),
        "n_sinks": len(sink_ids),
        "sink_node_ids": sink_ids,
        "elevation_min_m": round(float(nodes["z_omnet_m"].min()), 2),
        "elevation_max_m": round(float(nodes["z_omnet_m"].max()), 2),
        "pathloss_assumptions": {
            "tx_power_dbm": args.tx_power_dbm,
            "d0_m": args.d0_m,
            "B": args.pathloss_b,
            "n": args.pathloss_n,
            "antenna_gain_db": args.antenna_gain_db,
            "rx_sensitivity_dbm": args.rx_sensitivity_dbm,
        },
        "deterministic_sf9_range_m": round(d_max_m, 2),
        "connectivity": connectivity,
        "failure_models": failure_summaries,
        "generated_files": {
            "topology_ini": topo_filename,
            "config_name": config_name,
            "nodes_csv": nodes_out_name,
        },
    }
    meta_path = args.output_dir / meta_out_name
    meta_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    #Calculation summary
    print("Prepared deployment '{}' ({} nodes, {} sink(s): {})".format(deployment_id, len(nodes), len(sink_ids), sink_ids))
    print("  Area: {:.1f} m x {:.1f} m | Elev: {:.1f}-{:.1f} m".format(width_m, height_m, metadata['elevation_min_m'], metadata['elevation_max_m']))
    print(
        "  Deterministic SF9 range: {:.1f} m | Reachable: {}/{} (all_connected={})"
        .format(d_max_m, connectivity['reachable_count'], len(nodes), connectivity['all_connected']))
    print(
        "  Degree min/avg/max: {}/{}/{} | Hops mean/max: {}/{}"
        .format(connectivity['min_degree'], connectivity['avg_degree'], connectivity['max_degree'], connectivity['mean_hops_to_sink'], connectivity['max_hops_to_sink'])
    )
    print(
        "  Farthest node from sink {}: node[{}] ({:.1f} m)"
        .format(connectivity['primary_sink_id'], connectivity['farthest_node_from_sink0_id'], connectivity['farthest_node_from_sink0_dist_m'])
    )
    for model, info in failure_summaries.items():
        sink_note = " | SINK FAILS: {}".format(info['sink_failures']) if info["any_sink_fails"] else " | sink survives"
        print(
            "  Fire trace [{}]: {} fail, {} survive ({}-{} s){}"
            .format(model, info['failed_nodes'], info['surviving_nodes'], info['t_fail_min_s'], info['t_fail_max_s'], sink_note)
        )
    print("  Outputs written to: {}".format(args.output_dir))


if __name__ == "__main__":
    main()
