#include "SmokeTestApp.h"

#include <cmath>
#include <fstream>
#include <iomanip>
#include "inet/common/INETMath.h"
#include "inet/common/ModuleAccess.h"
#include "inet/common/packet/Packet.h"
#include "inet/physicallayer/wireless/common/contract/packetlevel/SignalTag_m.h"
#include "../packets/MeshPacket_m.h"

namespace wildfire {

Define_Module(SmokeTestApp);

bool SmokeTestApp::csvHeaderWritten = false;

void SmokeTestApp::initialize(int stage)
{
    cSimpleModule::initialize(stage);
    if (stage == inet::INITSTAGE_LOCAL) {
        //Read values from NED file
        nodeId = par("nodeId").intValue();
        role = par("role").stdstringValue();
        failTime = par("failTime").doubleValueInUnit("s");
        sourceNodeId = par("sourceNodeId").intValue();
        sinkNodeId = par("sinkNodeId").intValue();
        sendInterval = par("sendInterval").doubleValueInUnit("s");
        firstSendTime = par("firstSendTime").doubleValueInUnit("s");
        maxHops = par("maxHops").intValue();
        payloadBytes = par("payloadBytes").intValue();
        logFile = par("logFile").stdstringValue();

        //Reset counters
        isDead = false;
        seqCounter = 0;
        pktsOriginated = 0;
        pktsForwarded = 0;
        pktsDeliveredAtSink = 0;
        csvHeaderWritten = false;
    }
    else if (stage == inet::INITSTAGE_APPLICATION_LAYER) { //Runs after NIC and MAC layers are initialized
        omnetpp::cModule *host = inet::getContainingNode(this);
        meshMac = check_and_cast<MeshLoRaMac *>(host->getSubmodule("LoRaNic")->getSubmodule("mac"));

        //If it's a node which is selected as the one which sends the first packet, schedule a timer.
        if (nodeId == sourceNodeId) {
            sendTimer = new omnetpp::cMessage("sendTimer");
            scheduleAt(firstSendTime, sendTimer);
        }

        //If a node is planned to be fail, schedule a timer to shutdown at specific time.
        if (failTime >= 0.0) {
            shutdownTimer = new omnetpp::cMessage("shutdownTimer");
            scheduleAt(failTime, shutdownTimer);
        }
    }
}

void SmokeTestApp::handleMessage(omnetpp::cMessage *msg)
{
    //If it's a shutdown packet (scheduled to itself), kill the node and uninitialize everything.
    if (msg == shutdownTimer) {
        isDead = true;
        cancelAndDelete(sendTimer);
        sendTimer = nullptr;
        if (meshMac != nullptr)
            meshMac->shutdownMac();

        logRxEvent("NODE_SHUTDOWN", nodeId, nodeId, -1, 0, 0.0, NAN, NAN);
        EV_INFO << "Node " << nodeId << " shut down cleanly at t=" << omnetpp::simTime() << "s\n";
        cancelAndDelete(shutdownTimer);
        shutdownTimer = nullptr;
        return;
    }

    //Remove packet if message arrives to dead node to avoid memory leaks.
    if (isDead) {
        delete msg;
        return;
    }

    //If scheduled packet sending time arrives, node sends a packet outside.
    if (msg == sendTimer) {
        sendNewPacket();
        scheduleAt(omnetpp::simTime() + sendInterval, sendTimer);
        return;
    }

    //If node receives a packet from outside, forwards the packet to outside again from lower layer.
    auto *pkt = check_and_cast<inet::Packet *>(msg);
    handleLowerPacket(pkt);
}

void SmokeTestApp::sendNewPacket()
{
    if (isDead)
        return;

    seqCounter++;
    auto pkt = new inet::Packet("MeshData");
    auto hdr = inet::makeShared<MeshPacket>();
    hdr->setChunkLength(inet::B(payloadBytes));
    hdr->setMsgType(MESH_DATA);
    hdr->setOriginNodeId(nodeId);
    hdr->setSrcNodeId(nodeId);
    hdr->setNextHopId(-1); // broadcast flood for smoke test
    hdr->setDestNodeId(sinkNodeId);
    hdr->setSeqId(seqCounter);
    hdr->setHopCount(0);
    hdr->setTtl(maxHops);
    hdr->setCreationTime(omnetpp::simTime());
    pkt->insertAtFront(hdr);

    //For node to remember if it receives the same packet which it already generated
    seenPackets.insert({nodeId, seqCounter});

    pktsOriginated++;
    send(pkt, "lowerLayerOut");
}

void SmokeTestApp::handleLowerPacket(inet::Packet *pkt)
{
    //Radio signal statistics to be logged
    double rssiDbm = NAN; //RSSI: How loud is the signal we received (measured in dBm)
    double snrDb = NAN; //SNR: How clear or noisy the signal we received (measured in dB)
    if (auto pwr = pkt->findTag<inet::SignalPowerInd>()) {
        double mw = pwr->getPower().get() * 1000.0; //Convert mW to W
        if (mw > 0.0)
            rssiDbm = inet::math::mW2dBmW(mw);
    }
    if (auto snir = pkt->findTag<inet::SnirInd>()) {
        double lin = snir->getMinimumSnir();
        if (lin > 0.0)
            snrDb = 10.0 * std::log10(lin);
    }

    //Read contents of packet and update if needed
    const auto& hdr = pkt->peekAtFront<MeshPacket>();
    int originId = hdr->getOriginNodeId();
    int srcId = hdr->getSrcNodeId();
    int seqId = hdr->getSeqId();
    int hopCount = hdr->getHopCount() + 1;
    int ttl = hdr->getTtl() - 1;
    omnetpp::simtime_t creation = hdr->getCreationTime();

    //Insert the packet to seenPackets if it's seen for first time otherwise drop the packet
    if (!seenPackets.insert({originId, seqId}).second) {
        delete pkt;
        return;
    }

    //Total elapsed time since the packet was originally generated
    double latencyS = (omnetpp::simTime() - creation).dbl();

    if (role == "sink" || nodeId == sinkNodeId) {
        pktsDeliveredAtSink++;
        logRxEvent("SINK_DELIVERED", originId, srcId, seqId, hopCount, latencyS, rssiDbm, snrDb);
        EV_INFO << "Sink " << nodeId << " received seq=" << seqId << " from origin=" << originId
                << " via=" << srcId << " hops=" << hopCount << " RSSI=" << rssiDbm
                << " dBm SNR=" << snrDb << " dB\n";
        delete pkt;
        return;
    }

    logRxEvent("HOP_RX", originId, srcId, seqId, hopCount, latencyS, rssiDbm, snrDb);

    //Forwards the packet to MAC & Queue layer.
    if (ttl > 0) {
        auto fwdPkt = new inet::Packet("MeshFwd");
        auto fwdHdr = inet::makeShared<MeshPacket>(*hdr);
        fwdHdr->setSrcNodeId(nodeId);
        fwdHdr->setNextHopId(-1);
        fwdHdr->setHopCount(hopCount);
        fwdHdr->setTtl(ttl);
        fwdPkt->insertAtFront(fwdHdr);
        pktsForwarded++;
        send(fwdPkt, "lowerLayerOut");
    }

    delete pkt;
}

void SmokeTestApp::logRxEvent(const char *eventType, int originId, int srcId, int seqId,
                              int hopCount, double latencyS, double rssiDbm, double snrDb)
{
    //Return if log filepath is not defined.
    if (logFile.empty())
        return;

    std::ios::openmode mode = csvHeaderWritten ? (std::ios::out | std::ios::app) : (std::ios::out | std::ios::trunc);
    std::ofstream out(logFile, mode);
    if (!out.is_open())
        return;
    if (!csvHeaderWritten) {
        out << "t_s,event,node_id,origin_id,src_id,seq_id,hop_count,latency_s,rssi_dbm,snr_db,battery_j,tx_energy_j\n";
        csvHeaderWritten = true;
    }
    double batt = meshMac ? meshMac->getBatteryJ() : NAN;
    double txE = meshMac ? meshMac->getTxEnergyWindowJ() : NAN;
    out << std::fixed << std::setprecision(3)
        << omnetpp::simTime().dbl() << "," << eventType << "," << nodeId << ","
        << originId << "," << srcId << "," << seqId << "," << hopCount << ","
        << latencyS << "," << rssiDbm << "," << snrDb << ","
        << std::setprecision(4) << batt << "," << txE << "\n";
}

void SmokeTestApp::onExternalNodeFailure(const char *cause)
{
    Enter_Method("onExternalNodeFailure");
    if (isDead)
        return;

    isDead = true;
    cancelAndDelete(sendTimer);
    sendTimer = nullptr;
    cancelAndDelete(shutdownTimer);
    shutdownTimer = nullptr;
    if (meshMac != nullptr)
        meshMac->shutdownMac();

    //Log the external failure and print in the console.
    logRxEvent("NODE_SHUTDOWN", nodeId, nodeId, -1, 0, 0.0, NAN, NAN);
    EV_INFO << "Node " << nodeId << " failed externally (cause=" << 
        (cause ? cause : "unknown") << ") at t=" << omnetpp::simTime() << "s\n";
}

void SmokeTestApp::finish()
{
    cancelAndDelete(sendTimer);
    sendTimer = nullptr;
    cancelAndDelete(shutdownTimer);
    shutdownTimer = nullptr;
    recordScalar("pktsOriginated", pktsOriginated);
    recordScalar("pktsForwarded", pktsForwarded);
    recordScalar("pktsDeliveredAtSink", pktsDeliveredAtSink);
}

}
