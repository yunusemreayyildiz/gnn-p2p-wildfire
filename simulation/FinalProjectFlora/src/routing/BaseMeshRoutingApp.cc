#include "BaseMeshRoutingApp.h"
#include <cmath>
#include <iomanip>
#include "inet/common/INETMath.h"
#include "inet/common/ModuleAccess.h"
#include "inet/physicallayer/wireless/common/contract/packetlevel/SignalTag_m.h"

namespace wildfire {

std::ofstream BaseMeshRoutingApp::sharedDeliveryStream;
std::string BaseMeshRoutingApp::sharedDeliveryPath;
int BaseMeshRoutingApp::activeModuleCount = 0;

BaseMeshRoutingApp::~BaseMeshRoutingApp(){
    cancelAndDelete(dataTimer);
    cancelAndDelete(shutdownTimer);
}

void BaseMeshRoutingApp::initialize(int stage){
    cSimpleModule::initialize(stage);

    if (stage == inet::INITSTAGE_LOCAL) {
        nodeId = par("nodeId").intValue();
        role = par("role").stdstringValue();
        failTime = par("failTime").doubleValueInUnit("s");
        dataInterval = par("dataInterval").doubleValueInUnit("s");
        dataStartMin = par("dataStartMin").doubleValueInUnit("s");
        dataStartMax = par("dataStartMax").doubleValueInUnit("s");
        maxHops = par("maxHops").intValue();
        payloadBytes = par("payloadBytes").intValue();
        neighborTimeout = par("neighborTimeout").doubleValueInUnit("s");
        seenCacheMaxSize = par("seenCacheMaxSize").intValue();
        summaryLogFile = par("summaryLogFile").stdstringValue();

        isDead = false;
        seqCounter = 0;
        neighbors.clear();
        seenDataSet.clear();
        seenDataQueue.clear();
        pktsOriginated = 0;
        pktsForwarded = 0;
        pktsDeliveredAtSink = 0;
        pktsNoRouteDrop = 0;
        resetWindowStats();

        activeModuleCount++;
    }
    else if (stage == inet::INITSTAGE_APPLICATION_LAYER) {
        omnetpp::cModule *host = inet::getContainingNode(this);
        meshMac = check_and_cast<MeshLoRaMac *>(host->getSubmodule("LoRaNic")->getSubmodule("mac"));
        if (meshMac->hasPar("batteryInitJ"))
            batteryInitJ = meshMac->par("batteryInitJ").doubleValueInUnit("J");

        //Open shared delivery CSV once per simulation run
        if (!summaryLogFile.empty() && !sharedDeliveryStream.is_open()) {
            sharedDeliveryPath = summaryLogFile;
            sharedDeliveryStream.open(summaryLogFile, std::ios::out | std::ios::trunc);
            if (sharedDeliveryStream.is_open()) {
                sharedDeliveryStream << "t_s,protocol,sink_id,origin_id,src_id,seq_id,hop_count,latency_s,rssi_dbm,snr_db\n";
            }
            else {
                EV_WARN << "BaseMeshRoutingApp could not open summaryLogFile '" << summaryLogFile << "'\n";
            }
        }

        //Schedule periodic data generation only on sensors (sinks only receive & announce beacons)
        if (!isSink() && dataInterval > 0.0) {
            dataTimer = new omnetpp::cMessage("dataTimer");
            double firstTx = (dataStartMax > dataStartMin) ? uniform(dataStartMin, dataStartMax) : dataStartMin;
            scheduleAt(firstTx, dataTimer);
        }

        //Optional per-node self-fail timer (used only when failTime >= 0 in NED/INI)
        if (failTime >= 0.0) {
            shutdownTimer = new omnetpp::cMessage("shutdownTimer");
            scheduleAt(failTime, shutdownTimer);
        }

        onProtocolInitialize();
    }
}

void BaseMeshRoutingApp::handleMessage(omnetpp::cMessage *msg){
    if (msg == shutdownTimer) {
        cancelAndDelete(shutdownTimer);
        shutdownTimer = nullptr;
        performShutdown("selfFailTime");
        return;
    }

    if (isDead) {
        delete msg;
        return;
    }

    if (msg == dataTimer) {
        //Check if battery depleted at MAC before originating new traffic
        if (meshMac != nullptr && meshMac->isNodeDead()) {
            performShutdown("energy");
            return;
        }
        sendOriginatedData(); //Implemented by subclass routing protocols
        scheduleAt(omnetpp::simTime() + dataInterval, dataTimer);
        return;
    }

    if (msg->isSelfMessage()) {
        if (!handleProtocolTimer(msg))
            delete msg;
        return;
    }

    //Incoming packet from MeshLoRaMac
    auto *pkt = check_and_cast<inet::Packet *>(msg);
    double rssiDbm = NAN;
    double snrDb = NAN;
    extractSignalMetrics(pkt, rssiDbm, snrDb);

    if (!std::isnan(rssiDbm)) {
        windowRssiSumDbm += rssiDbm;
        windowRssiCount++;
    }
    if (!std::isnan(snrDb)) {
        windowSnrSumDb += snrDb;
        windowSnrCount++;
    }

    const auto& hdr = pkt->peekAtFront<MeshPacket>();
    handleProtocolPacket(pkt, hdr.get(), rssiDbm, snrDb);
    delete pkt;
}

void BaseMeshRoutingApp::extractSignalMetrics(inet::Packet *pkt, double& rssiDbm, double& snrDb) const {
    rssiDbm = NAN;
    snrDb = NAN;
    if (auto pwr = pkt->findTag<inet::SignalPowerInd>()) {
        double mw = pwr->getPower().get() * 1000.0; //Convert W to mW
        if (mw > 0.0)
            rssiDbm = inet::math::mW2dBmW(mw);
    }
    if (auto snir = pkt->findTag<inet::SnirInd>()) {
        double lin = snir->getMinimumSnir();
        if (lin > 0.0)
            snrDb = 10.0 * std::log10(lin);
    }
}

void BaseMeshRoutingApp::updateNeighbor(int neighborId, int hopToSink, double rssiDbm, double snrDb,
    bool updateMetric, double metric, bool updateCH, bool isCH){

    if (neighborId < 0 || neighborId == nodeId)
        return;

    NeighborInfo& info = neighbors[neighborId];
    info.nodeId = neighborId;
    if (hopToSink >= 0)
        info.hopToSink = hopToSink;
    if (!std::isnan(rssiDbm))
        info.lastRssiDbm = rssiDbm;
    if (!std::isnan(snrDb))
        info.lastSnrDb = snrDb;
    if (updateMetric)
        info.metric = metric;
    if (updateCH)
        info.isCH = isCH;
    info.lastHeard = omnetpp::simTime();
    windowNeighborsHeard.insert(neighborId);
}

void BaseMeshRoutingApp::pruneStaleNeighbors(){
    if (neighborTimeout <= 0.0)
        return;
    omnetpp::simtime_t now = omnetpp::simTime();
    for (auto it = neighbors.begin(); it != neighbors.end(); ) {
        if ((now - it->second.lastHeard).dbl() > neighborTimeout)
            it = neighbors.erase(it);
        else
            ++it;
    }
}

bool BaseMeshRoutingApp::isNeighborFresh(int neighborId) const{
    auto it = neighbors.find(neighborId);
    if (it == neighbors.end())
        return false;
    if (neighborTimeout <= 0.0)
        return true;
    return (omnetpp::simTime() - it->second.lastHeard).dbl() <= neighborTimeout;
}

bool BaseMeshRoutingApp::markDataSeen(int originId, int seqId){
    std::pair<int, int> key(originId, seqId);
    if (!seenDataSet.insert(key).second)
        return false; //Duplicate packet

    seenDataQueue.push_back(key);
    while (seenCacheMaxSize > 0 && static_cast<int>(seenDataQueue.size()) > seenCacheMaxSize) {
        seenDataSet.erase(seenDataQueue.front());
        seenDataQueue.pop_front();
    }
    return true;
}

void BaseMeshRoutingApp::sendMeshPacket(
    const char *pktName, MeshMsgType type, int originId, int nextHopId, int destId, int seqId, int hopCount, int ttl,
    omnetpp::simtime_t creationTime, int senderHopToSink, double metric, bool isFinalCH){

    if (isDead)
        return;
    if (meshMac != nullptr && meshMac->isNodeDead()) {
        performShutdown("energy");
        return;
    }

    auto pkt = new inet::Packet(pktName);
    auto hdr = inet::makeShared<MeshPacket>();
    hdr->setChunkLength(inet::B(payloadBytes));
    hdr->setMsgType(type);
    hdr->setOriginNodeId(originId);
    hdr->setSrcNodeId(nodeId);
    hdr->setNextHopId(nextHopId);
    hdr->setDestNodeId(destId);
    hdr->setSeqId(seqId);
    hdr->setHopCount(hopCount);
    hdr->setTtl(ttl);
    hdr->setCreationTime(creationTime);
    hdr->setSenderHopToSink(senderHopToSink);
    hdr->setMetric(metric);
    hdr->setIsFinalCH(isFinalCH);
    pkt->insertAtFront(hdr);
    send(pkt, "lowerLayerOut");
}

void BaseMeshRoutingApp::recordSinkDelivery(int originId, int srcId, int seqId, int hopCount, double latencyS, double rssiDbm, double snrDb){
    pktsDeliveredAtSink++;
    windowPktsDelivered++;
    windowLatencySumS += latencyS;
    windowLatencyCount++;

    //Attribute delivery back to the originating sensor for causal per-node PDR & latency telemetry
    if (originId >= 0 && originId != nodeId) {
        if (omnetpp::cModule *host = getParentModule()) {
            if (omnetpp::cModule *net = host->getParentModule()) {
                if (omnetpp::cModule *origHost = net->getSubmodule("node", originId)) {
                    if (auto *origApp = dynamic_cast<BaseMeshRoutingApp *>(origHost->getSubmodule("app"))){
                        origApp->recordOriginDelivered(latencyS);
                    }
                }
            }
        }
    }

    if (sharedDeliveryStream.is_open()) {
        sharedDeliveryStream << std::fixed << std::setprecision(3) << omnetpp::simTime().dbl() << "," << getProtocolName() << ","
                             << nodeId << "," << originId << "," << srcId << "," << seqId << "," << hopCount << ","
                             << latencyS << "," << rssiDbm << "," << snrDb << "\n";
    }
}

void BaseMeshRoutingApp::performShutdown(const char *cause){
    if (isDead){
        return;
    }

    isDead = true;
    cancelAndDelete(dataTimer);
    dataTimer = nullptr;
    cancelAndDelete(shutdownTimer);
    shutdownTimer = nullptr;
    neighbors.clear();
    windowNeighborsHeard.clear();
    onProtocolShutdown();
    if (meshMac != nullptr){
        meshMac->shutdownMac();
    }
    EV_INFO << getProtocolName() << " node[" << nodeId << "] shut down (cause=" << (cause ? cause : "unknown") << ") at t=" 
            << omnetpp::simTime() << "s\n";
}

void BaseMeshRoutingApp::onExternalNodeFailure(const char *cause){
    Enter_Method("onExternalNodeFailure");
    performShutdown(cause);
}

int BaseMeshRoutingApp::getActiveNeighborCount(){
    pruneStaleNeighbors();
    return static_cast<int>(neighbors.size());
}

double BaseMeshRoutingApp::getWindowRssiMeanDbm() const {
    return (windowRssiCount > 0) ? (windowRssiSumDbm / windowRssiCount) : NAN;
}

double BaseMeshRoutingApp::getWindowSnrMeanDb() const {
    return (windowSnrCount > 0) ? (windowSnrSumDb / windowSnrCount) : NAN;
}

double BaseMeshRoutingApp::getWindowLatencyMeanS() const {
    return (windowLatencyCount > 0) ? (windowLatencySumS / windowLatencyCount) : NAN;
}

double BaseMeshRoutingApp::getWindowOriginLatencyMeanS() const {
    return (windowOriginLatencyCount > 0) ? (windowOriginLatencySumS / windowOriginLatencyCount) : NAN;
}

void BaseMeshRoutingApp::recordOriginDelivered(double latencyS) {
    Enter_Method_Silent();
    if (isDead){
        return;
    }
    windowOriginDelivered++;
    windowOriginLatencySumS += latencyS;
    windowOriginLatencyCount++;
}

void BaseMeshRoutingApp::resetWindowStats(){
    windowNeighborsHeard.clear();
    windowPktsOriginated = 0;
    windowPktsFwd = 0;
    windowPktsDelivered = 0;
    windowOriginNoRouteDrop = 0;
    windowFwdNoRouteDrop = 0;
    windowOriginDelivered = 0;
    windowOriginLatencySumS = 0.0;
    windowOriginLatencyCount = 0;
    windowRssiSumDbm = 0.0;
    windowRssiCount = 0;
    windowSnrSumDb = 0.0;
    windowSnrCount = 0;
    windowLatencySumS = 0.0;
    windowLatencyCount = 0;
}

void BaseMeshRoutingApp::finish(){
    cancelAndDelete(dataTimer);
    dataTimer = nullptr;
    cancelAndDelete(shutdownTimer);
    shutdownTimer = nullptr;
    onProtocolShutdown();

    recordScalar("pktsOriginated", pktsOriginated);
    recordScalar("pktsForwarded", pktsForwarded);
    recordScalar("pktsDeliveredAtSink", pktsDeliveredAtSink);
    recordScalar("pktsNoRouteDrop", pktsNoRouteDrop);
    recordScalar("finalHopToSink", getHopToSink());
    recordScalar("finalParentId", getParentId());
    recordScalar("finalNeighborCount", getActiveNeighborCount());
    recordProtocolScalars();

    activeModuleCount--;
    if (activeModuleCount <= 0 && sharedDeliveryStream.is_open()) {
        sharedDeliveryStream.close();
        sharedDeliveryPath.clear();
        activeModuleCount = 0;
    }
}

}
