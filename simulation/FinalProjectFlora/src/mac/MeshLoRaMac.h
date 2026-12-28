#ifndef WILDFIRE_MAC_MESHLORAMAC_H_
#define WILDFIRE_MAC_MESHLORAMAC_H_

#include "inet/linklayer/base/MacProtocolBase.h"
#include "inet/linklayer/contract/IMacProtocol.h"
#include "inet/queueing/contract/IActivePacketSink.h"
#include "inet/physicallayer/wireless/common/contract/packetlevel/IRadio.h"
#include "../phy/MeshLoRaRadio.h"

// --- Custom P2P LoRa MAC Layer ---
// * Replaces FLoRa's LoRaWAN-only LoRaMac so nodes can hear peers anytime (always-on RX when idle).
// * Sits between aplication layer (for example, SmokeTestApp) and physical layers (MeshLoRaReceiver, MeshLoRaRadio...)
// * Handles packet framing and addressing, channel access, duty-cycle enforcement and battery tracking.

namespace wildfire {

class MeshLoRaMac : public inet::MacProtocolBase, public inet::IMacProtocol, public inet::queueing::IActivePacketSink
{
  public:
    using cIListener::finish;
    using inet::MacProtocolBase::receiveSignal;

  protected:
    //MAC finite state machine states
    enum MacState {
        MAC_IDLE = 0,         //Radio listening in RX (Receiver) mode; also ready to send
        MAC_BACKOFF = 1,      //Waiting for duty-cycle cooldown and/or random jitter
        MAC_TRANSMITTING = 2, //Radio actively transmitting a frame
        MAC_DEAD = 3          //Node permanently shut down (fire failure or battery empty)
    };

    //Visual state rendered on the parent MeshLoRaNode icon in Qtenv (GUI-only)
    enum VisualState {
        VIS_UNSET = -1,
        VIS_IDLE = 0,
        VIS_TX = 1,
        VIS_RX = 2,
        VIS_DEAD = 3
    };

    //Parameters loaded from NED/INI
    int nodeId = -1;
    inet::MacAddress address;
    inet::B headerLength = inet::B(8);
    double bitrate = 1760.0;
    double dutyCycle = 0.01;
    double backoffMin = 0.05;
    double backoffMax = 0.5;
    int maxBackoffAttempts = 5;
    double batteryInitJ = 2000.0;
    double supplyVoltageV = 3.3;
    double txCurrentMa = 44.0;
    double rxCurrentMa = 9.7;
    double cadIdlePowerMw = 0.15;
    bool enableVisualStateColors = true;
    bool enableVisualStateLabels = true;
    bool enableTxRangeRing = true;
    double txVisualRange = 3700.0;
    double rxVisualHoldTime = 0.25;

    //Module references & runtime state
    MeshLoRaRadio *meshRadio = nullptr;
    bool isSinkRole = false;
    bool isSmokeDegraded = false;
    VisualState visualState = VIS_UNSET;
    omnetpp::cMessage *rxVisualTimer = nullptr;    //GUI-only timer to clear cyan RX flash back to idle
    inet::physicallayer::IRadio::TransmissionState transmissionState =
        inet::physicallayer::IRadio::TRANSMISSION_STATE_UNDEFINED;
    inet::physicallayer::IRadio::ReceptionState receptionState =
        inet::physicallayer::IRadio::RECEPTION_STATE_UNDEFINED;
    MacState macState = MAC_IDLE;
    bool isDead = false;

    //Timers & sequencing
    omnetpp::cMessage *backoffTimer = nullptr;     //Self-message fired when backoff ends
    int backoffAttempts = 0;                       //Current consecutive busy-channel retries
    int sequenceNumber = 0;                        //MAC frame sequence counter
    omnetpp::simtime_t txStartTime = SIMTIME_ZERO; //Timestamp when current TX started (for ToA calculation)
    omnetpp::simtime_t nextAllowedTxTime = SIMTIME_ZERO; //Earliest next TX allowed by duty cycle

    //Energy accounting (CAD idle + TX + RX)
    double batteryJ = 2000.0;
    double txEnergyWindowJ = 0.0;
    double totalTxEnergyJ = 0.0;
    omnetpp::simtime_t lastEnergyUpdate = SIMTIME_ZERO;

