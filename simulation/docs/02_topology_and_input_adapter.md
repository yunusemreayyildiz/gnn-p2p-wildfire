# Phase 2: Marmaris 239-Node Topology & Input Adapter

In Phase 1 we verified our custom LoRa P2P mesh stack (`MeshLoRaNode`, `MeshLoRaMac`, `MeshLoRaRadio`, `MeshLoRaReceiver`, and `WildfirePathLoss`) on a 4-node straight line (`SmokeTest4Node`). In **Phase 2**, we scale that exact same stack up to the real **239-node Marmaris 2021 (`D1`)** forest deployment using a reusable Python input adapter.

> For a full visual walkthrough with diagrams of the coordinate conversion, Marmaris map, and OMNeT++ INI loading flow, see **[Phase 2 Topology & Input Pipeline Report (PDF)](Phase2_Topology_and_Input_Pipeline_Report.pdf)**.

---

## 1. The Marmaris 2021 `D1` Deployment

The upstream fire model (`data/nodes/D1.csv` and `data/fire_run.json`) places sensor nodes across the Marmaris pilot region (Muğla, Türkiye):

| Property | Value |
| :--- | :--- |
| **Deployment ID / Fire ID** | `D1` / `MAR2021_v0_hourly_refmask_warp` |
| **Total Nodes** | `239` (`node_id` `0..238`: `1` sink, `238` sensors) |
| **Primary Sink** | `node[0]` — SW corner (`470.0 m, 18400.0 m, 164.7 m` local), farthest from ignition |
| **Farthest Sensor from Sink** | `node[13]` — NE corner (`17470.0 m, 400.0 m, 240.0 m` local), `24,758.95 m` 3D distance |
| **Area (Bounding Box)** | `17,940.0 m × 18,800.0 m` (UTM 35N `[598720, 4061060, 616660, 4079860]`) |
| **Grid & Gaps** | `1 km` spaced grid with gaps over non-burnable cells (water, settlements, bare ground) |
| **Elevation Range (`z`)** | `3.1 m` to `794.5 m` |
| **Ignition Point (Local XY)** | `(9950.0 m, 3200.0 m)` (closest sensors: `node[49]` and `node[50]`) |
| **Default Radio / Battery** | `TX = 14.0 dBm`, `SF9`, `batteryInitJ = 2000.0 J` |

---

## 2. Coordinate Conversion (`UTM 35N → OMNeT++`)

Real-world geographic coordinates in `D1.csv` use **UTM Zone 35N (`EPSG:32635`)**, where `x` (easting) increases eastward and `y` (northing) increases northward in large numbers (around `600,000 m` and `4,070,000 m`).

In OMNeT++, the playground origin `(0, 0)` sits at the **top-left (NW) corner** and `y` increases **downward (southward)**. Keeping numbers small and local also makes Qtenv visualization readable. So `prepare_scenario.py` transforms every node using the dataset bounding box `[x_min, y_min, x_max, y_max]`:

- `x_omnet_m = x - x_min` (`x - 598720.0`)
- `y_omnet_m = y_max - y` (`4079860.0 - y`)
- `z_omnet_m = elevation_m`

Because `WildfirePathLoss` computes full **3D Euclidean distance** between `txPos` and `rxPos`, keeping `z_omnet_m` means terrain elevation differences are preserved in every link calculation.

---

## 3. Python Input Adapter (`simulation/tools/prepare_scenario.py`)

Rather than hardcoding 239 positions into C++ or NED files, `prepare_scenario.py` converts any deployment matching `schemas/schemas.yaml` into clean OMNeT++ inputs under `simulation/data_in/` (ignored by Git via `simulation/.gitignore`).

### Running the Adapter
```bash
# Default: Marmaris D1, 1 sink (preserves node[0] from D1.csv)
simulation/.venv/bin/python3 simulation/tools/prepare_scenario.py

# Optional: deterministic multi-sink placement (farthest-point sampling)
simulation/.venv/bin/python3 simulation/tools/prepare_scenario.py --n-sinks 3
```

### Generated Files in `simulation/data_in/`

| File | Purpose |
| :--- | :--- |
| `D1_topology.ini` | Defines `[Config Topology_D1]` with `numNodes`, `areaWidth`, `areaHeight`, and per-node `role`, `initialX/Y/Z`, `initialLoRaTP`, `initialLoRaSF`, and `batteryInitJ`. *(Contains no NED-only `@display(...)` strings.)* |
| `D1_nodes_omnet.csv` | Lookup table with both local OMNeT++ meters (`x_omnet_m`, `y_omnet_m`, `z_omnet_m`) and original UTM coordinates, fuel model, and radio/battery defaults. |
| `D1_fire_trace_fire.csv` | Failure schedule for `failure_model = "fire"`, sorted by `node_id` (`0..238`). Null `t_fail_s` / `t_arrival_s` are encoded as `-1.0` and null `flame_length_m` as `0.0` so Phase 3 C++ `FireController` can parse them directly without `NaN` strings. |
| `D1_fire_trace_random.csv` | Matched random-failure control schedule (`failure_model = "random"`) using the same `-1.0` / `0.0` sentinel encoding. |
| `D1_metadata.json` | Machine-readable summary: bounding box, ignition XY, sink list, elevation range, deterministic SF9 range, static 3D BFS graph metrics, and per-model failure summaries (including sink-failure flags). |

