# OMNeT++ Network Simulation Layer (`simulation/`)

This directory contains the **OMNeT++ / INET / FLoRa** multi-hop LoRa peer-to-peer (P2P) mesh network simulation layer for the wildfire sensor network testbed, along with documentation and report-generation tools.

> **Workspace Boundary:** All OMNeT++ source code, topologies, configurations, helper tools, outputs, and documentation live strictly inside `simulation/`.

---

## Phase 1 Overview

Standard FLoRa implements **LoRaWAN** (single-hop star topology where end-nodes sleep and only talk to gateways). In **Phase 1**, we built and verified a custom P2P LoRa mesh stack on top of FLoRa's physical medium and INET's wireless framework so sensor nodes can:
- Listen continuously for neighboring peers and forward packets over multiple hops.
- Model 3D forest path loss, stochastic log-normal shadowing, and LoRa capture-effect collisions.
- Enforce randomized CSMA/CAD backoff, EU868 1% duty-cycle spacing, and a monotonic CAD + TX/RX battery energy model.
- Shut down cleanly at runtime without crashing INET/FLoRa.

To confirm that all layers communicate properly end-to-end before scaling up to the full Marmaris deployment, Phase 1 includes a 4-node multi-hop test network (`SmokeTest4Node`) running a minimal flooding application (`SmokeTestApp`).

---

## Directory Layout

```text
simulation/
├── README.md                                        # Project overview, build/run guide, and status
├── .gitignore                                       # Ignores .venv/, data_in/, output/, and run artifacts
├── docs/
│   ├── Phase1_Simulation_Architecture_Report.pdf    # Full Phase 1 architecture & walkthrough report
│   └── 01_phy_mac_architecture.md                   # Brief PHY/MAC quick-reference summary
├── tools/
│   └── build_phase1_report.py                       # Script that generates the Phase 1 PDF report
└── FinalProjectFlora/                               # OMNeT++ project (linked to flora & inet-4.7.0)
    ├── legacy/                                      # Archived initial 8-node sendDirect prototype
    ├── simulations/
    │   ├── package.ned                              # package wildfire.simulations;
    │   ├── SmokeTest4Node.ned                       # 4-node test network using LoRaMedium + WildfirePathLoss
    │   └── omnetpp.ini                              # SmokeTest4Node & SmokeTest4NodeShadowing configs
    └── src/
        ├── package.ned                              # package wildfire;
        ├── packets/                                 # MeshPacket.msg (shared packet header & message types)
        ├── phy/                                     # MeshLoRaRadio, MeshLoRaReceiver, WildfirePathLoss
        ├── mac/                                     # MeshLoRaMac (P2P MAC, backoff, duty cycle, energy)
        ├── node/                                    # MeshLoRaNic, MeshLoRaNode
        ├── routing/                                 # IMeshApp interface, SmokeTestApp
        └── telemetry/                               # Reserved for Phase 5 TelemetryCollector
```

---

## Active Phase 1 Components

| Layer | Module(s) | Responsibility |
|---|---|---|
| **Application / Routing** | `IMeshApp`, `SmokeTestApp` | Minimal broadcast-flooding app: generates periodic `MESH_DATA` packets at `sourceNodeId`, deduplicates via `seenPackets`, forwards relays, triggers shutdown at `failTime`, and logs CSV events. |
| **Node / NIC Wiring** | `MeshLoRaNode`, `MeshLoRaNic` | Compound node combining `InterfaceTable`, `StationaryMobility`, `LoRaNic` (`DropTailQueue` + `MeshLoRaMac` + `MeshLoRaRadio`), and swappable `app`. |
| **MAC Layer** | `MeshLoRaMac` | Always-listening P2P MAC: deterministic `nodeIdToMac()` addressing, `LoRaMacFrame`/`LoRaTag` encapsulation, CSMA/CAD backoff, 1% EU868 duty cycle, CAD + TX/RX battery tracking, and `shutdownMac()`. |
| **PHY Layer (Node)** | `MeshLoRaRadio`, `MeshLoRaReceiver` | NED-configured LoRa PHY parameters, crash-free `shutdownRadio()`, and safe collision handling (`meshCollision` signal) without FLoRa's LoRaWAN MAC cast. |
| **Channel (Medium)** | `LoRaMedium`, `WildfirePathLoss` | 3D Euclidean log-distance path loss + log-normal shadowing, plus endpoint extra-attenuation hooks (`setNodeExtraAttenuation`) for future smoke/heat degradation. |

