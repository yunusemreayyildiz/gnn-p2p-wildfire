#ifndef WILDFIRE_ROUTING_SMOKETESTAPP_H_
#define WILDFIRE_ROUTING_SMOKETESTAPP_H_

#include <set>
#include <string>
#include <utility>
#include <omnetpp.h>
#include "../mac/MeshLoRaMac.h"
#include "IMeshLifecycle.h"

// --- Multi-Hop P2P Smoke Test Application ---
// * Application layer lifecycle implementation for each MeshLoRaNode in network.
// * Handles routing, logging node & packet metrics
// * Tests multi-hop forwarding, shutdown at failTime, extraction of RSSI and SNR battery metrics.

namespace wildfire {

class SmokeTestApp : public omnetpp::cSimpleModule, public IMeshLifecycle
{
  protected:
    //Node attributes
    int nodeId = -1;
    std::string role;
    double failTime = -1.0;
    int sourceNodeId = 3;
    int sinkNodeId = 0;
    double sendInterval = 60.0;
    double firstSendTime = 10.0;
    int maxHops = 8;
    int payloadBytes = 16;

    //Node modules and states
    MeshLoRaMac *meshMac = nullptr;
    omnetpp::cMessage *sendTimer = nullptr;
    omnetpp::cMessage *shutdownTimer = nullptr;
    bool isDead = false;
    int seqCounter = 0;
    std::set<std::pair<int, int>> seenPackets; //(originNodeId, seqId)

    //Counters & Logging
    long pktsOriginated = 0;
    long pktsForwarded = 0;
    long pktsDeliveredAtSink = 0;
    std::string logFile;

    static bool csvHeaderWritten;

  protected:
    //Entry point in codeflow for each node on network. Initializes internal node modules and reads all NED values into member variables.
    virtual void initialize(int stage) override;

    //Used to initialize modules in specific order where modules depend each other and one must initialize first before another.
    virtual int numInitStages() const override { return inet::NUM_INIT_STAGES; }

    //Triggered when node receives a message (self-message is also included)
    virtual void handleMessage(omnetpp::cMessage *msg) override;

    //Executed for each node when simulation has ended. Used to dispose modules and free memory.
    virtual void finish() override;

    //Builds a packet and sends to lower layer inside node
    void sendNewPacket();

    //Reads and processes the packet then sends the packet to lower MAC & Queue layer to be forwarded. 
    void handleLowerPacket(inet::Packet *pkt);

    //Logs event into external CSV file.
    void logRxEvent(const char *eventType, int originId, int srcId, int seqId,
                    int hopCount, double latencyS, double rssiDbm, double snrDb);

  public:
    //Called by FireController when fire or random failure kills this node at runtime.
    virtual void onExternalNodeFailure(const char *cause) override;
};

}
#endif
