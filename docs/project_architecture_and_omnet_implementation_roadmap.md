# Project Context and OMNeT++ Network Simulation Implementation Roadmap

## 1. Project Overview and Core Concept

This project aims to develop a **100% simulation- and software-based Simulation Testbed** without any physical hardware manufacturing or field deployment.

To overcome the vulnerabilities of traditional centralized IoT networks (cellular or satellite gateway-based)—such as coverage blind spots in dense forests and rugged terrains, excessive energy consumption, and single points of failure—this study models **multi-hop LoRa / P2P Mesh** wireless sensor networks (WSNs). The core novelty of the project lies in treating a wildfire not merely as a passive environmental variable measured by sensors, but as an **active, directional disruptor** that physically destroys sensor nodes and communication links as the fire front propagates.

### Primary Objectives:

1. Evaluate the routing resilience (PDR, end-to-end latency, network lifetime) of different wireless routing protocols under physically validated wildfire propagation.

2. Predict impending link/node failures proactively using Graph Neural Networks (GNN - GraphSAGE/GAT + GRU) trained **strictly on internal network telemetry metrics**, without access to any external fire data (e.g., ambient temperature, flame distance, or fire coordinates).

## 2. System Architecture (3 Modular Core Components)

The system consists of three decoupled core modules connected via file-based data contracts (`fire_trace.csv`, `nodes.csv`, `network_telemetry.csv`):

1. **Environmental and Wildfire Spread Model (Python):**

   * Focusing on Mediterranean forest ecosystems (e.g., Muğla region) as pilot scenarios, Sentinel-2 (NDMI), Copernicus DEM (slope/aspect), CORINE (fuel models), and ERA5 (wind/humidity) datasets are processed.

   * Wildfire propagation is simulated using Rothermel equations and an elliptical cellular automata approach, generating node failure timestamps in `fire_trace.csv`.

2. **Network Simulation Model (OMNeT++ / INET - FLoRa) -> *[Your Area of Responsibility]*:**

   * A multi-hop LoRa sensor network topology is constructed.

   * Nodes are dynamically shut down based on the failure trace from the fire model, and the performance of various routing protocols is benchmarked.

   * Internal network telemetry metrics at each time step ($t$) are exported to `network_telemetry.csv`.

3. **Analytical and Early Failure Prediction Layer (PyTorch Geometric):**

   * The network topology is modeled as a dynamic graph $G(t)=(V, E(t))$.

   * **Information Leakage Prevention:** External fire data (fire coordinates, temperature rise, distance to fire front) are **strictly prohibited** from entering the analytical layer. The GNN is trained solely on internal network telemetry to predict upcoming topological disconnections.

## 3. General Project Phases (Work Packages)

* **Phase 1 (Environmental Data Pipeline & Fire Spread Model):** Processing satellite/meteorological data, coding the Rothermel fire spread engine, validating against historical burn scars (IoU), and generating the node failure timeline (`fire_trace`).

* **Phase 2 (Network Simulation & Protocol Resilience):** Building the LoRa mesh network in OMNeT++, implementing dynamic node shutdown mechanisms, executing ~1,350 scenario runs across 3 routing protocols, and exporting network telemetry.

* **Phase 3 (Telemetry Pipeline & GNN Prediction Experiments):** Structuring the graph dataset and benchmarking GraphSAGE/GAT + GRU architectures against classical baselines (Persistence, GBM, LSTM, graph connectivity analysis) using a scenario-based split (*leave-scenario-out*).

* **Phase 4 (Integration & Statistical Validation):** Integrating all three modules, performing rigorous statistical significance tests (Friedman, Wilcoxon, PR-AUC, F1, Lead-Time), and packaging the open-source codebase and synthetic dataset.

## 4. OMNeT++ Network Simulation & Routing Module: Step-by-Step Roadmap

Your responsibility is to develop **Phase 2 (Network Simulation, Routing Algorithms, and Telemetry Generation)**. Coding agents should follow these sequential technical steps:

### Step 1: Environment Setup and Early Feasibility Test (Go / No-Go)

* **Libraries:** Integrate the **INET Framework** and **FLoRa** (Framework for LoRa) into OMNeT++ to provide LoRa physical layer and path-loss modeling.