---

## 4. Network & Configuration Wiring

To keep Phase 1 tests completely self-contained, `simulations/omnetpp.ini` was left unchanged and two new files were added under `simulation/FinalProjectFlora/simulations/`:

- **`WildfireMeshNetwork.ned`**: Declares the full-scale network (`numNodes = default(239)`, `areaWidth = default(17940m)`, `areaHeight = default(18800m)`), creates the shared `LoRaMedium` with `WildfirePathLoss`, and instantiates `node[numNodes]` as `MeshLoRaNode`.
- **`marmaris.ini`**: Uses two OMNeT++ INI features to avoid duplicating configuration:
  - `include omnetpp.ini` inherits the shared `[General]` radio/medium settings (such as `maxTransmissionDuration = 4s` and `energyDetection = -125dBm`).
  - `include ../../data_in/D1_topology.ini` loads the generated node coordinates, and `extends = Topology_D1` applies them to the connectivity test configs:
    - `Marmaris239Connectivity` (`sigma = 0.0 dB`, deterministic channel)
    - `Marmaris239ConnectivityShadowing` (`sigma = 4.0 dB`, stochastic log-normal fading)

Both test configs run `SmokeTestApp` for `300 s`, sending 5 flood waves (`t = 10, 70, 130, 190, 250 s`) from the NE corner **`node[13]`** to the SW sink **`node[0]`** with `maxHops = 20`.

---

## 5. Static vs. Live Connectivity Verification

### Static 3D Graph Check (`prepare_scenario.py`)
With deterministic `WildfirePathLoss` defaults (`TX = 14 dBm`, `d0 = 1000 m`, `B = 128.95`, `n = 3.0`, `antennaGain = 2.0 dB`, `SF9 sensitivity = -130 dBm`), the theoretical maximum single-hop range is:

- `d_max = 1000 × 10^((14 - 128.95 + 2 - (-130)) / (10 × 3)) = 3701.12 m`

A breadth-first search (BFS) from sink `node[0]` over all 3D Euclidean links `<= 3701.12 m` confirms:
- **Reachability:** `239 / 239` (`all_connected = true`)
- **Node degree (neighbors):** min `5`, avg `30.921`, max `44`
- **Hops to sink `node[0]`:** mean `4.084`, max `8`

### Live OMNeT++ Run Results (`Cmdenv`, Release Build)
All three simulations finished cleanly with exit code `0` and zero runtime errors:

| Configuration | Wall-Clock Time | Unique Nodes Reached | Sink Deliveries | Sink Hops | Sink Latency (s) | Sink RSSI (dBm) | Sink SNR (dB) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `SmokeTest4Node` *(Phase 1 regression)* | `0.006 s` *(1000 s sim)* | `4 / 4` | `9 / 9` pre-fail (`0` post-fail) | `3` | `1.472–1.928` | `-122.13` | `7.87` |
| `Marmaris239Connectivity` (`sigma = 0.0`) | **`0.99 s`** *(300 s sim)* | **`239 / 239`** | **`5 / 5`** | `9–12` | `5.645–11.065` | `-129.68` to `-113.07` (mean `-123.57`) | `0.32–16.93` (mean `6.43`) |
| `Marmaris239ConnectivityShadowing` (`sigma = 4.0`) | **`0.95 s`** *(300 s sim)* | **`239 / 239`** | **`4 / 5`** *(seq 2 missed sink)* | `7–10` | `6.821–9.202` | `-129.58` to `-123.77` (mean `-126.93`) | `0.42–6.23` (mean `3.07`) |

**Key observations from the live 239-node runs:**
1. **Fast execution at scale:** A 300 s simulated run across 239 nodes (~120k events, ~373 MiB RAM) completes in under `1 second`, confirming OMNeT++ + `WildfirePathLoss` handles the full topology comfortably.
2. **Real MAC contention effects:** Under pure flooding, unique receivers per wave in `Marmaris239Connectivity` dipped from `238` (wave 1) to `185` (wave 5) because of EU868 duty-cycle cooldowns and broadcast collisions — and actual paths took `9–12` hops rather than the ideal `8`.
3. **Realistic shadowing behavior:** With `sigma = 4.0 dB`, random positive fading allowed `seq 3` to reach sink `node[0]` in **7 hops** (shorter than the deterministic 8-hop minimum), while negative fading dropped `seq 2` before reaching `node[0]`.

---

## 6. Important Dataset Note for Phase 3 (`FireController`)

Inspection of `data/fire_trace.parquet` revealed a critical difference between the two failure models:

- **`fire`:** `120` nodes fail, `119` survive (`t_fail_s` `133.974–548961.217 s`). **Sink `node[0]` survives** (`t_fail_s = -1.0` in CSV).
- **`random`:** `120` nodes fail, `119` survive (same failure-time multiset). **Sink `node[0]` is scheduled to fail at `t_fail_s = 43057.737 s` (~11.96 h).**

`D1_metadata.json` explicitly flags this (`"any_sink_fails": true`). Phase 3 and Phase 5 should handle sink shutdown cleanly when evaluating `random` runs, since once the only sink fails in a 1-sink run, downstream PDR naturally drops to zero for the rest of the horizon.