    //Window & cumulative packet counters (for telemetry & end-of-run scalars)
    bool currentTxIsFwd = false;
    long windowPktsTx = 0;
    long windowPktsRx = 0;
    long windowPktsFwd = 0;
    long windowPktsDrop = 0;
    long totalPktsTx = 0;
    long totalPktsRx = 0;
    long totalPktsFwd = 0;
    long totalPktsDrop = 0;

  protected:
    //Initializes parameters, signal subscriptions, queue handle, and switches radio to RX mode.
    virtual void initialize(int stage) override;

    //Updates final idle energy and records scalar statistics at end of simulation.
    virtual void finish() override;

    //Registers MAC address, MTU, and capabilities with INET's InterfaceTable.
    virtual void configureNetworkInterface() override;

    //Handles backoffTimer expiration (retry if busy, drop if max attempts hit, else transmit).
    virtual void handleSelfMessage(omnetpp::cMessage *msg) override;

    //Handles direct upper-layer packet push if bypassed past DropTailQueue.
    virtual void handleUpperPacket(inet::Packet *packet) override;

    //Handles frames arriving from radio: deducts RX energy, filters MAC address, sends up to app.
    virtual void handleLowerPacket(inet::Packet *packet) override;

    //Listens to radio TX/RX state changes and FLoRa droppedPacket signal.
    virtual void receiveSignal(omnetpp::cComponent *source, omnetpp::simsignal_t signalID,
                               omnetpp::intval_t value, omnetpp::cObject *details) override;
    //Listens to MeshLoRaReceiver::meshCollisionSignal.
    virtual void receiveSignal(omnetpp::cComponent *source, omnetpp::simsignal_t signalID,
                               bool value, omnetpp::cObject *details) override;
    //Listens to DropTailQueue packetDroppedSignal (queue overflow).
    virtual void receiveSignal(omnetpp::cComponent *source, omnetpp::simsignal_t signalID,
                               omnetpp::cObject *obj, omnetpp::cObject *details) override;

    //Dequeues the next packet from txQueue, encapsulates it, and schedules random backoff.
    void processNextFromQueue();

    //Wraps a MeshPacket in a LoRaMacFrame and attaches LoRaTag with PHY parameters.
    inet::Packet *encapsulateFrame(inet::Packet *pkt);

    //Switches radio to TRANSMITTER mode and sends a copy of currentTxFrame down to PHY.
    void startTransmissionNow();

    //Deducts baseline CAD idle listening energy elapsed since lastEnergyUpdate.
    void updateIdleEnergy();

    //Subtracts energy from batteryJ (clamped at 0) and shuts down MAC if battery depletes.
    void consumeEnergy(double joules, bool isTx);

    //Updates parent MeshLoRaNode icon, color, and short top label when visual state changes (GUI-only).
    void updateNodeVisualState(VisualState newState);

  public:
    MeshLoRaMac() = default;
    virtual ~MeshLoRaMac();

    //Deterministically maps integer nodeId to a locally administered MAC address (-1 = broadcast).
    static inet::MacAddress nodeIdToMac(int id);
    const inet::MacAddress& getMacAddress() const { return address; }

    //IActivePacketSink interface (lets DropTailQueue notify MAC when a packet is ready to pull)
    virtual inet::queueing::IPassivePacketSource *getProvider(const omnetpp::cGate *gate) override;
    virtual void handleCanPullPacketChanged(const omnetpp::cGate *gate) override;
    virtual void handlePullPacketProcessed(inet::Packet *packet, const omnetpp::cGate *gate, bool successful) override;

    //Runtime node shutdown API (called by FireController, app or on battery depletion)
    void shutdownMac();
    void setSmokeDegraded(bool degraded);
    bool isNodeDead() const { return isDead; }

    //Telemetry getters (called by TelemetryCollector / apps)
    double getBatteryJ();
    double getTxEnergyWindowJ() const { return txEnergyWindowJ; }
    int getQueueLen() const;
    long getPktsTxWindow() const { return windowPktsTx; }
    long getPktsRxWindow() const { return windowPktsRx; }
    long getPktsFwdWindow() const { return windowPktsFwd; }
    long getPktsDropWindow() const { return windowPktsDrop; }
    void resetWindowCounters();
};

}

#endif
