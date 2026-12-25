#include "FireController.h"

#include <algorithm>
#include <iomanip>
#include <sstream>
#include "inet/common/ModuleAccess.h"
#include "inet/mobility/contract/IMobility.h"
#include "../mac/MeshLoRaMac.h"
#include "../routing/IMeshLifecycle.h"

namespace wildfire {

Define_Module(FireController);

FireController::~FireController()
{
    clearPendingEvents();
    if (eventLogStream.is_open())
        eventLogStream.close();
}

void FireController::clearPendingEvents()
{
    for (FireEventMsg *ev : pendingEvents)
        cancelAndDelete(ev);
    pendingEvents.clear();
}

void FireController::initialize(int stage)
{
    cSimpleModule::initialize(stage);

    if (stage == inet::INITSTAGE_LOCAL) {
        fireTraceFile = par("fireTraceFile").stdstringValue();
        degradationMode = par("degradationMode").stdstringValue();
        degradationLeadTime = par("degradationLeadTime").doubleValueInUnit("s");
        degradationStepInterval = par("degradationStepInterval").doubleValueInUnit("s");
        maxSmokeAttenuationDb = par("maxSmokeAttenuationDb").doubleValue();
        applyS1ToRandom = par("applyS1ToRandom").boolValue();
        allowSinkFailure = par("allowSinkFailure").boolValue();
        eventLogFile = par("eventLogFile").stdstringValue();

        totalScheduledFailures = 0;
        totalExecutedFailures = 0;
        totalDegradationSteps = 0;
        sinkFailed = false;
        firstSinkFailTimeS = -1.0;
    }
    else if (stage == inet::INITSTAGE_APPLICATION_LAYER) {
        omnetpp::cModule *net = getParentModule();
        if (net == nullptr || !net->hasPar("numNodes"))
            throw omnetpp::cRuntimeError("FireController must live inside a network with a 'numNodes' parameter");

        numNodes = net->par("numNodes").intValue();
        aliveNodeCount = numNodes;
        nodeStates.assign(numNodes, NodeFireState());
        for (int i = 0; i < numNodes; i++)
            nodeStates[i].nodeId = i;

        //Stay completely inert when no fire trace is configured
        if (fireTraceFile.empty())
            return;

        //Resolve WildfirePathLoss module for S1 extra attenuation hooks
        omnetpp::cModule *plMod = inet::findModuleFromPar<omnetpp::cModule>(par("pathLossModule"), this);
        if (plMod == nullptr) {
            omnetpp::cModule *medium = net->getSubmodule("radioMedium");
            if (medium != nullptr)
                plMod = medium->getSubmodule("pathLoss");
        }
        pathLoss = check_and_cast<WildfirePathLoss *>(plMod);

        //Open optional CSV audit log
        if (!eventLogFile.empty()) {
            eventLogStream.open(eventLogFile, std::ios::out | std::ios::trunc);
            if (!eventLogStream.is_open())
                throw omnetpp::cRuntimeError("FireController failed to open eventLogFile '%s'", eventLogFile.c_str());
            eventLogStream << "t_s,event,node_id,fail_mode,extra_att_db,alive_count\n";
        }

        loadAndScheduleFireTrace();
    }
}

void FireController::loadAndScheduleFireTrace()
{
    std::ifstream in(fireTraceFile);
    if (!in.is_open())
        throw omnetpp::cRuntimeError("FireController failed to open fireTraceFile '%s'", fireTraceFile.c_str());

    //Validate CSV header
    std::string header;
    if (!std::getline(in, header))
        throw omnetpp::cRuntimeError("FireController fireTraceFile '%s' is empty", fireTraceFile.c_str());
    if (!header.empty() && header.back() == '\r')
        header.pop_back();
    if (header != "node_id,t_fail_s,t_arrival_s,flame_length_m,fail_mode")
        throw omnetpp::cRuntimeError("Unexpected CSV header in '%s': '%s'", fireTraceFile.c_str(), header.c_str());

    omnetpp::cModule *net = getParentModule();
    std::string line;
    int lineNum = 1;
    while (std::getline(in, line)) {
        lineNum++;
        if (!line.empty() && line.back() == '\r'){
            line.pop_back();
        }
        if (line.empty()){
            continue;
        }

        std::stringstream ss(line);
        std::string tokId, tokFail, tokArr, tokFlame, tokMode;
        if (!std::getline(ss, tokId, ',') || !std::getline(ss, tokFail, ',') || !std::getline(ss, tokArr, ',') ||
            !std::getline(ss, tokFlame, ',') || !std::getline(ss, tokMode)
        ) {
            throw omnetpp::cRuntimeError("Malformed CSV row %d in '%s': '%s'", lineNum, fireTraceFile.c_str(), line.c_str());
        }

        int nodeId = std::stoi(tokId);
        if (nodeId < 0 || nodeId >= numNodes){
            throw omnetpp::cRuntimeError("node_id=%d out of range [0, %d) in '%s'", nodeId, numNodes, fireTraceFile.c_str());
        }

        double tFailS = std::stod(tokFail);
        double tArrivalS = std::stod(tokArr);
        double flameLengthM = std::stod(tokFlame);
        std::string failMode = tokMode;

        NodeFireState& st = nodeStates[nodeId];
        st.tFailS = tFailS;
        st.tArrivalS = tArrivalS;
        st.flameLengthM = flameLengthM;
        st.failMode = failMode;

        //Negative sentinel (-1.0) means the node survives the entire run
        if (tFailS < 0.0){
            continue;
        }

        //Optionally protect sink nodes from shutdown (default allows sink failure faithfully)
        omnetpp::cModule *nodeMod = net->getSubmodule("node", nodeId);
        bool isSink = (nodeMod != nullptr && nodeMod->hasPar("role") && nodeMod->par("role").stdstringValue() == "sink");
        if (!allowSinkFailure && isSink) {
            EV_INFO << "FireController skipping scheduled failure for sink node[" << nodeId
                    << "] at t=" << tFailS << "s (allowSinkFailure=false)\n";
            continue;
        }

        //Schedule exact S0/S1 node shutdown at t_fail_s
        auto *failEv = new FireEventMsg("fireNodeFail", nodeId, EVT_NODE_FAIL, 0.0);
        pendingEvents.insert(failEv);
        scheduleAt(tFailS, failEv);
        totalScheduledFailures++;

        //In S1 mode, schedule progressive extra smoke/heat attenuation steps before t_fail_s
        bool useS1 = (degradationMode == "S1") && (failMode == "fire" || applyS1ToRandom);
        if (useS1 && maxSmokeAttenuationDb > 0.0 && degradationLeadTime > 0.0) {
            double tStart = std::max(0.0, tFailS - degradationLeadTime); //Clamp so early failures never go negative
            double rampDur = tFailS - tStart;
            if (rampDur > 0.0) {
                double step = std::min(degradationStepInterval, rampDur / 2.0);
                if (step > 0.0) {
                    for (double t = tStart + step; t < tFailS - 1e-6; t += step) {
                        double frac = (t - tStart) / rampDur;
                        double attDb = maxSmokeAttenuationDb * frac;
                        if (attDb > 0.0) {
                            auto *smokeEv = new FireEventMsg("fireSmokeStep", nodeId, EVT_SMOKE_STEP, attDb);
                            pendingEvents.insert(smokeEv);
                            scheduleAt(t, smokeEv);
                        }
                    }
                }
            }
        }
    }

    EV_INFO << "FireController loaded '" << fireTraceFile << "' (mode=" << degradationMode
            << ", scheduledFailures=" << totalScheduledFailures
            << ", pendingEvents=" << pendingEvents.size() << ")\n";
}

void FireController::handleMessage(omnetpp::cMessage *msg)
{
    auto *ev = check_and_cast<FireEventMsg *>(msg);
    pendingEvents.erase(ev);

    int nodeId = ev->nodeId;
    omnetpp::cModule *nodeMod = getParentModule()->getSubmodule("node", nodeId);
    if (nodeMod == nullptr) {
        delete ev;
        return;
    }

    auto *mac = check_and_cast<MeshLoRaMac *>(nodeMod->getSubmodule("LoRaNic")->getSubmodule("mac"));
    NodeFireState& st = nodeStates[nodeId];

    if (ev->eventKind == EVT_SMOKE_STEP) {
        if (!mac->isNodeDead()) {
            auto *mob = check_and_cast<inet::IMobility *>(nodeMod->getSubmodule("mobility"));
            inet::Coord pos = mob->getCurrentPosition();
            pathLoss->setNodeExtraAttenuation(nodeId, pos, ev->extraAttDb);
            mac->setSmokeDegraded(true);
            st.currentAttDb = ev->extraAttDb;
            totalDegradationSteps++;
            writeEventLog("SMOKE_STEP", nodeId, st.failMode, ev->extraAttDb);
        }
    }
    else if (ev->eventKind == EVT_NODE_FAIL) {
        //Always clear smoke entry once node fails so map stays small
        pathLoss->clearNodeExtraAttenuation(nodeId);
        st.currentAttDb = 0.0;

        if (mac->isNodeDead()) {
            //Node already shut down earlier (e.g., battery depletion)
            if (st.actualCause == "none")
                st.actualCause = "energy";
        }
        else {
            st.failed = true;
            st.actualCause = st.failMode;
            aliveNodeCount--;
            totalExecutedFailures++;

            bool isSink = (nodeMod->hasPar("role") && nodeMod->par("role").stdstringValue() == "sink");
            if (isSink) {
                sinkFailed = true;
                if (firstSinkFailTimeS < 0.0){
                    firstSinkFailTimeS = omnetpp::simTime().dbl();
                }
                EV_WARN << "FireController: sink node[" << nodeId << "] failed (cause=" << st.failMode
                        << ") at t=" << omnetpp::simTime() << "s\n";
            }

            //Notify app/routing protocol first, then guarantee MAC shutdown
            if (auto *lifecycle = dynamic_cast<IMeshLifecycle *>(nodeMod->getSubmodule("app"))){
                lifecycle->onExternalNodeFailure(st.failMode.c_str());
            }
            mac->shutdownMac();
            writeEventLog("NODE_FAIL", nodeId, st.failMode, 0.0);
        }
    }

    delete ev;
}

void FireController::writeEventLog(const char *eventType, int nodeId, const std::string& failMode, double extraAttDb)
{
    if (!eventLogStream.is_open())
        return;
    eventLogStream << std::fixed << std::setprecision(3)
                   << omnetpp::simTime().dbl() << ","
                   << eventType << ","
                   << nodeId << ","
                   << failMode << ","
                   << extraAttDb << ","
                   << aliveNodeCount << "\n";
}

bool FireController::isNodeFailed(int nodeId) const
{
    if (nodeId < 0 || nodeId >= numNodes)
        return false;
    return nodeStates[nodeId].failed;
}

double FireController::getNodeExtraAttenuationDb(int nodeId) const
{
    if (nodeId < 0 || nodeId >= numNodes)
        return 0.0;
    return nodeStates[nodeId].currentAttDb;
}

std::string FireController::getFailureCause(int nodeId) const
{
    if (nodeId < 0 || nodeId >= numNodes)
        return "none";
    return nodeStates[nodeId].actualCause;
}

void FireController::finish()
{
    clearPendingEvents();
    if (eventLogStream.is_open())
        eventLogStream.close();

    recordScalar("totalScheduledFailures", totalScheduledFailures);
    recordScalar("totalExecutedFailures", totalExecutedFailures);
    recordScalar("totalDegradationSteps", totalDegradationSteps);
    recordScalar("finalAliveNodes", aliveNodeCount);
    recordScalar("sinkFailed", sinkFailed ? 1 : 0);
    recordScalar("firstSinkFailTimeS", firstSinkFailTimeS);
}

}
