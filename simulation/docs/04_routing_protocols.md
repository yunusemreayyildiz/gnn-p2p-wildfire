# Phase 4: Multi-Hop Routing Protocols (`flooding`, `tree`, `heed_like`)

In Phases 1–3 we built the custom P2P LoRa PHY/MAC stack, scaled it to the real **239-node Marmaris 2021 (`D1`)** deployment, and added `FireController` to drive dynamic wildfire and random node failures (`S0` and `S1`). In **Phase 4**, we replace the single-source `SmokeTestApp` with **all-sensor periodic traffic** and the **three routing protocols** required by `schemas/schemas.yaml`.

> For a full visual walkthrough with mini-forest scenario diagrams for all three algorithms, pros/cons, benchmark charts, and component integration schemas, see **[Phase 4 Multi-Hop Routing Protocols Report (PDF)](Phase4_Routing_Protocols_Report.pdf)**.

---

## 1. Shared Foundation: `BaseMeshRoutingApp`

All three protocols inherit from **`BaseMeshRoutingApp`** (`src/routing/BaseMeshRoutingApp.{ned,h,cc}`), which implements both `IMeshApp` (OMNeT++ module interface) and `IMeshLifecycle` (external failure hook called by `FireController`).

Keeping common mechanics in one base class ensures fair protocol comparisons and clean Phase 5 telemetry:
- **All-sensor staggered traffic:** All `238` alive sensors generate `MESH_DATA` packets every `dataInterval` (default `1200 s` = 1 pkt / 20 min, staying realistic under EU868 1% duty cycle), starting randomly in `[60 s, 360 s]` so initial routes converge first.
- **Neighbor table & freshness eviction:** Every decoded packet updates `neighbors[srcId]` (`hopToSink`, `lastRssiDbm`, `lastSnrDb`, `metric`, `isCH`, `lastHeard`). Silent/dead neighbors are evicted after `neighborTimeout = 750 s`.
- **Bounded duplicate cache:** Stores `(originNodeId, seqId)` in a FIFO-evicting `std::set` + `std::deque` (`seenCacheMaxSize = 2000`) so memory stays flat over 168-hour runs.
- **Single shared delivery CSV:** All 239 nodes share one static `std::ofstream` (opened once at startup, closed cleanly when the last node runs `finish()`), eliminating per-packet file open/close overhead.
- **Phase 5 Telemetry Getter API:** Uniform methods matching `schemas/schemas.yaml`:
  `getProtocolName()`, `getParentId()`, `getHopToSink()`, `getActiveNeighborCount()`, `getWindowRssiMeanDbm()`, `getWindowSnrMeanDb()`, `getWindowLatencyMeanS()`, `getWindowPktsOriginated()`, `getWindowPktsFwd()`, `getWindowPktsDelivered()`, and `resetWindowStats()`.

> `SmokeTestApp` remains completely intact so Phase 1–3 regression tests continue working unchanged.

---

## 2. The Three Implemented Protocols

| Protocol (`schemas.yaml`) | Class (`wildfire.routing.*`) | Forwarding | Control Messages | Key Parameters |
| :--- | :--- | :--- | :--- | :--- |
| **`flooding`** | `FloodingRoutingApp` | Broadcast (`nextHopId = -1`) | Periodic `MESH_BEACON` *(only for `hop_to_sink` telemetry)* | `rebroadcastProb = 0.5`, `beaconInterval = 300s` |
| **`tree`** | `TreeRoutingApp` | Unicast (`nextHopId = parentId`) | Gradient `MESH_BEACON` (`hop = 0` at sink) | `minParentRssiDbm = -126.0`, `hysteresisRssiDb = 3.0` |
| **`heed_like`** | `HeedRoutingApp` | Unicast (Member → CH → Sink) | `MESH_BEACON`, `MESH_CLUSTER_ADV`, `MESH_CLUSTER_JOIN` | `clusterRoundInterval = 600s`, `chContentionWindow = 20s`, `energyWeight = 0.6`, `linkWeight = 0.4` |

### `flooding` — Controlled Probabilistic Flooding
- Each sensor originates a broadcast `MESH_DATA` packet (`nextHopId = -1`, `destNodeId = -1`, `ttl = maxHops = 20`).
- Neighbors drop already-seen `(originNodeId, seqId)` copies; otherwise, if `ttl > 1`, they rebroadcast with probability `rebroadcastProb = 0.5`.
- `getParentId()` always returns `-1` (`null` in Parquet per `schemas/schemas.yaml`).

### `tree` — Gradient / RPL-Like Tree Routing
- Sinks broadcast `MESH_BEACON` with `senderHopToSink = 0` starting at `t = uniform(1, 3 s)`.
- When a sensor learns its first route (or improves its hop count), it schedules a fast jittered beacon (`1–6 s`) so the 8-hop Marmaris tree converges well before data starts at `60 s`.
- **`recomputeParent()`** chooses the lowest `hopToSink + 1` fresh neighbor, preferring links `>= -126 dBm`, tie-breaking by strongest RSSI, and applying `3 dB` hysteresis so small link variations don't cause parent flapping.
- Data is sent **unicast** directly to `parentId`, so non-target neighbors drop it at MAC without forwarding — eliminating nearby duplicate storms. If a parent dies or expires, nodes immediately re-select a backup parent and guard against 2-node loops (`parentId != srcId`).

