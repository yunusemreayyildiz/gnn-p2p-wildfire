# Milestone 1: FLoRa-Based Multi-Hop P2P Mesh PHY & MAC Architecture

**Package:** `wildfire` (`simulation/FinalProjectFlora/src/`)

---

## 1. Why Standard FLoRa Required Custom P2P Subclasses

Standard `flora-1.3.2` implements **LoRaWAN (star topology)** where end-nodes only transmit uplinks to gateways and sleep otherwise. Adapting FLoRa's physical layer (`LoRaMedium`, `LoRaAnalogModel`, `LoRaTransmitter`) to a **multi-hop P2P mesh** required resolving three structural constraints inside `simulation/`:

1. **Star-only MAC (`flora::LoRaMac`):** Puts the radio in `RADIO_MODE_SLEEP` except during short RX1/RX2 windows after an uplink, forces `BROADCAST_ADDRESS` on TX, and discards broadcasts on RX.
   - **Solution (`wildfire::MeshLoRaMac`):** Implements an INET `MacProtocolBase` + `IActivePacketSink` P2P MAC that keeps `MeshLoRaRadio` in `RADIO_MODE_RECEIVER` when idle, performs randomized CSMA/CAD backoff (`backoffMin`–`backoffMax`) plus EU868 duty-cycle spacing (`dutyCycle = 0.01`), supports unicast (`nextHopId >= 0`) and broadcast (`nextHopId == -1`), and preserves `SignalPowerInd` (RSSI) and `SnirInd` (SNR) tags for upper layers.
2. **Hardcoded `LoRaMac` Cast in `flora::LoRaReceiver`:** On packet collisions, `LoRaReceiver::computeIsReceptionAttempted()` executes `check_and_cast<LoRaMac *>` on the node's `mac` submodule, crashing whenever a custom MAC is used.
   - **Solution (`wildfire::MeshLoRaReceiver`):** Subclasses `flora::LoRaReceiver` and overrides `computeIsReceptionAttempted()` to preserve FLoRa's `isPacketCollided()` capture-effect and timing logic while emitting `meshCollision` (`meshNumCollisions` scalar) without casting to `flora::LoRaMac`.
3. **Runtime Shutdown & App Decoupling in `flora::LoRaRadio`:** FLoRa's `LoRaRadio` leaves `handleNodeShutdown()`/`handleNodeCrash()` commented out and relies on `SimpleLoRaApp` to populate `loRaTP/CF/SF/BW/CR` fields.
   - **Solution (`wildfire::MeshLoRaRadio`):** Subclasses `flora::LoRaRadio`, initializes LoRa PHY parameters directly from NED (`initialLoRaTP = 14dBm`, `initialLoRaCF = 868MHz`, `initialLoRaSF = 9`, `initialLoRaBW = 125kHz`, `initialLoRaCR = 4`), and provides `shutdownRadio()` to safely abort active TX/RX timers, switch to `RADIO_MODE_OFF`, and discard subsequent signals/packets without crashing.

---

## 2. Module Hierarchy

```
Wildfire Simulation Network (e.g. SmokeTest4Node)
├── radioMedium: flora.LoRaPhy.LoRaMedium
│   ├── analogModel: LoRaAnalogModel
│   └── pathLoss: wildfire.phy.WildfirePathLoss (extends LoRaPathLossOulu)
└── node[i]: wildfire.node.MeshLoRaNode
    ├── interfaceTable: inet.networklayer.common.InterfaceTable
    ├── mobility: inet.mobility.static.StationaryMobility (3D: initialX/Y/Z)
    ├── LoRaNic: wildfire.node.MeshLoRaNic (extends WirelessInterface)
    │   ├── queue: DropTailQueue (packetCapacity = 64)
    │   ├── mac: wildfire.mac.MeshLoRaMac
    │   └── radio: wildfire.phy.MeshLoRaRadio
    │       ├── transmitter: flora.LoRaPhy.LoRaTransmitter
    │       └── receiver: wildfire.phy.MeshLoRaReceiver
    └── app: <IMeshApp> (Phase 1: wildfire.routing.SmokeTestApp)
```

---

## 3. Channel & Energy Models

### 3.1 `WildfirePathLoss` (Outdoor Forest Log-Distance + Shadowing)
FLoRa's default `LoRaLogNormalShadowing` (`d0 = 40 m`, `PL0 = 127.41 dB`, `gamma = 2.08`) yields ~156.5 dB path loss at 1 km, leaving zero links on the 1 km `D1.csv` grid. `WildfirePathLoss` extends `LoRaPathLossOulu` with 3D Euclidean distance and configurable parameters:

$$\text{PL}(d)\;[\text{dB}] = B + 10\,n\log_{10}\!\left(\frac{\max(d, 1)}{d_0}\right) - G_{\text{ant}} + X_\sigma + A_{\text{fire}}$$

Defaults: $d_0 = 1000\text{ m}$, $B = 128.95\text{ dB}$, $n = 3.0$, $\sigma = 4.0\text{ dB}$, $G_{\text{ant}} = 2.0\text{ dB}$, `maxRange = 15000 m`.  
Includes `setNodeExtraAttenuation(nodeId, pos, dB)` / `clearNodeExtraAttenuation(nodeId)` hooks for **S1 gradual smoke/heat degradation** in Phase 3.

### 3.2 LoRa CAD Battery Model (`MeshLoRaMac`)
To keep `battery_init_j = 2000 J` consistent with `data/nodes/D1.csv` across the **168-hour (604,800 s)** Marmaris fire horizon while preserving clear protocol energy differentiation:
- **CAD / Idle baseline (`cadIdlePowerMw = 0.15 mW`):** Consumes $0.15 \times 10^{-3}\text{ W} \times 604{,}800\text{ s} \approx 90.7\text{ J}$ over 168 h (~4.5% of 2000 J).
- **TX energy (`3.3 V × 44 mA × ToA` at 14 dBm):** Charged using actual FLoRa Time-on-Air (`~0.165 s` -> `~0.024 J` + backoff/preamble overhead -> `~0.036 J` per SF9 packet in our smoke test).
- **RX energy (`3.3 V × 9.7 mA × rxDur`):** Charged on received frames using `SignalTimeInd`.
- `batteryJ` is strictly monotonically non-increasing and triggers `shutdownMac()` if depleted to `0 J`.

---
