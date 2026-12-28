#include "FloodingRoutingApp.h"
#include <algorithm>

namespace wildfire {

Define_Module(FloodingRoutingApp);

FloodingRoutingApp::~FloodingRoutingApp(){
    cancelAndDelete(beaconTimer);
}

void FloodingRoutingApp::onProtocolInitialize(){
    rebroadcastProb = par("rebroadcastProb").doubleValue();
    beaconInterval = par("beaconInterval").doubleValueInUnit("s");
    beaconJitter = par("beaconJitter").doubleValueInUnit("s");
    beaconsSent = 0;

    hopToSink = isSink() ? 0 : -1;
    beaconTimer = new omnetpp::cMessage("floodBeaconTimer");

    //Sink kicks off lightweight gradient beacons strictly for hop_to_sink telemetry
    if (isSink()){
        scheduleNextBeacon(uniform(1.0, 3.0));
    }
}

void FloodingRoutingApp::scheduleNextBeacon(double delayS){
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

void FloodingRoutingApp::sendBeacon(){
    if (isDead || hopToSink < 0){
        return;
    }
    sendMeshPacket("MeshBeacon", MESH_BEACON, nodeId, -1, -1, 0, 0, 1, omnetpp::simTime(), hopToSink);
    beaconsSent++;
}

void FloodingRoutingApp::updateHopGradient(){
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
        if (bestHop < 0 || candHop < bestHop){
            bestHop = candHop;
        }
    }

    hopToSink = bestHop;
    //Fast initial propagation so hop_to_sink populates before data starts
    if (hopToSink >= 0 && (oldHop < 0 || hopToSink < oldHop)){
        scheduleNextBeacon(uniform(1.0, 6.0));
    }
}

bool FloodingRoutingApp::handleProtocolTimer(omnetpp::cMessage *msg){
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
    return false;
}

void FloodingRoutingApp::sendOriginatedData(){
    if (isDead || isSink()){
        return;
    }

    updateHopGradient();
    seqCounter++;
    markDataSeen(nodeId, seqCounter);
    pktsOriginated++;
    windowPktsOriginated++;

    //Broadcast flood packet (nextHopId = -1, destNodeId = -1 for any sink)
    sendMeshPacket("MeshData", MESH_DATA, nodeId, -1, -1, seqCounter, 0, maxHops, omnetpp::simTime(), hopToSink);
}

void FloodingRoutingApp::handleProtocolPacket(inet::Packet *pkt, const MeshPacket *hdr, double rssiDbm, double snrDb){
    int originId = hdr->getOriginNodeId();
    int srcId = hdr->getSrcNodeId();
    int senderHop = hdr->getSenderHopToSink();
    int msgType = hdr->getMsgType();

    updateNeighbor(srcId, senderHop, rssiDbm, snrDb);

    if (msgType == MESH_BEACON) {
        if (!isSink()){
            updateHopGradient();
        }
        return;
    }

    if (msgType != MESH_DATA){
        return;
    }

    int seqId = hdr->getSeqId();
    if (!markDataSeen(originId, seqId)){
        return; //Drop duplicate flood copy
    }

    int nextHopCount = hdr->getHopCount() + 1;
    int nextTtl = hdr->getTtl() - 1;

    if (isSink()) {
        double latencyS = (omnetpp::simTime() - hdr->getCreationTime()).dbl();
        recordSinkDelivery(originId, srcId, seqId, nextHopCount, latencyS, rssiDbm, snrDb);
        return;
    }

    //Track TTL-expired drops explicitly
    if (nextTtl <= 0) {
        pktsNoRouteDrop++;
        windowFwdNoRouteDrop++;
        return;
    }

    //Controlled probabilistic rebroadcast bounded by TTL
    if (uniform(0.0, 1.0) <= rebroadcastProb) {
        pktsForwarded++;
        windowPktsFwd++;
        sendMeshPacket("MeshFwd", MESH_DATA, originId, -1, -1, seqId, nextHopCount, nextTtl, hdr->getCreationTime(), hopToSink);
    }
}

void FloodingRoutingApp::onProtocolShutdown(){
    cancelAndDelete(beaconTimer);
    beaconTimer = nullptr;
}

void FloodingRoutingApp::recordProtocolScalars(){
    recordScalar("beaconsSent", beaconsSent);
}

}
