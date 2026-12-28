# Phase 5 — Telemetry Collection & Schema-Validated Parquet Pipeline

Phase 5 connects the OMNeT++ mesh simulator directly to the downstream GNN/analytics dataset contract defined in `schemas/schemas.yaml` (`v0.1`). It adds a singleton `TelemetryCollector` module inside `WildfireMeshNetwork.ned`, refines per-window MAC/routing accounting, and exports schema-validated Parquet files via `simulation/tools/export_parquet.py`.

---

## 1. `TelemetryCollector` (`src/telemetry/`)

`TelemetryCollector` is a **singleton** network-level module added to `WildfireMeshNetwork.ned` (inert when `outputFile == ""` or `enabled == false`).

- **Zero fire-information leakage (`no_fire_info_in_telemetry`):** `TelemetryCollector` **never** includes or queries `FireController` or `WildfirePathLoss`. It reads only internal network state from `MeshLoRaMac` and `BaseMeshRoutingApp`.
- **Configurable window (`windowS`):** Defaults to `300s` for full Marmaris runs and can be switched to `60s` (or any positive duration) in `marmaris.ini`.
- **Same-timestamp ordering:** Its `sampleTimer` runs with `setSchedulingPriority(10)` so that if `FireController` shuts a node down at an exact multiple of `windowS` (priority `0`), the shutdown completes *before* the sample is taken—preventing `alive-after-failure` inconsistencies.
- **Safe coexistence with `SmokeTestApp`:** Looks up node apps via `dynamic_cast<BaseMeshRoutingApp *>`, keeping Phase 1–3 smoke-test configs working unchanged.

### Staging CSV Columns
```text
t,node_id,window_s,is_alive,battery_j,tx_energy_j,parent_id,hop_to_sink,
n_neighbors,rssi_mean_dbm,snr_mean_db,pdr_window,pkts_tx,pkts_rx,pkts_fwd,
pkts_drop,queue_len,latency_mean_s
```
Empty cells encode `null` for nullable columns (`parent_id`, `hop_to_sink`, `rssi_mean_dbm`, `snr_mean_db`, `pdr_window`, `latency_mean_s`).

---

## 2. Per-Window Accounting Refinements

- **`MeshLoRaMac` TX-completion `pkts_fwd` tracking:** Tracks `currentTxIsFwd = (msgType == MESH_DATA && originNodeId != nodeId)` and increments `windowPktsFwd` / `totalPktsFwd` at actual PHY TX completion (`TRANSMITTING → IDLE`). This guarantees `0 ≤ pkts_fwd ≤ pkts_tx` on every row, even when Flooding saturates the EU868 1% duty-cycle queue.
- **`BaseMeshRoutingApp` causal window metrics:**
  - `windowNeighborsHeard`: unique peers decoded during the current window.
  - `recordOriginDelivered(latencyS)`: called by the sink when a packet arrives so the originating sensor reports its own `pdr_window` (`min(1.0, deliv / sent)`) and `latency_mean_s`.
  - `windowOriginNoRouteDrop` / `windowFwdNoRouteDrop`: explicit drops for missing routes (`TreeRoutingApp`, `HeedRoutingApp`) and TTL expiry (`FloodingRoutingApp`, `TreeRoutingApp`, `HeedRoutingApp`).
- **`FloodingRoutingApp::updateHopGradient()`:** Prunes stale neighbors on beacon/TX ticks so isolated flooding nodes report `hop_to_sink = null` promptly.
- **`pkts_drop` note:** Aggregates local MAC drops (queue overflow, backoff exhaustion, PHY collisions, FLoRa `droppedPacket`) plus app no-route/TTL drops.

---

## 3. Parquet Export (`simulation/tools/export_parquet.py`)

Converts one staging CSV into the official directory layout expected by `scripts/validate_dataset.py`:

