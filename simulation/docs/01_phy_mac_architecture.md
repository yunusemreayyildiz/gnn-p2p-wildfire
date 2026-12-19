# PHY & MAC Quick Reference (Phase 1)

> **Full Explanation:** For the complete beginner-friendly walkthrough (OMNeT++ lifecycle, architecture diagrams, packet TX/RX trace, and smoke test results), see **[Phase1_Simulation_Architecture_Report.pdf](Phase1_Simulation_Architecture_Report.pdf)**.

**Package:** `wildfire` (`simulation/FinalProjectFlora/src/`)

---

## 1. Why Custom Subclasses Were Built Over FLoRa

| Base FLoRa Class | Limitation for P2P Mesh | Our Subclass (`wildfire::`) | Key Change |
|---|---|---|---|
| `flora::LoRaMac` | LoRaWAN Class A: sleeps in `IDLE`, only listens in RX1/RX2 after TX, drops broadcasts. | `MeshLoRaMac` | Always-listening RX when idle, CSMA/CAD backoff, 1% EU868 duty cycle, unicast + broadcast, CAD battery model. |
| `flora::LoRaReceiver` | Hardcodes `check_and_cast<LoRaMac *>` on packet collisions (crashes with custom MACs). | `MeshLoRaReceiver` | Keeps `isPacketCollided()` capture-effect logic, removes the `LoRaMac` cast, emits `meshCollision`. |
| `flora::LoRaRadio` | Shutdown hooks commented out; PHY params coupled to `SimpleLoRaApp`. | `MeshLoRaRadio` | Loads PHY params from NED; adds crash-free `shutdownRadio()` and `nodeDead` guards. |
| `flora::LoRaLogNormalShadowing` | Indoor/urban defaults (`127.41 dB` at `40 m`) yield zero links at 1 km spacing. | `WildfirePathLoss` (extends `LoRaPathLossOulu`) | 3D forest log-distance + shadowing (`d0 = 1000 m`) plus per-node S1 extra-attenuation hooks. |

*Note: `flora::LoRaReceiver::createListening()` looks up `node->getSubmodule("LoRaNic")->getSubmodule("radio")` by exact name, so `MeshLoRaNode` keeps the interface submodule named `LoRaNic`.*

---

## 2. Module Responsibilities at a Glance

- **`MeshLoRaNic`** (`src/node/MeshLoRaNic.ned`): Extends INET `WirelessInterface`; wires `DropTailQueue` (`packetCapacity = 64`) → `MeshLoRaMac` → `MeshLoRaRadio` (`LoRaTransmitter` + `MeshLoRaReceiver`).
- **`MeshLoRaMac`** (`src/mac/MeshLoRaMac.{ned,h,cc}`):
  - Maps `nodeId` deterministically to MAC addresses (`02:00:00:00:00:00 | nodeId`, or `FF:FF:FF:FF:FF:FF` when `nextHopId < 0`).
  - Wraps `MeshPacket` with `LoRaMacFrame` + `LoRaTag` on TX; filters address and preserves `SignalPowerInd` (RSSI) & `SnirInd` (SNR) tags on RX.
  - States: `MAC_IDLE` → `MAC_BACKOFF` → `MAC_TRANSMITTING` → `MAC_IDLE` (or `MAC_DEAD` via `shutdownMac()`).
- **`MeshLoRaRadio`** (`src/phy/MeshLoRaRadio.{ned,h,cc}`): Initializes `loRaTP/CF/SF/BW/CR/UseHeader` in `INITSTAGE_LOCAL`; aborts active TX/RX and powers off on `shutdownRadio()`.
- **`MeshLoRaReceiver`** (`src/phy/MeshLoRaReceiver.{ned,h,cc}`): Evaluates collisions cleanly, records `meshNumCollisions`, and emits `meshCollision`.
- **`WildfirePathLoss`** (`src/phy/WildfirePathLoss.{ned,h,cc}`): Evaluates 3D distance path loss + shadowing inside `LoRaMedium`, with `setNodeExtraAttenuation()` / `clearNodeExtraAttenuation()` hooks (currently endpoint-only within `1.0 m`, ready for Phase 3 S1 mode).

---

## 3. Key Default Parameters & Formulas

| Component | Parameter | Default | Meaning |
|---|---|---|---|
| `MeshLoRaRadio` | `initialLoRaTP`, `CF`, `SF`, `BW`, `CR` | `14 dBm`, `868 MHz`, `SF9`, `125 kHz`, `4` | EU868 LoRa PHY config (`-130 dBm` SF9 sensitivity, ~`0.165 s` ToA). |
| `WildfirePathLoss` | `d0`, `B`, `n`, `sigma`, `antennaGain`, `maxRange` | `1000 m`, `128.95`, `3.0`, `4.0`, `2.0`, `15000 m` | Forest log-distance shadowing (`sigma = 0.0` in deterministic `SmokeTest4Node`). |
| `MeshLoRaMac` | `dutyCycle`, `backoffMin/Max`, `maxBackoffAttempts` | `0.01`, `0.05 s / 0.5 s`, `5` | 1% duty-cycle cooldown (`ToA × (1/dutyCycle − 1)`) and CSMA/CAD retries. |
| `MeshLoRaMac` | `batteryInitJ`, `supplyVoltageV`, `txCurrentMa`, `rxCurrentMa`, `cadIdlePowerMw` | `2000 J`, `3.3 V`, `44.0 mA`, `9.7 mA`, `0.15 mW` | Monotonic CAD + TX/RX energy model (`~90.7 J` idle over 168 h). |
| `omnetpp.ini` | `maxTransmissionDuration`, `energyDetection` | `4 s`, `-125 dBm` | Allows SF9–SF12 frames in INET medium and sets CSMA/CAD busy threshold. |

**Path Loss:** `PL(d) [dB] = B + 10 · n · log10(max(d, 1) / d0) − antennaGain + Normal(0, sigma) + extraDb`  
**Energy:** `E_idle = 0.15 mW × dt`, `E_tx = 3.3 V × 44 mA × ToA`, `E_rx = 3.3 V × 9.7 mA × rxDur` (shuts down cleanly if `batteryJ == 0`).
