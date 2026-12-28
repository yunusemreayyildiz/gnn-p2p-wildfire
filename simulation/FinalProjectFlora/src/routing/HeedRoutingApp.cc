#include "HeedRoutingApp.h"
#include <algorithm>

namespace wildfire {

Define_Module(HeedRoutingApp);

HeedRoutingApp::~HeedRoutingApp(){
    cancelAndDelete(beaconTimer);
    cancelAndDelete(clusterRoundTimer);
    cancelAndDelete(chElectTimer);
}

void HeedRoutingApp::onProtocolInitialize(){
    beaconInterval = par("beaconInterval").doubleValueInUnit("s");
    beaconJitter = par("beaconJitter").doubleValueInUnit("s");
    clusterRoundInterval = par("clusterRoundInterval").doubleValueInUnit("s");
    chContentionWindow = par("chContentionWindow").doubleValueInUnit("s");
    firstClusterRound = par("firstClusterRound").doubleValueInUnit("s");
    energyWeight = par("energyWeight").doubleValue();
    linkWeight = par("linkWeight").doubleValue();

    hopToSink = isSink() ? 0 : -1;
    isClusterHead = false;
    heardBetterCH = false;
    clusterHeadId = -1;
    chNextHopId = -1;
    joinedThisRoundCH = -1;
    myMetric = 0.0;

    beaconsSent = 0;
    chElections = 0;
    clusterJoins = 0;
    joinsReceived = 0;
    parentChanges = 0;

    beaconTimer = new omnetpp::cMessage("heedBeaconTimer");
    if (isSink()) {
        scheduleNextBeacon(uniform(1.0, 3.0));
    }
    else {
        clusterRoundTimer = new omnetpp::cMessage("heedClusterRoundTimer");
        chElectTimer = new omnetpp::cMessage("heedChElectTimer");
        scheduleAt(firstClusterRound + uniform(0.0, 3.0), clusterRoundTimer);
    }
}

void HeedRoutingApp::scheduleNextBeacon(double delayS){
    if (isDead || beaconTimer == nullptr){
        return;
    }
    omnetpp::simtime_t target = omnetpp::simTime() + std::max(0.5, delayS);
    if (beaconTimer->isScheduled()) {
        if (beaconTimer->getArrivalTime() <= target)
            return;
        cancelEvent(beaconTimer);
    }
    scheduleAt(target, beaconTimer);
}

void HeedRoutingApp::sendBeacon(){
    if (isDead || hopToSink < 0){
        return;
    }
    sendMeshPacket("MeshBeacon", MESH_BEACON, nodeId, -1, -1, 0, 0, 1, omnetpp::simTime(), hopToSink, myMetric, isClusterHead);
    beaconsSent++;
}

void HeedRoutingApp::updateHopGradient(){
    if (isSink()){
        return;
    }

    pruneStaleNeighbors();
    int oldHop = hopToSink;
    int bestHop = -1;

    for (const auto& kv : neighbors) {
        const NeighborInfo& nb = kv.second;
        if (nb.hopToSink < 0){
            continue;
        }
        int candHop = nb.hopToSink + 1;
        if (bestHop < 0 || candHop < bestHop)
            bestHop = candHop;
    }

    hopToSink = bestHop;
    if (hopToSink >= 0 && (oldHop < 0 || hopToSink < oldHop)){
        scheduleNextBeacon(uniform(1.0, 6.0));
    }
}

double HeedRoutingApp::computeChMetric() const {
    double battRatio = 0.0;
    if (meshMac != nullptr && batteryInitJ > 0.0){
        battRatio = std::clamp(meshMac->getBatteryJ() / batteryInitJ, 0.0, 1.0);
    }

    //Normalize average heard neighbor RSSI from [-130, -100] dBm to [0, 1]
    double linkScore = 0.0;
    if (!neighbors.empty()) {
        double sum = 0.0;
        for (const auto& kv : neighbors){
            sum += kv.second.lastRssiDbm;
        }
        double avgRssi = sum / neighbors.size();
        linkScore = std::clamp((avgRssi + 130.0) / 30.0, 0.0, 1.0);
    }

    return std::clamp(energyWeight * battRatio + linkWeight * linkScore, 0.0, 1.0);
}

void HeedRoutingApp::startClusterRound(){
    if (isDead || isSink()){
        return;
    }

    pruneStaleNeighbors();
    //Clear CH flags from the previous round before running fresh leader election
    for (auto& kv : neighbors){
        kv.second.isCH = false;
    }

    isClusterHead = false;
    heardBetterCH = false;
    clusterHeadId = -1;
    chNextHopId = -1;
    joinedThisRoundCH = -1;

    //Compute composite battery + link score; higher-score nodes advertise earlier
    myMetric = computeChMetric();
    double delay = (1.0 - myMetric) * chContentionWindow + uniform(0.0, 2.0);
    if (chElectTimer->isScheduled()){
        cancelEvent(chElectTimer);
    }
    scheduleAt(omnetpp::simTime() + delay, chElectTimer);

    //Schedule next re-clustering round
    scheduleAt(omnetpp::simTime() + clusterRoundInterval, clusterRoundTimer);
}

int HeedRoutingApp::selectBestClusterHead(){
    pruneStaleNeighbors();
    int bestCH = -1;
    int bestHop = 1000000;
    double bestScore = -1e9;

    for (const auto& kv : neighbors) {
        const NeighborInfo& nb = kv.second;
        if (!nb.isCH || nb.hopToSink < 0){
            continue;
        }
        double score = nb.lastRssiDbm + 10.0 * nb.metric;
        if (nb.hopToSink < bestHop || (nb.hopToSink == bestHop && score > bestScore)) {
            bestCH = nb.nodeId;
            bestHop = nb.hopToSink;
            bestScore = score;
        }
    }
    return bestCH;
}

int HeedRoutingApp::selectChNextHop(){
    pruneStaleNeighbors();
    int oldNext = chNextHopId;
    int bestId = -1;
    int bestTier = 99; //0 = direct sink, 1 = lower-hop CH, 2 = lower-hop sensor fallback
    int bestHop = 1000000;
    double bestRssi = -1e9;

    for (const auto& kv : neighbors) {
        const NeighborInfo& nb = kv.second;
        if (nb.hopToSink < 0){
            continue;
        }
        if (hopToSink >= 0 && nb.hopToSink >= hopToSink){
            continue; //Enforce strict progress toward sink (prevents loops)
        }

        int tier = 2;
        if (nb.hopToSink == 0){
            tier = 0; //Direct sink neighbor always wins
        }
        else if (nb.isCH){
            tier = 1; //Prefer inter-cluster CH relay over regular sensor
        }

        bool better = false;
        if (bestId < 0){
            better = true;
        }
        else if (tier != bestTier){
            better = (tier < bestTier);
        }
        else if (nb.hopToSink != bestHop){
            better = (nb.hopToSink < bestHop);
        }
        else if (nb.lastRssiDbm > bestRssi){
            better = true;
        }

        if (better) {
            bestId = nb.nodeId;
            bestTier = tier;
            bestHop = nb.hopToSink;
            bestRssi = nb.lastRssiDbm;
        }
    }

    chNextHopId = bestId;
    if (oldNext != chNextHopId && chNextHopId >= 0){
        parentChanges++;
    }
    return chNextHopId;
}

bool HeedRoutingApp::handleProtocolTimer(omnetpp::cMessage *msg){
    if (msg == beaconTimer) {
        if (!isSink()){
            updateHopGradient();
        }
        if (hopToSink >= 0) {
            sendBeacon();
            double next = std::max(10.0, beaconInterval + uniform(-beaconJitter, beaconJitter));
            scheduleNextBeacon(next);
        }
        return true;
    }

    if (msg == clusterRoundTimer) {
        startClusterRound();
        return true;
    }

    if (msg == chElectTimer) {
        if (!heardBetterCH && hopToSink >= 0) {
            //Self-elect as final Cluster Head and broadcast advertisement
            isClusterHead = true;
            clusterHeadId = nodeId;
            chElections++;
            selectChNextHop();
            sendMeshPacket("MeshChAdv", MESH_CLUSTER_ADV, nodeId, -1, -1, 0, 0, 1, omnetpp::simTime(), hopToSink, myMetric, true);
        }
        return true;
    }

    return false;
}

int HeedRoutingApp::getParentId() const {
    if (isSink()){
        return -1;
    }
    if (isClusterHead){
        return chNextHopId;
    }
    return clusterHeadId;
}

void HeedRoutingApp::sendOriginatedData(){
    if (isDead || isSink()){
        return;
    }

    int nextHop = -1;
    if (isClusterHead) {
        nextHop = selectChNextHop();
    }
    else {
        //Member sends unicast to its Cluster Head; falls back if CH died mid-round
        if (clusterHeadId >= 0 && clusterHeadId != nodeId && isNeighborFresh(clusterHeadId)) {
            nextHop = clusterHeadId;
        }
        else {
            int altCH = selectBestClusterHead();
            if (altCH >= 0) {
                if (clusterHeadId != altCH)
                    parentChanges++;
                clusterHeadId = altCH;
                nextHop = altCH;
            }
            else {
                nextHop = selectChNextHop();
            }
        }
    }

    if (nextHop < 0) {
        pktsNoRouteDrop++;
        windowOriginNoRouteDrop++;
        return;
    }

    seqCounter++;
    markDataSeen(nodeId, seqCounter);
    pktsOriginated++;
    windowPktsOriginated++;

    sendMeshPacket("MeshData", MESH_DATA, nodeId, nextHop, -1, seqCounter, 0, maxHops, omnetpp::simTime(), 
                    hopToSink, myMetric, isClusterHead);
}

void HeedRoutingApp::handleProtocolPacket(inet::Packet *pkt, const MeshPacket *hdr, double rssiDbm, double snrDb){
    int originId = hdr->getOriginNodeId();
    int srcId = hdr->getSrcNodeId();
    int senderHop = hdr->getSenderHopToSink();
    int msgType = hdr->getMsgType();

    updateNeighbor(srcId, senderHop, rssiDbm, snrDb,
                    (msgType == MESH_CLUSTER_ADV || msgType == MESH_BEACON), hdr->getMetric(),
                    (msgType == MESH_CLUSTER_ADV), hdr->isFinalCH());

    if (msgType == MESH_BEACON) {
        if (!isSink()){
            updateHopGradient();
        }
        return;
    }

    if (msgType == MESH_CLUSTER_ADV && hdr->isFinalCH()) {
        if (!isSink() && !isClusterHead) {
            heardBetterCH = true;
            if (chElectTimer != nullptr && chElectTimer->isScheduled()){
                cancelEvent(chElectTimer);
            }

            int bestCH = selectBestClusterHead();
            if (bestCH >= 0) {
                if (clusterHeadId != bestCH){
                    parentChanges++;
                }
                clusterHeadId = bestCH;
                if (joinedThisRoundCH != bestCH) {
                    joinedThisRoundCH = bestCH;
                    clusterJoins++;
                    sendMeshPacket("MeshChJoin", MESH_CLUSTER_JOIN, nodeId, bestCH, bestCH,
                                   0, 0, 1, omnetpp::simTime(), hopToSink, myMetric, false);
                }
            }
        }
        return;
    }

    if (msgType == MESH_CLUSTER_JOIN) {
        joinsReceived++;
        return;
    }

    if (msgType != MESH_DATA){
        return;
    }

    int seqId = hdr->getSeqId();
    if (!markDataSeen(originId, seqId)){
        return;
    }

    int nextHopCount = hdr->getHopCount() + 1;
    int nextTtl = hdr->getTtl() - 1;

    if (isSink()) {
        double latencyS = (omnetpp::simTime() - hdr->getCreationTime()).dbl();
        recordSinkDelivery(originId, srcId, seqId, nextHopCount, latencyS, rssiDbm, snrDb);
        return;
    }

    //CHs relay multi-hop toward sink; non-CH nodes that receive a fallback unicast also advance toward sink
    int nextHop = selectChNextHop();
    if (nextTtl <= 0 || nextHop < 0 || nextHop == srcId) {
        pktsNoRouteDrop++;
        windowFwdNoRouteDrop++;
        return;
    }

    pktsForwarded++;
    windowPktsFwd++;
    sendMeshPacket("MeshFwd", MESH_DATA, originId, nextHop, -1, seqId, nextHopCount, nextTtl, hdr->getCreationTime(), 
                    hopToSink, myMetric, isClusterHead);
}

void HeedRoutingApp::onProtocolShutdown(){
    cancelAndDelete(beaconTimer);
    beaconTimer = nullptr;
    cancelAndDelete(clusterRoundTimer);
    clusterRoundTimer = nullptr;
    cancelAndDelete(chElectTimer);
    chElectTimer = nullptr;
}

void HeedRoutingApp::recordProtocolScalars(){
    recordScalar("beaconsSent", beaconsSent);
    recordScalar("chElections", chElections);
    recordScalar("clusterJoins", clusterJoins);
    recordScalar("joinsReceived", joinsReceived);
    recordScalar("parentChanges", parentChanges);
    recordScalar("finalIsCH", isClusterHead ? 1 : 0);
}

}