```text
<out_dir>/
├── scenario_manifest.parquet                    # Upserted per run
├── fire_trace.parquet                           # Filtered to manifest groups
├── nodes/<deployment_id>.csv                    # Copied from data/nodes/
├── network_telemetry/<scenario_id>.parquet      # Strictly internal features (snappy)
└── link_failure_labels/<scenario_id>.parquet    # Derived offline (zero leakage)
```

### Offline Label Derivation (`link_failure_labels`)
For each sensor (`role == "sensor"`), the exporter computes the earliest disconnection time `t_disconnect_s` across:
1. External failure from `fire_trace.parquet` (`fire` or `random`, if `t_fail_s ≤ t_max`),
2. Energy depletion (`!is_alive && battery_j ≤ 1e-6`),
3. Trailing permanent topology disconnection (no sink route through `t_max`, cause `"topology"`).

On ties, priority is `external > energy > topology`. Rows are emitted only for timestamps strictly before `t_disconnect_s` with `y_disconnect = (t < t_disconnect_s <= t + horizon_s)` (default horizons: `300s`, `900s`).

### Usage Example
```bash
simulation/.venv/bin/python3 simulation/tools/export_parquet.py \
  --telemetry-csv simulation/FinalProjectFlora/simulations/results/p5_tree_fire_s0_telemetry.csv \
  --out-dir simulation/data_out/phase5_dataset \
  --scenario-id MAR2021_D1_S0_tree_fire_s0 \
  --protocol tree \
  --failure-model fire \
  --seed 0
```

---

## 4. Verified Results (`validate_dataset.py --strict`)

All 6 Phase 5 Marmaris runs (3 hours = `10,800 s`, `**.vector-recording = false`) ran cleanly in `4m 18s` total (`145–179 MiB` RSS) and passed the official strict validator:

```text
INFO  6 scenario(s), 1 fire(s), 1 deployment(s), 86040 telemetry row(s)
INFO  scenarios per split: train=6
INFO  labels split=train horizon=300s: 152/82976 positive (0.2%)
INFO  labels split=train horizon=900s: 452/82976 positive (0.5%)

0 error occurrence(s) in 0 check(s), 0 warning occurrence(s) in 0 check(s)
```

| Scenario ID | Window | Rows | `fwd ≤ tx` | `parent_id` non-null | TX Energy | Battery Range (J) | Mean PDR | Mean Latency | Disconnected Nodes (`t ≤ 10.8 ks`) |
|---|---:|---:|:---:|---:|---:|---:|---:|---:|---:|
| `MAR2021_D1_S0_flooding_fire_s0` | 300 s | 8,604 | ✓ | 0 | 3,534.4 J | 1,871.5–1,999.3 | 0.321 | 2,999.3 s | 15 (`fire`)* |
| `MAR2021_D1_S0_heed_fire_s0` | 300 s | 8,604 | ✓ | 8,293 | 799.6 J | 1,951.4–1,999.7 | 0.404 | 993.5 s | 15 (`fire`)* |
| `MAR2021_D1_S0_tree_fire_s0` | 300 s | 8,604 | ✓ | 8,294 | 564.7 J | 1,956.1–1,999.8 | 0.464 | 927.9 s | 15 (`fire`)* |
| `MAR2021_D1_S1_tree_fire_s1` | 300 s | 8,604 | ✓ | 8,294 | 557.9 J | 1,958.7–1,999.8 | 0.475 | 822.7 s | 15 (`fire`)* |
| `MAR2021_D1_S0_tree_random_s2` | 300 s | 8,604 | ✓ | 8,294 | 563.5 J | 1,957.1–1,999.8 | 0.469 | 987.8 s | 15 (`random`)* |
| `MAR2021_D1_S0_tree_fire_w60_s3` | 60 s | 43,020 | ✓ | 41,506 | 562.6 J | 1,956.3–1,999.9 | 0.441 | 766.8 s | 16 (`fire`) |

\* 16 total failures occur within `10,800 s`; the earliest node fails at `133.974 s`, so it has valid pre-disconnect rows at `60 s` and `120 s` in the `60 s` run but is already offline before the first `300 s` sample.
