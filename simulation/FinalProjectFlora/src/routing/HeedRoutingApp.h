#ifndef WILDFIRE_ROUTING_HEEDROUTINGAPP_H_
#define WILDFIRE_ROUTING_HEEDROUTINGAPP_H_

#include "BaseMeshRoutingApp.h"

// --- Energy & Link-Aware Clustering Protocol ("heed_like") ---
// * Combines a sink-rooted hop gradient with periodic residual-energy Cluster Head election.
// * Members transmit unicast to their CH; CHs forward multi-hop toward sinks.

namespace wildfire {

class HeedRoutingApp : public BaseMeshRoutingApp
{
  protected:
    double beaconInterval = 300.0;
    double beaconJitter = 30.0;
    double clusterRoundInterval = 600.0;
    double chContentionWindow = 20.0;
    double firstClusterRound = 35.0;
    double energyWeight = 0.6;
    double linkWeight = 0.4;

    int hopToSink = -1;
    bool isClusterHead = false;
    bool heardBetterCH = false;
    int clusterHeadId = -1;
    int chNextHopId = -1;
    int joinedThisRoundCH = -1;
    double myMetric = 0.0;

    omnetpp::cMessage *beaconTimer = nullptr;
    omnetpp::cMessage *clusterRoundTimer = nullptr;
    omnetpp::cMessage *chElectTimer = nullptr;

    long beaconsSent = 0;
    long chElections = 0;
    long clusterJoins = 0;
    long joinsReceived = 0;
    long parentChanges = 0;

  protected:
    virtual void onProtocolInitialize() override;
    virtual bool handleProtocolTimer(omnetpp::cMessage *msg) override;
    virtual void handleProtocolPacket(inet::Packet *pkt, const MeshPacket *hdr, double rssiDbm, double snrDb) override;
    virtual void sendOriginatedData() override;
    virtual void onProtocolShutdown() override;
    virtual void recordProtocolScalars() override;

    void updateHopGradient();
    void startClusterRound();
    double computeChMetric() const;
    int selectBestClusterHead();
    int selectChNextHop();
    void sendBeacon();
    void scheduleNextBeacon(double delayS);

  public:
    HeedRoutingApp() = default;
    virtual ~HeedRoutingApp();

    virtual const char *getProtocolName() const override { return "heed_like"; }
    virtual int getParentId() const override;
    virtual int getHopToSink() const override { return isSink() ? 0 : hopToSink; }
};

}

#endif
