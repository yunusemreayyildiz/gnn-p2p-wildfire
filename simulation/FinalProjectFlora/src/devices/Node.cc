#include "Node.h"

Define_Module(Node);

void Node::initialize(){
    addr = par("address").intValue();
    x = par("x").doubleValueInUnit("m");
    y = par("y").doubleValueInUnit("m");
    range = par("range").doubleValueInUnit("m");
    updateIconPos();

    if (addr == 0){
        updateIcon("device/antennatower");

        cModule *parent = getParentModule();
        for (cModule::SubmoduleIterator it(parent); !it.end(); ++it){
            cModule *other = *it;
            if (other != this && other->hasPar("address")) {
                int peerAddr = other->par("address").intValue();
                isAliveMap[peerAddr] = false;
            }
        }

        currentSeqId = 1;
        IoTPacket *pkt = new IoTPacket("discovery");
        pkt->setType(DISCOVERY_BROADCAST);
        pkt->setSrcAddr(addr);
        pkt->setDestAddr(-1);
        pkt->setSeqId(currentSeqId);
        broadcastWireless(pkt);
    } else{
        updateIcon();
    }
}

void Node::broadcastWireless(cMessage *msg)
{
    const double speedOfLight = 3e8;
    cModule *parent = getParentModule(); //Get parent module to inspect other submodules (nodes)
    int sentCount = 0;

    //Iterate over each nodes (excluding ITSELF), check the distance and send only within range
    for (cModule::SubmoduleIterator it(parent); !it.end(); ++it) {
        cModule *other = *it;
        if (other == this || !other->hasPar("x") || !other->hasPar("y"))
            continue;

        double x2 = other->par("x").doubleValueInUnit("m");
        double y2 = other->par("y").doubleValueInUnit("m");
        double dist = std::hypot(x2 - x, y2 - y);

        if (dist <= range) {
            simtime_t delay = dist / speedOfLight;
            sendDirect(msg->dup(), delay, SIMTIME_ZERO, other, "radioIn");
            sentCount++;
        }
    }

    EV << getName() << " wireless broadcast reached " << sentCount << " node(s)\n";
    delete msg;
}

void Node::handleMessage(cMessage *msg){
    IoTPacket *pkt = check_and_cast<IoTPacket*>(msg);

    if (addr == 0){
        handleMessageLeader(pkt);
    } else{
        handleMessageNormal(pkt);
    }
}

void Node::updateNodeStatus(int srcAddr, bool isAlive){
    isAliveMap[srcAddr] = isAlive;

    if (!hasGUI()) return;
    cModule *network = getParentModule();
    cModule *targetNode = network->getSubmodule("node", srcAddr);

    if (targetNode != nullptr){
        cDisplayString& dispStr = targetNode->getDisplayString();
        std::string colorName = (isAlive) ? "green" : "gray";
        dispStr.setTagArg("i", 1, colorName.c_str());
    }
}

void Node::updateIcon(std::string icon, std::string color){
    if (!hasGUI()) return;

    cDisplayString& dispStr = getDisplayString();
    dispStr.setTagArg("i", 0, icon.c_str());
    dispStr.setTagArg("i", 1, color.c_str());
    dispStr.setTagArg("i", 2, 60); 
}

void Node::updateIconPos(){
    if (hasGUI()){
        cDisplayString& dispStr = getDisplayString();
        dispStr.setTagArg("p", 0, x);
        dispStr.setTagArg("p", 1, y);
    }
}

void Node::handleMessageLeader(IoTPacket *pkt){
    switch(pkt->getType()){
        case DISCOVERY_BROADCAST:{
            break;
        }
        case ACK_REPLY:{
            int originAddr = pkt->getSrcAddr();
            if (!isAliveMap[originAddr]){
                EV << "Sink discovered node " << originAddr << " (sequence = " << pkt->getSeqId() << ")\n";
            }
            updateNodeStatus(pkt->getSrcAddr(), true);
            break;
        }
    }
    delete pkt;
}

void Node::handleMessageNormal(IoTPacket *pkt){
    switch(pkt->getType()){
        case DISCOVERY_BROADCAST:{
            int seq = pkt->getSeqId();
            if (seenDiscoveries.insert(seq).second){
                IoTPacket *ack = new IoTPacket("ack");
                ack->setType(ACK_REPLY);
                ack->setSrcAddr(addr);
                ack->setDestAddr(0);
                ack->setSeqId(seq);
                broadcastWireless(ack);

                IoTPacket *relayDisc = pkt->dup();
                relayDisc->setSrcAddr(addr);
                broadcastWireless(relayDisc);
            }
            break;
        }
        case ACK_REPLY:{
            std::pair<int, int> ackKey = {pkt->getSrcAddr(), pkt->getSeqId()};
            if (seenAcks.insert(ackKey).second){
                IoTPacket *relayAck = pkt->dup();
                broadcastWireless(relayAck);
            }
            break;
        }
    }
    delete pkt;
}