### `heed_like` — Energy- & Link-Aware Dynamic Clustering
- Maintains a sink-rooted hop gradient (`MESH_BEACON`) so every node knows `hopToSink`.
- Every `clusterRoundInterval = 600 s` (first round at `35 s`), each alive sensor computes:
  `metric = 0.6 × (batteryJ / batteryInitJ) + 0.4 × clamp((avgRssiDbm + 130) / 30, 0, 1)`
- Nodes wait `(1.0 - metric) × 20 s + uniform(0, 2 s)` before advertising — so **higher-energy, better-connected nodes announce Cluster Head (`MESH_CLUSTER_ADV`, `isFinalCH = true`) first**.
- Non-CH sensors cancel their own election timer upon hearing a CH, pick the best reachable CH, and send a unicast **`MESH_CLUSTER_JOIN`** (once per round).
- **Members** transmit data unicast to their CH (with fallback if a CH dies mid-round). **CHs** relay multi-hop toward the sink via `selectChNextHop()` (priority: direct sink → lower-hop CH → lower-hop sensor fallback).

---

## 3. Benchmark Results (239-Node Marmaris, 3 Hours = `10,800 s`)

All 2 regressions (`SmokeTest4Node`, `Marmaris239Connectivity`) and all 6 Phase 4 runs finished cleanly with exit code `0`, zero compiler warnings, zero runtime warnings, and zero undisposed-object leaks.

| Configuration | Orig | Deliv | **PDR** | **MAC TX** | **Forwards** | Beacons | **TX Energy** | Mean Final Batt | Mean Hops | Mean Latency | NoRoute | Parent Chg | CH Elect | Collisions |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`MarmarisFloodingFireS0`** | `2,080` | `902` | `43.4%` | `98,631` | `124,008` | `8,461` | `3,534.2 J` | `1,902.06 J` | `4.01` | `3,119.1 s` | `0` | `0` | `0` | `367,574` |
| **`MarmarisTreeFireS0`** | `2,080` | **`1,417`** | **`68.1%`** | **`15,762`** | **`5,538`** | `8,459` | **`564.8 J`** | **`1,980.29 J`** | **`3.81`** | **`933.0 s`** | `0` | `758` | `0` | **`12,822`** |
| **`MarmarisHeedFireS0`** | `2,079` | `1,165` | `56.0%` | `22,315` | `5,876` | `8,476` | `799.6 J` | `1,975.79 J` | `4.01` | `997.8 s` | `15` | `7,316` | `998` | `93,442` |
| **`MarmarisTreeFireS1`** | `2,080` | `1,461` | `70.2%` | `15,718` | `5,373` | `8,487` | `563.2 J` | `1,980.38 J` | `3.83` | `893.2 s` | `1` | `891` | `0` | `13,337` |
| **`MarmarisHeedFireS1`** | `2,079` | `1,076` | `51.8%` | `22,017` | `5,824` | `8,472` | `788.9 J` | `1,976.23 J` | `3.95` | `1,132.4 s` | `26` | `7,174` | `1,016` | `92,514` |
| **`MarmarisTreeRandomS0`** | `2,080` | `1,466` | `70.5%` | `15,940` | `5,634` | `8,474` | `571.2 J` | `1,980.09 J` | `3.97` | `991.6 s` | `0` | `968` | `0` | `12,856` |

### Key Takeaways
1. **Unicast eliminates the duplicate storm:** Compared to `flooding`, `tree` cuts **MAC TX by 84.0%**, **forwards by 95.5%**, **TX energy by 84.0%**, **collisions by 96.5%**, and **latency by 70.1%** — while boosting **PDR from 43.4% → 68.1%**.
2. **Real EU868 queueing bottleneck:** In `flooding`, `Forwards (124,008)` exceeds completed `MAC TX (98,631)` because ~25k queued frames were still waiting behind the 1% duty-cycle cooldown at `t = 10,800 s`, pushing mean delivery latency to ~52 minutes (`3,119.1 s`).
3. **Why `heed_like` sits between `flooding` and `tree`:** `heed_like` cuts MAC TX by **77.4%** and forwards by **95.3%** with active cluster rotation (`998` CH elections, `5,897` joins). Synchronized 20-second election bursts add control-plane collisions (`93,442`), and S1 smoke visibly impacts CH links (PDR `56.0% → 51.8%`, `NoRouteDrop` `15 → 26`).
4. **Active wildfire self-healing:** `Tree` actively re-routed around failing and smoking nodes (`758` parent changes in S0, rising to **`891`** under S1 smoke, and **`968`** under spatially scattered random failures).

---

## 4. Next Step — Phase 5 (`TelemetryCollector` & Parquet Export)

Every component required by the simulator is now live and verified:
- Custom P2P LoRa PHY/MAC (Phase 1)
- 239-node Marmaris topology + input adapter (Phase 2)
- `FireController` S0/S1 & random traces (Phase 3)
- `flooding`, `tree`, and `heed_like` routing protocols (Phase 4)

**Phase 5** will add `TelemetryCollector` (`window_s = 300s` default, configurable to `60s`), separate genuine local MAC drops from distant out-of-range chatter, export `network_telemetry/<scenario_id>.parquet` + `scenario_manifest.parquet`, and pass `scripts/validate_dataset.py --strict`.
