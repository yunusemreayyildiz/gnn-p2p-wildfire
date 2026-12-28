#ifndef WILDFIRE_ROUTING_BASEMESHROUTINGAPP_H_
#define WILDFIRE_ROUTING_BASEMESHROUTINGAPP_H_

#include <deque>
#include <fstream>
#include <map>
#include <set>
#include <string>
#include <utility>
#include <omnetpp.h>
#include "inet/common/InitStages.h"
#include "inet/common/packet/Packet.h"
#include "../mac/MeshLoRaMac.h"
#include "../packets/MeshPacket_m.h"
#include "IMeshLifecycle.h"

// --- Shared Base Class for Mesh Routing Protocols ---
// * Implements common timers (data generation, optional self-shutdown), neighbor table, bounded duplicate cache,
// *   signal-quality extraction and sink delivery CSV logging.
// * Exposes uniform telemetry getters for TelemetryCollector.

namespace wildfire {

struct NeighborInfo {
    int nodeId = -1;
    int hopToSink = -1; //How many hops away from the sink (-1 if unknown)
    double lastRssiDbm = -140.0; //Signal strength (dBm) measured on the last packet received from that neighbor
    double lastSnrDb = -20.0; //Signal to noise ratio (dB) measured on the last packet received from that neighbor
    double metric = 0.0;
    bool isCH = false; //Is neighbor node cluster head?
    omnetpp::simtime_t lastHeard = SIMTIME_ZERO; //To detect dead or out of range neighbors by measuring the time of last received packet
};

class BaseMeshRoutingApp : public omnetpp::cSimpleModule, public IMeshLifecycle
{
  protected:
    //Shared NED/INI parameters
    int nodeId = -1;
    std::string role;
    double failTime = -1.0;
    double dataInterval = 1200.0;
    double dataStartMin = 60.0;
    double dataStartMax = 360.0;
    int maxHops = 20;
    int payloadBytes = 16;
    double neighborTimeout = 750.0;
    int seenCacheMaxSize = 2000;
    std::string summaryLogFile;

    //Module references & runtime state
    MeshLoRaMac *meshMac = nullptr;
    double batteryInitJ = 2000.0;
    bool isDead = false;
    int seqCounter = 0;

    //Timers
    omnetpp::cMessage *dataTimer = nullptr;
    omnetpp::cMessage *shutdownTimer = nullptr;

    //Neighbor table & bounded duplicate cache (originNodeId, seqId)
    std::map<int, NeighborInfo> neighbors;
    std::set<std::pair<int, int>> seenDataSet;
    std::deque<std::pair<int, int>> seenDataQueue;

    //Cumulative counters (recorded as OMNeT++ scalars in finish())
    long pktsOriginated = 0;
    long pktsForwarded = 0;
    long pktsDeliveredAtSink = 0;
    long pktsNoRouteDrop = 0;

    //Windowed telemetry accumulators (for TelemetryCollector)
    std::set<int> windowNeighborsHeard;
    long windowPktsOriginated = 0;
    long windowPktsFwd = 0;
    long windowPktsDelivered = 0;
    long windowOriginNoRouteDrop = 0;
    long windowFwdNoRouteDrop = 0;
    long windowOriginDelivered = 0;
    double windowOriginLatencySumS = 0.0;
    long windowOriginLatencyCount = 0;
    double windowRssiSumDbm = 0.0;
    long windowRssiCount = 0;
    double windowSnrSumDb = 0.0;
    long windowSnrCount = 0;
    double windowLatencySumS = 0.0;
    long windowLatencyCount = 0;

    //Shared sink-delivery CSV file across all nodes in a run (opened once, closed in finish())
    static std::ofstream sharedDeliveryStream;
    static std::string sharedDeliveryPath;
    static int activeModuleCount;

  protected:
    virtual int numInitStages() const override { return inet::NUM_INIT_STAGES; }
    virtual void initialize(int stage) override;
    virtual void handleMessage(omnetpp::cMessage *msg) override;
    virtual void finish() override;

    //Convenience role check
    bool isSink() const { return role == "sink"; }

    //Protocol-specific hooks implemented by Flooding / Tree / HEED subclasses
    virtual void onProtocolInitialize() {}
    virtual bool handleProtocolTimer(omnetpp::cMessage *msg) { return false; }
    virtual void handleProtocolPacket(inet::Packet *pkt, const MeshPacket *hdr, double rssiDbm, double snrDb) = 0;
    virtual void sendOriginatedData() = 0;
    virtual void onProtocolShutdown() {}
    virtual void recordProtocolScalars() {}

    //Shared packet/neighbor/logging helpers
    void extractSignalMetrics(inet::Packet *pkt, double& rssiDbm, double& snrDb) const;
    void updateNeighbor(int neighborId, int hopToSink, double rssiDbm, double snrDb, bool updateMetric = false, double metric = 0.0,
                        bool updateCH = false, bool isCH = false);
    void pruneStaleNeighbors();
    bool isNeighborFresh(int neighborId) const;
    bool markDataSeen(int originId, int seqId);
    void sendMeshPacket(const char *pktName, MeshMsgType type, int originId, int nextHopId, int destId, int seqId, int hopCount, 
                        int ttl, omnetpp::simtime_t creationTime, int senderHopToSink, double metric = 0.0, bool isFinalCH = false);
    void recordSinkDelivery(int originId, int srcId, int seqId, int hopCount, double latencyS, double rssiDbm, double snrDb);
    void performShutdown(const char *cause);

  public:
    BaseMeshRoutingApp() = default;
    virtual ~BaseMeshRoutingApp();

    //IMeshLifecycle callback invoked by FireController
    virtual void onExternalNodeFailure(const char *cause) override;

    //Uniform TelemetryCollector getters
    virtual const char *getProtocolName() const { return "base"; }
    bool isSinkRole() const { return isSink(); }
    virtual int getParentId() const { return -1; }
    virtual int getHopToSink() const { return isSink() ? 0 : -1; }
    int getActiveNeighborCount();
    int getWindowNeighborCount() const { return static_cast<int>(windowNeighborsHeard.size()); }
    double getWindowRssiMeanDbm() const;
    double getWindowSnrMeanDb() const;
    double getWindowLatencyMeanS() const;
    double getWindowOriginLatencyMeanS() const;
    long getWindowPktsOriginated() const { return windowPktsOriginated; }
    long getWindowPktsFwd() const { return windowPktsFwd; }
    long getWindowPktsDelivered() const { return windowPktsDelivered; }
    long getWindowOriginNoRouteDrop() const { return windowOriginNoRouteDrop; }
    long getWindowPktsNoRouteDrop() const { return windowOriginNoRouteDrop + windowFwdNoRouteDrop; }
    long getWindowOriginDelivered() const { return windowOriginDelivered; }
    void recordOriginDelivered(double latencyS);
    void resetWindowStats();
};

}

#endif
