# Phase 3: `FireController` — Wildfire Failures (S0 / S1) & Random Baseline

In Phase 2 we scaled our LoRa mesh to the real 239-node Marmaris 2021 (`D1`) map and prepared two failure timelines under `simulation/data_in/`: `D1_fire_trace_fire.csv` (wildfire propagation) and `D1_fire_trace_random.csv` (matched random-failure control baseline). In **Phase 3**, we connect those timelines to live OMNeT++ runtime behavior using **`FireController`**.

> For a full visual walkthrough with flow diagrams, singleton vs. per-node architecture, S0/S1 timeline, and the 168-hour survival curve, see **[Phase 3 FireController Architecture & Verification Report (PDF)](Phase3_FireController_Report.pdf)**.

---

## 1. What `FireController` Does

`FireController` (`src/fire/FireController.{ned,h,cc}`) is a single coordinator module sitting inside `WildfireMeshNetwork`. At startup (`INITSTAGE_APPLICATION_LAYER`), it reads the configured CSV file and schedules OMNeT++ self-message timers (`FireEventMsg`) for every node whose `t_fail_s >= 0.0` (nodes with `-1.0` survive the entire run).

When `fireTraceFile` is left empty (`""`), `FireController` schedules **zero** timers and stays completely inert, so Phase 2 connectivity tests (`Marmaris239Connectivity`, `Marmaris239ConnectivityShadowing`) remain untouched.

### Supported Failure Modes

| Mode | Behavior | Parameters Used |
| :--- | :--- | :--- |
| **`S0` (Sudden Death)** | Nodes operate normally until their exact `t_fail_s`, then shut down instantly (MAC powered off, radio set to `OFF`, interface marked `DOWN`). | `fireTraceFile`, `degradationMode = "S0"` |
| **`S1` (Gradual Smoke / Heat Degradation)** | Before `t_fail_s`, schedules progressive extra path-loss steps (`SMOKE_STEP`) linearly ramping from `0 dB` up toward `maxSmokeAttenuationDb` via `WildfirePathLoss::setNodeExtraAttenuation()`. At `t_fail_s`, clears the smoke entry and shuts the node down. | `degradationMode = "S1"`, `degradationLeadTime` (`1800s`), `degradationStepInterval` (`300s`), `maxSmokeAttenuationDb` (`15.0`) |

> **Note on early failures:** For nodes with `t_fail_s < degradationLeadTime` (such as `node[50]` at `133.974 s`), `FireController` clamps `tStart = max(0.0, t_fail_s - degradationLeadTime)` so no negative timestamp is ever scheduled.

> **Note on `random` runs:** By default, `applyS1ToRandom = false`, so random hardware failures skip the smoke ramp even if `degradationMode = "S1"`. `allowSinkFailure = true` follows the trace faithfully — including shutting down sink `node[0]` at `43,057.737 s` in `D1_fire_trace_random.csv`.

---

## 2. Clean Protocol Decoupling (`IMeshLifecycle`)

To avoid tying `FireController` to `SmokeTestApp`, Phase 3 adds a tiny C++ interface: **`src/routing/IMeshLifecycle.h`**:

