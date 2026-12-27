#ifndef WILDFIRE_ROUTING_TREEROUTINGAPP_H_
#define WILDFIRE_ROUTING_TREEROUTINGAPP_H_

#include "BaseMeshRoutingApp.h"

// --- Gradient / RPL-Like Tree Routing Protocol ("tree") ---
// * Builds a sink-rooted routing tree using periodic MESH_BEACON announcements.
// * Sends and forwards MESH_DATA strictly via unicast (nextHopId = parentId).

namespace wildfire {

class TreeRoutingApp : public BaseMeshRoutingApp
{
  protected:
    double beaconInterval = 300.0;
    double beaconJitter = 30.0;
    double minParentRssiDbm = -126.0;
    double hysteresisRssiDb = 3.0;

    int parentId = -1;
    int hopToSink = -1;
    omnetpp::cMessage *beaconTimer = nullptr;

    long beaconsSent = 0;
    long parentChanges = 0;

  protected:
    virtual void onProtocolInitialize() override;
    virtual bool handleProtocolTimer(omnetpp::cMessage *msg) override;
    virtual void handleProtocolPacket(inet::Packet *pkt, const MeshPacket *hdr,
                                      double rssiDbm, double snrDb) override;
    virtual void sendOriginatedData() override;
    virtual void onProtocolShutdown() override;
    virtual void recordProtocolScalars() override;

    void recomputeParent();
    void sendBeacon();
    void scheduleNextBeacon(double delayS);

  public:
    TreeRoutingApp() = default;
    virtual ~TreeRoutingApp();

    virtual const char *getProtocolName() const override { return "tree"; }
    virtual int getParentId() const override { return isSink() ? -1 : parentId; }
    virtual int getHopToSink() const override { return isSink() ? 0 : hopToSink; }
};

}

#endif
