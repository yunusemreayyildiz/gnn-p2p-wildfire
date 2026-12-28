#include "MeshLoRaMac.h"

#include <algorithm>
#include <cstdio>
#include "inet/common/INETMath.h"
#include "inet/common/ModuleAccess.h"
#include "inet/common/Protocol.h"
#include "inet/common/ProtocolTag_m.h"
#include "inet/common/Simsignals.h"
#include "inet/linklayer/common/InterfaceTag_m.h"
#include "inet/linklayer/common/MacAddressTag_m.h"
#include "inet/physicallayer/wireless/common/contract/packetlevel/SignalTag_m.h"
#include "LoRa/LoRaMacFrame_m.h"
#include "LoRa/LoRaTagInfo_m.h"
#include "../packets/MeshPacket_m.h"
#include "../phy/MeshLoRaReceiver.h"

namespace wildfire {

Define_Module(MeshLoRaMac);

MeshLoRaMac::~MeshLoRaMac()
{
    //Clean up self-message timers on module destruction
    cancelAndDelete(backoffTimer);
    cancelAndDelete(rxVisualTimer);
}

inet::MacAddress MeshLoRaMac::nodeIdToMac(int id)
{
    //Use broadcast address for negative IDs (e.g. nextHopId = -1)
    if (id < 0)
        return inet::MacAddress::BROADCAST_ADDRESS;

    //Generates MAC Address with fixed top 16-bits 02:00 and maps rest (32-bits) from integer value to hex.
    uint64_t val = 0x020000000000ULL | static_cast<uint64_t>(id & 0xFFFFFFFF);
    return inet::MacAddress(val);
}

void MeshLoRaMac::initialize(int stage)
{
    if (stage == INITSTAGE_LOCAL) {
        //Read parameters before base class calls configureNetworkInterface()
        nodeId = par("nodeId").intValue();
        const char *addrStr = par("address").stringValue();
        if (nodeId >= 0 && strcmp(addrStr, "auto") == 0)
            address = nodeIdToMac(nodeId);
        else
            address = parseMacAddressParameter(addrStr);

        headerLength = inet::B(par("headerLength").intValue());
        bitrate = par("bitrate").doubleValueInUnit("bps");
        dutyCycle = par("dutyCycle").doubleValue();
        backoffMin = par("backoffMin").doubleValueInUnit("s");
        backoffMax = par("backoffMax").doubleValueInUnit("s");
        maxBackoffAttempts = par("maxBackoffAttempts").intValue();
        batteryInitJ = par("batteryInitJ").doubleValueInUnit("J");
        supplyVoltageV = par("supplyVoltageV").doubleValue();
        txCurrentMa = par("txCurrentMa").doubleValue();
        rxCurrentMa = par("rxCurrentMa").doubleValue();
        cadIdlePowerMw = par("cadIdlePowerMw").doubleValue();
        enableVisualStateColors = par("enableVisualStateColors").boolValue();
        enableVisualStateLabels = par("enableVisualStateLabels").boolValue();
        enableTxRangeRing = par("enableTxRangeRing").boolValue();
        txVisualRange = par("txVisualRange").doubleValueInUnit("m");
        rxVisualHoldTime = par("rxVisualHoldTime").doubleValueInUnit("s");

        //Reset energy and MAC state
        batteryJ = batteryInitJ;
        lastEnergyUpdate = omnetpp::simTime();
        txEnergyWindowJ = 0.0;
        totalTxEnergyJ = 0.0;
        isDead = false;
        macState = MAC_IDLE;
        backoffAttempts = 0;
        sequenceNumber = 0;
        nextAllowedTxTime = SIMTIME_ZERO;
        currentTxIsFwd = false;
        windowPktsFwd = 0;
        totalPktsFwd = 0;
    }

    inet::MacProtocolBase::initialize(stage);

    if (stage == INITSTAGE_LOCAL) {
        //Resolve sibling radio and subscribe to TX/RX state and drop signals
        omnetpp::cModule *radioMod = inet::getModuleFromPar<omnetpp::cModule>(par("radioModule"), this);
        meshRadio = check_and_cast<MeshLoRaRadio *>(radioMod);
        radioMod->subscribe(inet::physicallayer::IRadio::transmissionStateChangedSignal, this);
        radioMod->subscribe(inet::physicallayer::IRadio::receptionStateChangedSignal, this);
        radioMod->subscribe(flora::LoRaRadio::droppedPacket, this);

        //Subscribe to receiver collision signal
        omnetpp::cModule *rxMod = radioMod->getSubmodule("receiver");
        if (rxMod != nullptr)
            rxMod->subscribe(MeshLoRaReceiver::meshCollisionSignal, this);

        //Find DropTailQueue connected upstream and subscribe to queue overflow drops
        txQueue = getQueue(gate(upperLayerInGateId));
        if (txQueue) {
            omnetpp::cModule *qMod = check_and_cast<omnetpp::cModule *>(txQueue.get());
            qMod->subscribe(inet::packetDroppedSignal, this);
        }

        backoffTimer = new omnetpp::cMessage("backoffTimer");

        //Detect sink role and apply initial Qtenv UI settings
        isSinkRole = (hostModule != nullptr && hostModule->hasPar("role") &&
                      hostModule->par("role").stdstringValue() == "sink");
        visualState = VIS_UNSET;
        if (hasGUI()) {
            rxVisualTimer = new omnetpp::cMessage("rxVisualTimer");
            updateNodeVisualState(VIS_IDLE);
        }
    }
    else if (stage == INITSTAGE_LINK_LAYER) {
        //Keep radio listening by default so unsolicited P2P mesh packets can be received
        meshRadio->setRadioMode(inet::physicallayer::IRadio::RADIO_MODE_RECEIVER);
    }
}

void MeshLoRaMac::configureNetworkInterface()
{
    //Populate INET InterfaceTable entry for this wireless NIC
    networkInterface->setDatarate(bitrate);
    networkInterface->setMacAddress(address);
    networkInterface->setMtu(255);
    networkInterface->setMulticast(true);
    networkInterface->setBroadcast(true);
    networkInterface->setPointToPoint(false);
}

void MeshLoRaMac::finish()
{
    //Clean up GUI-only timer so OMNeT++ reports no undisposed objects
    cancelAndDelete(rxVisualTimer);
    rxVisualTimer = nullptr;

    //Charge remaining idle time up to simulation end and record scalars (.sca)
    updateIdleEnergy();
    recordScalar("totalPktsTx", totalPktsTx);
    recordScalar("totalPktsRx", totalPktsRx);
    recordScalar("totalPktsFwd", totalPktsFwd);
    recordScalar("totalPktsDrop", totalPktsDrop);
    recordScalar("totalTxEnergyJ", totalTxEnergyJ);
    recordScalar("finalBatteryJ", batteryJ);
}

void MeshLoRaMac::updateIdleEnergy()
{
    omnetpp::simtime_t now = omnetpp::simTime();
    if (isDead) {
        lastEnergyUpdate = now;
        return;
    }

    //Deduct low-power CAD baseline energy for the elapsed interval dt
    double dt = (now - lastEnergyUpdate).dbl();
    lastEnergyUpdate = now;
    if (dt > 0.0) {
        double e = cadIdlePowerMw * 1e-3 * dt; //mW -> W * s = Joules
        consumeEnergy(e, false);
    }
}

void MeshLoRaMac::consumeEnergy(double joules, bool isTx)
{
    if (isDead || joules <= 0.0)
        return;
    //Ensure batteryJ never drops below 0 J
    double actual = std::min(batteryJ, joules);
    batteryJ = std::max(0.0, batteryJ - actual);
    if (isTx) {
        txEnergyWindowJ += actual;
        totalTxEnergyJ += actual;
    }

    //Trigger clean node shutdown if battery is exhausted
    if (batteryJ <= 0.0 && !isDead) {
        EV_WARN << "Node " << nodeId << " battery depleted at t=" << omnetpp::simTime() << "\n";
        shutdownMac();
    }
}

double MeshLoRaMac::getBatteryJ()
{
    //Refresh idle CAD energy before returning the current reading
    updateIdleEnergy();
    return batteryJ;
}

int MeshLoRaMac::getQueueLen() const
{
    if (isDead || !txQueue)
        return 0;
    return txQueue->getNumPackets();
}

void MeshLoRaMac::resetWindowCounters()
{
    //Clear per-window telemetry accumulators after each sampling interval
    txEnergyWindowJ = 0.0;
    windowPktsTx = 0;
    windowPktsRx = 0;
    windowPktsFwd = 0;
    windowPktsDrop = 0;
}

void MeshLoRaMac::shutdownMac()
{
    Enter_Method("shutdownMac");
    if (isDead)
        return;
    updateIdleEnergy();
    isDead = true;
    isSmokeDegraded = false;
    macState = MAC_DEAD;

    //Cancel timers and discard any pending outgoing packets
    if (backoffTimer && backoffTimer->isScheduled())
        cancelEvent(backoffTimer);
    if (rxVisualTimer && rxVisualTimer->isScheduled())
        cancelEvent(rxVisualTimer);
    deleteCurrentTxFrame();
    currentTxIsFwd = false;
    clearQueue();

    //Power off radio and mark interface DOWN in InterfaceTable
    if (meshRadio != nullptr)
        meshRadio->shutdownRadio();
    if (networkInterface != nullptr) {
        networkInterface->setCarrier(false);
        networkInterface->setState(inet::NetworkInterface::State::DOWN);
    }
    updateNodeVisualState(VIS_DEAD);
}

void MeshLoRaMac::setSmokeDegraded(bool degraded)
{
    Enter_Method_Silent();
    if (isDead || isSmokeDegraded == degraded)
        return;

    isSmokeDegraded = degraded;
    
    //Force an immediate refresh only when sitting idle so TX/RX flashes remain visible
    if (hasGUI() && visualState == VIS_IDLE) {
        visualState = VIS_UNSET;
        updateNodeVisualState(VIS_IDLE);
    }
}

void MeshLoRaMac::updateNodeVisualState(VisualState newState)
{
    //Skip all display-string work in headless Cmdenv or when state is unchanged
    if (!hasGUI() || hostModule == nullptr || newState == visualState)
        return;
    visualState = newState;

    //Set icon types for role of node
    omnetpp::cDisplayString& ds = hostModule->getDisplayString();
    ds.setTagArg("i", 0, isSinkRole ? "device/antennatower" : "misc/node");
    ds.setTagArg("is", 0, isSinkRole ? "s" : "vs");

    //Set icon colors for MAC states
    if (enableVisualStateColors) {
        switch (newState) {
            case VIS_IDLE:
                if (isSmokeDegraded) {
                    ds.setTagArg("i", 1, "#eab308"); //Amber while experiencing S1 smoke/heat degradation
                    ds.setTagArg("i", 2, "80");
                }
                else {
                    ds.setTagArg("i", 1, isSinkRole ? "#7e22ce" : "#16a34a");
                    ds.setTagArg("i", 2, isSinkRole ? "70" : "60");
                }
                break;
            case VIS_TX:
                ds.setTagArg("i", 1, "#f97316"); //Bright orange while transmitting
                ds.setTagArg("i", 2, "85");
                break;
            case VIS_RX:
                ds.setTagArg("i", 1, "#06b6d4"); //Cyan on decoded reception
                ds.setTagArg("i", 2, "85");
                break;
            case VIS_DEAD:
                ds.setTagArg("i", 1, "#475569"); //Dark gray when dead/failed
                ds.setTagArg("i", 2, "85");
                break;
            default:
                break;
        }
    }

    if (enableTxRangeRing && newState == VIS_TX && txVisualRange > 0.0) {
        //Live TX halo shown only while this node is actively transmitting
        char radiusBuf[32];
        std::snprintf(radiusBuf, sizeof(radiusBuf), "%.0f", txVisualRange);
        ds.setTagArg("r", 0, radiusBuf);
        ds.setTagArg("r", 1, "");        //Transparent interior so underlying nodes stay visible
        ds.setTagArg("r", 2, "#f97316"); //Orange ring matching TX node color
        ds.setTagArg("r", 3, "2");       //2 px outline width
    }
    else {
        ds.removeTag("r");
    }

    if (!enableVisualStateLabels) {
        ds.setTagArg("t", 0, "");
        return;
    }

    ds.setTagArg("t", 1, "t"); //Place compact state label above icon
    switch (newState) {
        case VIS_IDLE:
            if (isSmokeDegraded) {
                ds.setTagArg("t", 0, isSinkRole ? "SINK SMK" : "SMOKE");
                ds.setTagArg("t", 2, "#b45309");
            }
            else {
                ds.setTagArg("t", 0, isSinkRole ? "SINK" : "");
                ds.setTagArg("t", 2, isSinkRole ? "#7e22ce" : "");
            }
            break;
        case VIS_TX:
            ds.setTagArg("t", 0, isSinkRole ? "SINK TX" : "TX");
            ds.setTagArg("t", 2, "#ea580c");
            break;
        case VIS_RX:
            ds.setTagArg("t", 0, isSinkRole ? "SINK RX" : "RX");
            ds.setTagArg("t", 2, "#0891b2");
            break;
        case VIS_DEAD:
            ds.setTagArg("t", 0, "DEAD");
            ds.setTagArg("t", 2, "#dc2626");
            break;
        default:
            break;
    }
}

inet::queueing::IPassivePacketSource *MeshLoRaMac::getProvider(const omnetpp::cGate *gate)
{
    return (gate->getId() == upperLayerInGateId) ? txQueue.get() : nullptr;
}

void MeshLoRaMac::handleCanPullPacketChanged(const omnetpp::cGate *gate)
{
    Enter_Method("handleCanPullPacketChanged");
    //Discard queued packets if node is already dead
    if (isDead) {
        clearQueue();
        return;
    }
    //Start sending immediately if MAC is idle and queue has data
    if (macState == MAC_IDLE && canDequeuePacket())
        processNextFromQueue();
}

void MeshLoRaMac::handlePullPacketProcessed(inet::Packet *packet, const omnetpp::cGate *gate, bool successful)
{
    Enter_Method("handlePullPacketProcessed");
    throw omnetpp::cRuntimeError("MeshLoRaMac::handlePullPacketProcessed is not supported");
}

void MeshLoRaMac::handleUpperPacket(inet::Packet *packet)
{
    if (isDead) {
        delete packet;
        return;
    }
    //Drop if MAC is currently busy with another frame
    if (macState != MAC_IDLE || currentTxFrame != nullptr) {
        delete packet;
        windowPktsDrop++;
        totalPktsDrop++;
        return;
    }

    //Wrap frame and wait for duty-cycle cooldown + random backoff jitter
    currentTxFrame = encapsulateFrame(packet);
    backoffAttempts = 0;
    macState = MAC_BACKOFF;
    omnetpp::simtime_t earliest = std::max(omnetpp::simTime(), nextAllowedTxTime);
    scheduleAt(earliest + uniform(backoffMin, backoffMax), backoffTimer);
}

void MeshLoRaMac::processNextFromQueue()
{
    if (isDead || macState != MAC_IDLE || currentTxFrame != nullptr || !canDequeuePacket())
        return;

    //Pull next packet from DropTailQueue, encapsulate it, and schedule backoff
    inet::Packet *pkt = dequeuePacket();
    currentTxFrame = encapsulateFrame(pkt);
    backoffAttempts = 0;
    macState = MAC_BACKOFF;
    omnetpp::simtime_t earliest = std::max(omnetpp::simTime(), nextAllowedTxTime);
    scheduleAt(earliest + uniform(backoffMin, backoffMax), backoffTimer);
}

inet::Packet *MeshLoRaMac::encapsulateFrame(inet::Packet *pkt)
{
    pkt->addTagIfAbsent<inet::PacketProtocolTag>()->setProtocol(&inet::Protocol::apskPhy);
    const auto& meshHdr = pkt->peekAtFront<MeshPacket>();
    //Track whether this outgoing frame is a forwarded data packet so pkts_fwd <= pkts_tx holds strictly
    currentTxIsFwd = (meshHdr->getMsgType() == MESH_DATA && meshHdr->getOriginNodeId() != nodeId);
    //Map nextHopId (-1 for broadcast, or specific neighbor ID) to MAC address
    inet::MacAddress destMac = nodeIdToMac(meshHdr->getNextHopId());

    //Build FLoRa MAC frame header using the radio's active LoRa PHY settings
    auto macFrame = inet::makeShared<flora::LoRaMacFrame>();
    macFrame->setChunkLength(headerLength);
    macFrame->setTransmitterAddress(address);
    macFrame->setReceiverAddress(destMac);
    macFrame->setSequenceNumber(sequenceNumber++);
    macFrame->setLoRaTP(meshRadio->loRaTP);
    macFrame->setLoRaCF(meshRadio->loRaCF);
    macFrame->setLoRaSF(meshRadio->loRaSF);
    macFrame->setLoRaBW(meshRadio->loRaBW);
    macFrame->setLoRaCR(meshRadio->loRaCR);
    macFrame->setLoRaUseHeader(meshRadio->loRaUseHeader);

    //Attach LoRaTag required by flora::LoRaRadio::handleUpperPacket()
    auto loraTag = pkt->addTagIfAbsent<flora::LoRaTag>();
    loraTag->setCenterFrequency(meshRadio->loRaCF);
    loraTag->setBandwidth(meshRadio->loRaBW);
    loraTag->setSpreadFactor(meshRadio->loRaSF);
    loraTag->setCodeRendundance(meshRadio->loRaCR);
    loraTag->setUseHeader(meshRadio->loRaUseHeader);
    loraTag->setPower(inet::units::values::mW(inet::math::dBmW2mW(meshRadio->loRaTP)));

    pkt->insertAtFront(macFrame);
    return pkt;
}

void MeshLoRaMac::handleSelfMessage(omnetpp::cMessage *msg)
{
    if (msg == rxVisualTimer) {
        if (!isDead && macState != MAC_TRANSMITTING)
            updateNodeVisualState(VIS_IDLE);
        return;
    }
    if (msg == backoffTimer) {
        if (isDead || currentTxFrame == nullptr) {
            deleteCurrentTxFrame();
            currentTxIsFwd = false;
            if (!isDead)
                macState = MAC_IDLE;
            return;
        }
        //If radio is currently receiving another frame, defer transmission (CSMA/CAD)
        if (meshRadio->getReceptionState() == inet::physicallayer::IRadio::RECEPTION_STATE_RECEIVING) {
            if (backoffAttempts < maxBackoffAttempts) {
                backoffAttempts++;
                scheduleAt(omnetpp::simTime() + uniform(backoffMin, backoffMax), backoffTimer);
                return;
            }
            //Congestion drop after max backoff attempts
            windowPktsDrop++;
            totalPktsDrop++;
            deleteCurrentTxFrame();
            currentTxIsFwd = false;
            macState = MAC_IDLE;
            if (canDequeuePacket())
                processNextFromQueue();
            return;
        }
        //Channel is idle; begin transmission
        startTransmissionNow();
    }
    else {
        delete msg;
    }
}

void MeshLoRaMac::startTransmissionNow()
{
    if (isDead || currentTxFrame == nullptr)
        return;
    updateIdleEnergy();
    if (isDead)
        return;

    macState = MAC_TRANSMITTING;
    txStartTime = omnetpp::simTime(); //Saved so we can compute exact Time-on-Air when TX ends
    if (rxVisualTimer && rxVisualTimer->isScheduled())
        cancelEvent(rxVisualTimer);
    updateNodeVisualState(VIS_TX);
    meshRadio->setRadioMode(inet::physicallayer::IRadio::RADIO_MODE_TRANSMITTER);

    //Send a duplicate down so currentTxFrame stays owned by MAC until TX finishes
    inet::Packet *frameCopy = currentTxFrame->dup();
    const auto& macHdr = frameCopy->peekAtFront<flora::LoRaMacFrame>();
    auto macInd = frameCopy->addTagIfAbsent<inet::MacAddressInd>();
    macInd->setSrcAddress(macHdr->getTransmitterAddress());
    macInd->setDestAddress(macHdr->getReceiverAddress());
    sendDown(frameCopy);
}

void MeshLoRaMac::handleLowerPacket(inet::Packet *packet)
{
    if (isDead) {
        delete packet;
        return;
    }

    //Compute active RX duration from SignalTimeInd (fallback ~0.165 s for SF9)
    double rxDur = 0.165;
    auto timeInd = packet->findTag<inet::SignalTimeInd>();
    if (timeInd != nullptr) {
        double d = (timeInd->getEndTime() - timeInd->getStartTime()).dbl();
        if (d > 0.0)
            rxDur = d;
    }
    //Deduct idle CAD energy + active RX energy
    updateIdleEnergy();
    consumeEnergy(supplyVoltageV * (rxCurrentMa * 1e-3) * rxDur, false);
    if (isDead) {
        delete packet;
        return;
    }

    //Pop MAC header and accept only broadcasts or frames addressed to this node
    auto loraHeader = packet->popAtFront<flora::LoRaMacFrame>();
    inet::MacAddress rxAddr = loraHeader->getReceiverAddress();
    if (!rxAddr.isBroadcast() && rxAddr != address) {
        delete packet;
        return;
    }

    //Preserve SignalPowerInd/SnirInd tags and attach MAC/interface indications for upper layer
    auto macInd = packet->addTagIfAbsent<inet::MacAddressInd>();
    macInd->setSrcAddress(loraHeader->getTransmitterAddress());
    macInd->setDestAddress(rxAddr);
    if (networkInterface != nullptr)
        packet->addTagIfAbsent<inet::InterfaceInd>()->setInterfaceId(networkInterface->getInterfaceId());

    windowPktsRx++;
    totalPktsRx++;

    //Flash cyan RX state in Qtenv only for frames that actually decoded and passed MAC filtering
    if (hasGUI() && !isDead && macState != MAC_TRANSMITTING) {
        updateNodeVisualState(VIS_RX);
        if (rxVisualTimer != nullptr && rxVisualHoldTime > 0.0) {
            if (rxVisualTimer->isScheduled())
                cancelEvent(rxVisualTimer);
            scheduleAt(omnetpp::simTime() + rxVisualHoldTime, rxVisualTimer);
        }
    }

    sendUp(packet);
}

void MeshLoRaMac::receiveSignal(omnetpp::cComponent *source, omnetpp::simsignal_t signalID,
                                omnetpp::intval_t value, omnetpp::cObject *details)
{
    Enter_Method_Silent();
    if (isDead)
        return;

    if (signalID == inet::physicallayer::IRadio::transmissionStateChangedSignal) {
        auto newState = static_cast<inet::physicallayer::IRadio::TransmissionState>(value);
        //Detect exact moment current transmission finishes (TRANSMITTING -> IDLE)
        if (transmissionState == inet::physicallayer::IRadio::TRANSMISSION_STATE_TRANSMITTING &&
            newState == inet::physicallayer::IRadio::TRANSMISSION_STATE_IDLE) {
            double toa = std::max(0.0, (omnetpp::simTime() - txStartTime).dbl());
            updateIdleEnergy();

            //Charge TX energy: V * I * Time-on-Air
            double txE = supplyVoltageV * (txCurrentMa * 1e-3) * toa;
            consumeEnergy(txE, true);

            //Enforce EU868 duty-cycle cooldown before next TX
            if (dutyCycle > 0.0 && toa > 0.0)
                nextAllowedTxTime = omnetpp::simTime() + toa * (1.0 / dutyCycle - 1.0);
            windowPktsTx++;
            totalPktsTx++;
            if (currentTxIsFwd) {
                windowPktsFwd++;
                totalPktsFwd++;
            }
            currentTxIsFwd = false;
            deleteCurrentTxFrame();
            if (!isDead) {
                macState = MAC_IDLE;
                updateNodeVisualState(VIS_IDLE);

                //Return immediately to listening mode and pull next queued packet if any
                meshRadio->setRadioMode(inet::physicallayer::IRadio::RADIO_MODE_RECEIVER);
                if (canDequeuePacket())
                    processNextFromQueue();
            }
        }
        transmissionState = newState;
    }
    else if (signalID == inet::physicallayer::IRadio::receptionStateChangedSignal) {
        receptionState = static_cast<inet::physicallayer::IRadio::ReceptionState>(value);
    }
    else if (signalID == flora::LoRaRadio::droppedPacket) {
        //Note: FLoRa emits droppedPacket on below-sensitivity receptions as well
        windowPktsDrop++;
        totalPktsDrop++;
    }
}

void MeshLoRaMac::receiveSignal(omnetpp::cComponent *source, omnetpp::simsignal_t signalID,
                                bool value, omnetpp::cObject *details)
{
    Enter_Method_Silent();
    if (isDead)
        return;
    //Count collisions reported by MeshLoRaReceiver
    if (signalID == MeshLoRaReceiver::meshCollisionSignal && value) {
        windowPktsDrop++;
        totalPktsDrop++;
    }
}

void MeshLoRaMac::receiveSignal(omnetpp::cComponent *source, omnetpp::simsignal_t signalID,
                                omnetpp::cObject *obj, omnetpp::cObject *details)
{
    Enter_Method_Silent();
    if (isDead)
        return;
    //Count queue overflow drops from DropTailQueue
    if (signalID == inet::packetDroppedSignal) {
        windowPktsDrop++;
        totalPktsDrop++;
    }
}

}