- Declares `virtual void onExternalNodeFailure(const char *cause) = 0;`
- `SmokeTestApp` implements it today (and Phase 4's `flooding`, `tree`, and `heed_like` protocols will implement the same method).
- When `EVT_NODE_FAIL` fires, `FireController`:
  1. Clears any S1 smoke entry for that node from `WildfirePathLoss`.
  2. Notifies the app via `IMeshLifecycle::onExternalNodeFailure(cause)` (canceling timers cleanly and logging `NODE_SHUTDOWN`).
  3. Calls `MeshLoRaMac::shutdownMac()` to guarantee the MAC, queue, radio, and `InterfaceTable` entry are shut down.

`FireController` also tracks per-node status (`failed`, `actualCause`, `currentAttDb`, `aliveNodeCount`) and exposes read-only getters (`isNodeFailed()`, `getNodeExtraAttenuationDb()`, `getFailureCause()`, `getAliveNodeCount()`) for Phase 5's `TelemetryCollector`.

---

## 3. Qtenv Visual Feedback for S1 Smoke & Failure

`MeshLoRaMac` adds a lightweight `setSmokeDegraded(bool)` flag (GUI-only visual change; zero effect on Cmdenv or physics):

| State | Icon Color | Top Label |
| :--- | :--- | :--- |
| **Normal Idle Sensor** | Green (`#16a34a`) | *(none)* |
| **S1 Smoke-Degraded (Idle)** | Amber (`#eab308`) | `SMOKE` *(or `SINK SMK`)* |
| **Dead / Failed** | Dark Gray (`#475569`) | `DEAD` *(red text)* |

---

## 4. Phase 3 Configurations (`simulations/marmaris.ini`)

| Config | Trace File | Mode | Horizon | Purpose |
| :--- | :--- | :---: | :---: | :--- |
| `MarmarisFireS0` | `D1_fire_trace_fire.csv` | `S0` | `50,000 s` | Sudden wildfire shutdown verification |
| `MarmarisFireS1` | `D1_fire_trace_fire.csv` | `S1` | `50,000 s` | Progressive smoke attenuation (`1800 s` lead, `300 s` steps, `15 dB` peak) + shutdown |
| `MarmarisRandomS0` | `D1_fire_trace_random.csv` | `S0` | `50,000 s` | Matched random-failure baseline (crosses sink `node[0]` failure at `43,057.737 s`) |

Each config writes both:
- **`results/<config>_events.csv`** (`t_s,event,node_id,fail_mode,extra_att_db,alive_count`)
- **`results/<config>_app.csv`** (same packet-event schema as Phases 1 & 2)

---

## 5. Verification Results (Clean Release Build, Zero Warnings)

All simulations exited with code `0`, zero warnings, and zero undisposed-object errors:

| Run | Failures Executed | Max `|dt|` vs. Trace | Smoke Steps | Alive End | Sink Deliveries |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `SmokeTest4Node` *(regression)* | `1 / 1` (`node[2]`) | `0.0000 s` | `0` | `3` | `9 / 9` pre-fail (`382` events) |
| `Marmaris239Connectivity` *(regression)* | `0` *(inert)* | — | `0` | `239` | `5 / 5` (`84,014` events) |
| `MarmarisFireS0` (`50,000 s`) | `70 / 70` | **`0.0000 s`** | `0` | `169` | `84 / 84` (`9–12` hops, mean `-124.56 dBm`) |
| `MarmarisFireS1` (`50,000 s`) | `70 / 70` | **`0.0000 s`** | **`353`** (`2.50–12.59 dB`) | `169` | `84 / 84` (`9–12` hops, mean `-124.23 dBm`) |
| `MarmarisRandomS0` (`50,000 s`) | `70 / 70` | **`0.0000 s`** | `0` | `169` | `64` pre-fail, **`0` post-sink-fail** (`t > 43,057.737 s`) |
| `MarmarisFireS0` *(full `168 h` = `604,800 s`)* | **`120 / 120`** | **`0.0000 s`** | `0` | **`119`** | **`168 / 168`** (`9–13` hops, `4m 28s` sim, `641.9 MiB` flat RSS) |

### Key Verified Behaviors
1. **Exact S1 Smoke Attenuation:** Comparing identical `(node_id, src_id, seq_id)` receptions between `MarmarisFireS0` and `MarmarisFireS1` confirmed exact step drops of **`-2.5 dB`, `-5.0 dB`, `-10.0 dB`, and `-12.5 dB`** (mean `-4.71 dB` across 26 identical-sender pairs) right before node shutdown.
2. **Clean Sink Failure Handling (`MarmarisRandomS0`):** Sink `node[0]` failed cleanly at **`43,057.737 s`** (source `node[13]` had failed at `37,950.197 s`), with zero crashes and zero `SINK_DELIVERED` events afterward.
3. **Full 168-Hour Stability & Battery Budget:** From `node[50]` at `133.974 s` through the 120th and final failure (`node[163]` at `548,961.217 s`), `alive_count` ended at `119`, memory stayed completely flat (`641.9 MiB` RSS), and remaining battery across logged nodes stayed between `1,895.38 J` and `1,999.99 J` out of `2,000 J`.

---

## 6. Next Step — Phase 4 (Routing Protocols)

With the physical stack, 239-node Marmaris map, and dynamic fire/random failure engine all verified, **Phase 4** replaces `SmokeTestApp` behind `IMeshApp` + `IMeshLifecycle` with the three routing protocols required by `schemas/schemas.yaml`:
- **`flooding`** (controlled TTL + duplicate suppression)
- **`tree`** (gradient/RPL-like parent selection & unicast forwarding to sink)
- **`heed_like`** (dynamic energy- and link-quality-aware cluster-head election + multi-hop relay)