---

## Build & Run (Headless `Cmdenv`)

**Prerequisites:** OMNeT++ `6.5.0` (`/home/ferit/omnetpp-6.5.0/bin`) and sibling projects `inet-4.7.0` and `flora` built one directory above the repository root.

```bash
export PATH="/home/ferit/omnetpp-6.5.0/bin:$PATH"
cd simulation/FinalProjectFlora

# Regenerate Makefile (only needed when adding/removing .cc or .msg files)
opp_makemake -f --deep -X legacy -O out \
  -KFLORA_PROJ=../../../flora -KINET_4_7_0_PROJ=../../../inet-4.7.0 \
  -DINET_IMPORT -I'$(INET_4_7_0_PROJ)/src' -I'$(FLORA_PROJ)/src' -Isrc \
  -L'$(FLORA_PROJ)/src' -L'$(INET_4_7_0_PROJ)/src' -lflora'$(D)' -lINET'$(D)'

# Compile release executable
make -j$(nproc) MODE=release

# Run deterministic 4-node communication test (sigma = 0.0 dB)
cd simulations
../FinalProjectFlora -u Cmdenv -c SmokeTest4Node \
  -n ../src:.:../../../../flora/src:../../../../inet-4.7.0/src \
  omnetpp.ini

# Run stochastic shadowing variant (sigma = 4.0 dB)
../FinalProjectFlora -u Cmdenv -c SmokeTest4NodeShadowing \
  -n ../src:.:../../../../flora/src:../../../../inet-4.7.0/src \
  omnetpp.ini
```

### Outputs Produced
Running the configs above writes to `simulation/FinalProjectFlora/simulations/results/`:
- **Event CSV logs:** `smoke_test_4node.csv` and `smoke_test_4node_shadowing.csv` (`t_s`, `event`, `node_id`, `origin_id`, `src_id`, `seq_id`, `hop_count`, `latency_s`, `rssi_dbm`, `snr_db`, `battery_j`, `tx_energy_j`).
- **OMNeT++ result files:** `SmokeTest4Node-#0.{sca,vec,vci}` and `SmokeTest4NodeShadowing-#0.{sca,vec,vci}` containing per-module scalars (`totalPktsTx`, `totalPktsRx`, `totalPktsDrop`, `finalBatteryJ`, `meshNumCollisions`, `pktsOriginated`, `pktsForwarded`, `pktsDeliveredAtSink`).

---

## Documentation

- **[Phase 1 Simulation Architecture & Component Report (PDF)](docs/Phase1_Simulation_Architecture_Report.pdf)** — Full beginner-friendly report covering OMNeT++ lifecycle, layered tree architecture, top-down TX and bottom-up RX walkthroughs, visual diagrams, and test results.
- **[PHY & MAC Quick Reference](docs/01_phy_mac_architecture.md)** — Brief scannable reference of PHY/MAC classes, defaults, and formulas.

---

## Intentionally Simplified in Phase 1 (Planned for Later Phases)

- **Topology & Coordinates (Phase 2):** Currently uses 4 manually placed nodes in `SmokeTest4Node`; Phase 2 will load all 239 Marmaris nodes from `data/nodes/D1.csv`.
- **Fire Failure Scheduling (Phase 3):** Currently uses a single hardcoded `failTime = 500s` on `node[2]`; Phase 3 will add `FireController` driven by `data/fire_trace.parquet` (`fire` vs. `random`, sudden death S0 and gradual smoke degradation S1).
- **Routing Protocols (Phase 4):** `SmokeTestApp` uses simple broadcast flooding (`nextHopId = -1`) and leaves `MeshPacket` fields (`senderHopToSink`, `metric`, `isFinalCH`) and extra `MeshMsgType` values unused until Flooding, Tree, and HEED-like clustering are implemented.
- **Path-Loss Attenuation & Drop Counters (Phases 3 & 5):** `WildfirePathLoss` currently applies extra S1 attenuation only at TX/RX endpoints (within `1.0 m`), and `MeshLoRaMac` currently counts FLoRa's `droppedPacket` signal (which includes distant below-sensitivity ambient transmissions); Phase 5's `TelemetryCollector` will separate genuine local drops and export schema-validated Parquet telemetry.
