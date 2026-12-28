#include "TreeRoutingApp.h"
#include <algorithm>

namespace wildfire {

Define_Module(TreeRoutingApp);

TreeRoutingApp::~TreeRoutingApp(){
    cancelAndDelete(beaconTimer);
}

void TreeRoutingApp::onProtocolInitialize(){
    beaconInterval = par("beaconInterval").doubleValueInUnit("s");
    beaconJitter = par("beaconJitter").doubleValueInUnit("s");
    minParentRssiDbm = par("minParentRssiDbm").doubleValue();
    hysteresisRssiDb = par("hysteresisRssiDb").doubleValue();

    parentId = -1;
    hopToSink = isSink() ? 0 : -1;
    beaconsSent = 0;
    parentChanges = 0;

    beaconTimer = new omnetpp::cMessage("treeBeaconTimer");
    if (isSink()){
        scheduleNextBeacon(uniform(1.0, 3.0));
    }
}

void TreeRoutingApp::scheduleNextBeacon(double delayS){
    if (isDead || beaconTimer == nullptr){
        return;
    }
    omnetpp::simtime_t target = omnetpp::simTime() + std::max(0.5, delayS);
    if (beaconTimer->isScheduled()) {
        if (beaconTimer->getArrivalTime() <= target){
            return;
        }
        cancelEvent(beaconTimer);
    }
    scheduleAt(target, beaconTimer);
}

void TreeRoutingApp::sendBeacon(){
    if (isDead || hopToSink < 0){
        return;
    }
    sendMeshPacket("MeshBeacon", MESH_BEACON, nodeId, -1, -1, 0, 0, 1, omnetpp::simTime(), hopToSink);
    beaconsSent++;
}

void TreeRoutingApp::recomputeParent(){
    if (isSink()){
        return;
    }

    pruneStaleNeighbors();

    int oldParent = parentId;
    int oldHop = hopToSink;

    int bestId = -1;
    int bestHop = -1;
    bool bestStrong = false;
    double bestRssi = -1e9;

    //Pick lowest hop-to-sink neighbor; prefer links >= minParentRssiDbm, tie-break by highest RSSI
    for (const auto& kv : neighbors) {
        const NeighborInfo& nb = kv.second;
        if (nb.hopToSink < 0){
            continue;
        }

        int candHop = nb.hopToSink + 1;
        bool candStrong = (nb.lastRssiDbm >= minParentRssiDbm);

        bool better = false;
        if (bestId < 0) {
            better = true;
        }
        else if (candHop != bestHop) {
            better = (candHop < bestHop);
        }
        else if (candStrong != bestStrong) {
            better = candStrong;
        }
        else if (nb.lastRssiDbm > bestRssi) {
            better = true;
        }

        if (better) {
            bestId = nb.nodeId;
            bestHop = candHop;
            bestStrong = candStrong;
            bestRssi = nb.lastRssiDbm;
        }
    }

    //Hysteresis: keep current valid parent if same hop count and RSSI gain is marginal
    if (oldParent >= 0 && bestId != oldParent && bestId >= 0) {
        auto it = neighbors.find(oldParent);
        if (it != neighbors.end() && it->second.hopToSink >= 0) {
            int curHop = it->second.hopToSink + 1;
            double curRssi = it->second.lastRssiDbm;
            if (curHop == bestHop && (bestRssi - curRssi) < hysteresisRssiDb) {
                bestId = oldParent;
                bestHop = curHop;
            }
        }
    }

    parentId = bestId;
    hopToSink = bestHop;

    if (oldParent != parentId && parentId >= 0)
        parentChanges++;

    //Fast initial convergence when discovering a sink route or improving hop count
    if (parentId >= 0 && (oldHop < 0 || hopToSink < oldHop)){
        scheduleNextBeacon(uniform(1.0, 6.0));
    }
}

bool TreeRoutingApp::handleProtocolTimer(omnetpp::cMessage *msg){
    if (msg == beaconTimer) {
        if (!isSink())
            recomputeParent();
        if (hopToSink >= 0) {
            sendBeacon();
            double next = std::max(10.0, beaconInterval + uniform(-beaconJitter, beaconJitter));
            scheduleNextBeacon(next);
        }
        return true;
    }
    return false;
}

void TreeRoutingApp::sendOriginatedData(){
    if (isDead || isSink()){
        return;
    }

    recomputeParent();
    if (parentId < 0) {
        pktsNoRouteDrop++;
        windowOriginNoRouteDrop++;
        return;
    }

    seqCounter++;
    markDataSeen(nodeId, seqCounter);
    pktsOriginated++;
    windowPktsOriginated++;

    //Unicast directly to chosen parent (without making broadcast duplicate storm)
    sendMeshPacket("MeshData", MESH_DATA, nodeId, parentId, -1, seqCounter, 0, maxHops, omnetpp::simTime(), hopToSink);
}

void TreeRoutingApp::handleProtocolPacket(inet::Packet *pkt, const MeshPacket *hdr, double rssiDbm, double snrDb){
    int originId = hdr->getOriginNodeId();
    int srcId = hdr->getSrcNodeId();
    int senderHop = hdr->getSenderHopToSink();
    int msgType = hdr->getMsgType();

    updateNeighbor(srcId, senderHop, rssiDbm, snrDb);

    if (msgType == MESH_BEACON) {
        if (!isSink()){
            recomputeParent();
        }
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

    //Ensure parent is still fresh; self-heal immediately if missing or expired
    if (parentId < 0 || !isNeighborFresh(parentId)){
        recomputeParent();
    }

    if (nextTtl <= 0 || parentId < 0 || parentId == srcId) {
        pktsNoRouteDrop++;
        windowFwdNoRouteDrop++;
        return;
    }

    pktsForwarded++;
    windowPktsFwd++;
    sendMeshPacket("MeshFwd", MESH_DATA, originId, parentId, -1, seqId, nextHopCount, nextTtl, hdr->getCreationTime(), hopToSink);
}

void TreeRoutingApp::onProtocolShutdown(){
    cancelAndDelete(beaconTimer);
    beaconTimer = nullptr;
}

void TreeRoutingApp::recordProtocolScalars(){
    recordScalar("beaconsSent", beaconsSent);
    recordScalar("parentChanges", parentChanges);
}

}