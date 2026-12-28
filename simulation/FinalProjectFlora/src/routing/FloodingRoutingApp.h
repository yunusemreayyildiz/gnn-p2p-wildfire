#ifndef WILDFIRE_ROUTING_FLOODINGROUTINGAPP_H_
#define WILDFIRE_ROUTING_FLOODINGROUTINGAPP_H_

#include "BaseMeshRoutingApp.h"

// --- Controlled Flooding Routing Protocol ("flooding") ---
// * High-resilience baseline: no parent table required; packets flood toward any sink.
// * Controlled by TTL, bounded duplicate suppression cache, and rebroadcastProb.

namespace wildfire {

class FloodingRoutingApp : public BaseMeshRoutingApp
{
  protected:
    double rebroadcastProb = 0.5;
    double beaconInterval = 300.0;
    double beaconJitter = 30.0;

    int hopToSink = -1;
    omnetpp::cMessage *beaconTimer = nullptr;
    long beaconsSent = 0;

  protected:
    virtual void onProtocolInitialize() override;
    virtual bool handleProtocolTimer(omnetpp::cMessage *msg) override;
    virtual void handleProtocolPacket(inet::Packet *pkt, const MeshPacket *hdr, double rssiDbm, double snrDb) override;
    virtual void sendOriginatedData() override;
    virtual void onProtocolShutdown() override;
    virtual void recordProtocolScalars() override;

    void sendBeacon();
    void scheduleNextBeacon(double delayS);
    void updateHopGradient();

  public:
    FloodingRoutingApp() = default;
    virtual ~FloodingRoutingApp();

    virtual const char *getProtocolName() const override { return "flooding"; }
    virtual int getParentId() const override { return -1; } //Always null in schema for flooding
    virtual int getHopToSink() const override { return isSink() ? 0 : hopToSink; }
};

}

#endif