* **Critical Check (Go/No-Go):** FLoRa is natively designed for star-topology LoRaWAN architectures. Build a minimal 3–4 node `.ned` topology to verify three core capabilities:

  1. Nodes can forward packets in a **multi-hop / P2P mesh** manner without relying on a central gateway.

  2. A node's radio interface (NIC) can be programmatically disabled at runtime via C++ without crashing the simulation.

  3. Physical layer metrics (`RSSI`, `SNR`) can be extracted in C++ and written to external files.

* **Plan B:** If FLoRa imposes insurmountable restrictions on multi-hop mesh routing or runtime node shutdown, immediately pivot to a **Python / SimPy** discrete-event simulation environment.

### Step 2: Network Topology and Physical Layer Configuration

* Define `.ned` network topologies scaled to the pilot area ($10\text{ km} \times 10\text{ km}$).

* Configure terrain Line-of-Sight (LoS) based on Copernicus DEM data and log-distance path-loss models.

* Parameterize node densities (`100`, `200`, `400` nodes) and data collection sink configurations (`1`, `2`, `3` sink nodes).

### Step 3: Routing Protocol Implementation (C++)

Implement three distinct routing protocols in C++ to benchmark resilience under wildfire propagation:

1. **Controlled Flooding:** Packet dissemination across the network bounded by TTL (Time-To-Live) and duplicate suppression caches.

2. **Tree-Based Routing (Gradient / RPL-like):** Hierarchical routing trees constructed via distance/cost gradients broadcast from sink nodes.

3. **Clustering-Based Routing (LEACH-like):** Dynamic Cluster Head (CH) election based on residual energy and link quality metrics, coupled with multi-hop inter-cluster forwarding.

### Step 4: Dynamic Node Shutdown and Fire Trace (`fire_trace`) Integration

* Write a C++ file parser to ingest `fire_trace.csv` (`node_id`, `failure_time`, `degradation_start_time`) generated by the Python fire model.

* Implement two distinct node failure variants using OMNeT++ self-messages (`cMessage` timers):

  * **S0 (Sudden Death):** Immediate node deactivation the moment the fire front reaches the node's cell.

  * **S1 (Gradual Degradation):** Application of progressive additional path loss (signal attenuation) to the radio channel due to approaching heat and dense smoke, followed by complete node shutdown.

* **Control Group (Random Failure Baseline):** Implement a matched random failure generator that disables the exact same number of nodes following the same temporal death curve, but **without spatial correlation**, to scientifically isolate the impact of directional fire propagation.

### Step 5: Telemetry Collection and Export (`network_telemetry.csv`)

* Implement a periodic telemetry exporter (`std::ofstream`) that logs the internal state of every active node at fixed intervals ($\Delta t = 60\text{ s}$) to feed the GNN pipeline.

* **Mandatory Node Feature Vector ($\mathbf{x}_i(t)$):**

  * `timestamp` (Time step $t$)

  * `node_id` (Unique node identifier)

  * `RSSI` and `SNR` (Average received signal strength and signal-to-noise ratio from neighbors)

  * `queue_length` (Current MAC/network buffer occupancy)

  * `packet_loss` (Local packet drop/loss rate)

  * `latency` (Single-hop or end-to-end packet delay)

  * `tx_count` and `rx_count` (Transmitted and received packet counts)

  * `neighbor_count` (Number of active one-hop neighbors)

* Additionally, compute run-level protocol resilience metrics at the end of each simulation: **Packet Delivery Ratio (PDR)**, **Average Alarm Latency**, and **Network Lifetime** (time until first sink isolation and time until 50% of nodes lose connectivity).

### Step 6: Scenario Grid and Batch Automation (`omnetpp.ini`)

* Automate the full experimental matrix via `omnetpp.ini` iteration variables:

  * `3` node densities $\times$ `3` sink configurations $\times$ `3` routing protocols $\times$ `10` wildfire/meteorological scenarios $\times$ `5` random seeds = **~1,350 independent simulation runs**.

* Create headless command-line execution scripts (`opp_run -u Cmdenv`) to run the batch simulations in parallel and generate the complete dataset.