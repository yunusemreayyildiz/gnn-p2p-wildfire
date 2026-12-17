#pragma once
#include <cmath>
#include <map>
#include <set>
#include <utility>
#include <omnetpp.h>
#include "../packets/IoTPacket_m.h"

using namespace omnetpp;

class Node : public cSimpleModule
{
private:
    int addr;
    double x;
    double y;
    double range;
    int currentSeqId = 0;

    std::set<int> seenDiscoveries;
    std::set<std::pair<int, int>> seenAcks; //<Origin Source Address, Sequence ID>
    std::map<int, bool> isAliveMap; //This is only used by sink node

    void handleMessageLeader(IoTPacket *pkt);
    void handleMessageNormal(IoTPacket *pkt);
    void updateIcon(std::string icon = "misc/node", std::string color = "gray");
    void updateIconPos();
protected:
    virtual void initialize() override;
    virtual void handleMessage(cMessage *msg) override;
    void broadcastWireless(cMessage *msg);
    void updateNodeStatus(int srcAddr, bool isAlive);
};