#include "TelemetryCollector.h"

#include <algorithm>
#include <cmath>
#include <iomanip>

namespace wildfire {

Define_Module(TelemetryCollector);

TelemetryCollector::~TelemetryCollector(){
    cancelAndDelete(sampleTimer);
    sampleTimer = nullptr;
    if (csvStream.is_open()){
        csvStream.close();
    }
}

void TelemetryCollector::initialize(int stage){
    cSimpleModule::initialize(stage);

    if (stage == inet::INITSTAGE_LOCAL) {
        windowS = par("windowS").doubleValueInUnit("s");
        outputFile = par("outputFile").stdstringValue();
        enabled = par("enabled").boolValue();
        windowsExported = 0;
        rowsExported = 0;
        nodeMacs.clear();
        nodeApps.clear();
    }
    else if (stage == inet::INITSTAGE_APPLICATION_LAYER) {
        if (!enabled || outputFile.empty() || windowS <= 0.0){
            return;
        }

        omnetpp::cModule *net = getParentModule();
        numNodes = net->par("numNodes").intValue();
        nodeMacs.assign(numNodes, nullptr);
        nodeApps.assign(numNodes, nullptr);

        //Cache pointers to each node's MAC and routing app (dynamic_cast keeps SmokeTestApp safe)
        for (int i = 0; i < numNodes; i++) {
            omnetpp::cModule *nodeMod = net->getSubmodule("node", i);
            if (nodeMod == nullptr){
                continue;
            }
            omnetpp::cModule *nicMod = nodeMod->getSubmodule("LoRaNic");
            if (nicMod != nullptr) {
                omnetpp::cModule *macMod = nicMod->getSubmodule("mac");
                if (macMod != nullptr){
                    nodeMacs[i] = check_and_cast<MeshLoRaMac *>(macMod);
                }
            }
            nodeApps[i] = dynamic_cast<BaseMeshRoutingApp *>(nodeMod->getSubmodule("app"));
        }

        //Open staging CSV file and write header matching network_telemetry fields
        csvStream.open(outputFile, std::ios::out | std::ios::trunc);
        if (!csvStream.is_open()){
            throw omnetpp::cRuntimeError("TelemetryCollector cannot open outputFile '%s'", outputFile.c_str());
        }

        csvStream << "t,node_id,window_s,is_alive,battery_j,tx_energy_j,parent_id,hop_to_sink,"
                  << "n_neighbors,rssi_mean_dbm,snr_mean_db,pdr_window,pkts_tx,pkts_rx,"
                  << "pkts_fwd,pkts_drop,queue_len,latency_mean_s\n";

        //Schedule with lower urgency (priority 10) so FireController failures at exact multiples
        //of windowS run first and telemetry never reports a failed node as alive.
        sampleTimer = new omnetpp::cMessage("telemetrySampleTimer");
        sampleTimer->setSchedulingPriority(10);
        scheduleAt(windowS, sampleTimer);
    }
}

void TelemetryCollector::handleMessage(omnetpp::cMessage *msg){
    if (msg == sampleTimer) {
        collectWindowSample();
        scheduleAt(omnetpp::simTime() + windowS, sampleTimer);
        return;
    }
    delete msg;
}

void TelemetryCollector::writeNullableDouble(double val, int precision){
    if (!std::isnan(val) && std::isfinite(val)){
        csvStream << std::fixed << std::setprecision(precision) << val;
    }
}

void TelemetryCollector::collectWindowSample(){
    double tNow = omnetpp::simTime().dbl();

    for (int i = 0; i < numNodes; i++) {
        MeshLoRaMac *mac = nodeMacs[i];
        BaseMeshRoutingApp *app = nodeApps[i];

        //Read MAC-level state and window counters
        bool isAlive = (mac != nullptr) ? !mac->isNodeDead() : false;
        double batteryJ = (mac != nullptr) ? mac->getBatteryJ() : 0.0;
        double txEnergyJ = (mac != nullptr) ? mac->getTxEnergyWindowJ() : 0.0;
        long pktsTx = (mac != nullptr) ? mac->getPktsTxWindow() : 0;
        long pktsRx = (mac != nullptr) ? mac->getPktsRxWindow() : 0;
        long pktsFwd = (mac != nullptr) ? mac->getPktsFwdWindow() : 0;
        long pktsDrop = ((mac != nullptr) ? mac->getPktsDropWindow() : 0) + ((app != nullptr) ? app->getWindowPktsNoRouteDrop() : 0);
        int queueLen = (isAlive && mac != nullptr) ? mac->getQueueLen() : 0;

        //Read routing-level topology, signal quality, PDR and latency metrics
        int parentId = -1;
        int hopToSink = -1;
        int nNeighbors = 0;
        double rssiMean = NAN;
        double snrMean = NAN;
        double pdrWindow = NAN;
        double latencyMean = NAN;

        if (isAlive && app != nullptr) {
            parentId = app->getParentId();
            if (parentId == i || parentId < 0 || parentId >= numNodes){
                parentId = -1;
            }

            hopToSink = app->getHopToSink();
            if (hopToSink < 0){
                hopToSink = -1;
            }

            nNeighbors = app->getWindowNeighborCount();
            rssiMean = app->getWindowRssiMeanDbm();
            snrMean = app->getWindowSnrMeanDb();

            if (app->isSinkRole()) {
                pdrWindow = NAN;
                latencyMean = app->getWindowLatencyMeanS();
            }
            else {
                long sent = app->getWindowPktsOriginated() + app->getWindowOriginNoRouteDrop();
                long deliv = app->getWindowOriginDelivered();
                if (sent > 0){
                    pdrWindow = std::min(1.0, static_cast<double>(deliv) / static_cast<double>(sent));
                }
                else if (deliv > 0){
                    pdrWindow = 1.0;
                }
                latencyMean = app->getWindowOriginLatencyMeanS();
            }
        }

        //Emit one row per node (empty cell encodes null for nullable fields)
        csvStream << std::fixed << std::setprecision(6) << tNow << "," << i << "," << std::fixed << std::setprecision(2) << windowS << ","
                  << (isAlive ? 1 : 0) << "," << std::fixed << std::setprecision(4) << batteryJ << ","
                  << std::fixed << std::setprecision(4) << txEnergyJ << ",";
        if (parentId >= 0){
            csvStream << parentId;
        }
        csvStream << ",";
        if (hopToSink >= 0){
            csvStream << hopToSink;
        }
        csvStream << "," << nNeighbors << ",";
        writeNullableDouble(rssiMean, 4);
        csvStream << ",";
        writeNullableDouble(snrMean, 4);
        csvStream << ",";
        writeNullableDouble(pdrWindow, 4);
        csvStream << "," << pktsTx << "," << pktsRx << "," << pktsFwd << "," << pktsDrop << "," << queueLen << ",";
        writeNullableDouble(latencyMean, 4);
        csvStream << "\n";

        //Reset window accumulators so the next row measures only the next interval
        if (mac != nullptr){
            mac->resetWindowCounters();
        }
        if (app != nullptr){
            app->resetWindowStats();
        }

        rowsExported++;
    }

    windowsExported++;
}

void TelemetryCollector::finish(){
    cancelAndDelete(sampleTimer);
    sampleTimer = nullptr;

    if (csvStream.is_open()) {
        csvStream.flush();
        csvStream.close();
    }

    recordScalar("windowsExported", windowsExported);
    recordScalar("rowsExported", rowsExported);
}

}
