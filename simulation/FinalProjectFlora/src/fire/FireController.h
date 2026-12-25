#ifndef WILDFIRE_FIRE_FIRECONTROLLER_H_
#define WILDFIRE_FIRE_FIRECONTROLLER_H_

#include <fstream>
#include <set>
#include <string>
#include <vector>
#include <omnetpp.h>
#include "inet/common/InitStages.h"
#include "../phy/WildfirePathLoss.h"

// --- Wildfire & Random Failure Controller ---
// * Central coordinator that reads per-node failure schedules from CSV (exported from fire_trace.parquet).
// * Schedules OMNeT++ self-message timers for S0 sudden shutdown and optional S1 smoke/heat path-loss ramps.
// * Exposes read-only failure/cause/attenuation queries for TelemetryCollector.

namespace wildfire {

class FireController : public omnetpp::cSimpleModule
{
  protected:
    enum FireEventKind {
        EVT_SMOKE_STEP = 1, //Apply an incremental S1 smoke/heat extra path-loss step
        EVT_NODE_FAIL = 2   //Permanently shut down the node at t_fail_s
    };

    //Self-message carrying the target node and action parameters
    class FireEventMsg : public omnetpp::cMessage
    {
      public:
        int nodeId = -1;
        int eventKind = 0;
        double extraAttDb = 0.0;

        FireEventMsg(const char *name, int nodeId, int eventKind, double extraAttDb = 0.0)
            : omnetpp::cMessage(name), nodeId(nodeId), eventKind(eventKind), extraAttDb(extraAttDb) {}
    };

    //Per-node fire trace entry and runtime failure status
    struct NodeFireState {
        int nodeId = -1;
        double tFailS = -1.0;
        double tArrivalS = -1.0;
        double flameLengthM = 0.0;
        std::string failMode = "none";
        bool failed = false;
        double currentAttDb = 0.0;
        std::string actualCause = "none";
    };

    //Parameters loaded from NED/INI
    std::string fireTraceFile;
    std::string degradationMode = "S0";
    double degradationLeadTime = 1800.0;
    double degradationStepInterval = 300.0;
    double maxSmokeAttenuationDb = 15.0;
    bool applyS1ToRandom = false;
    bool allowSinkFailure = true;
    std::string eventLogFile;

    //Module references & runtime state
    int numNodes = 0;
    int aliveNodeCount = 0;
    WildfirePathLoss *pathLoss = nullptr;
    std::vector<NodeFireState> nodeStates;
    std::set<FireEventMsg *> pendingEvents;
    std::ofstream eventLogStream;

    //Counters & recorded scalars
    long totalScheduledFailures = 0;
    long totalExecutedFailures = 0;
    long totalDegradationSteps = 0;
    bool sinkFailed = false;
    double firstSinkFailTimeS = -1.0;

  protected:
    virtual int numInitStages() const override { return inet::NUM_INIT_STAGES; }
    virtual void initialize(int stage) override;
    virtual void handleMessage(omnetpp::cMessage *msg) override;
    virtual void finish() override;

    //Parses prepared CSV file (node_id,t_fail_s,t_arrival_s,flame_length_m,fail_mode) and schedules timers.
    void loadAndScheduleFireTrace();

    //Cancels and frees all un-fired self-messages to avoid leaks on early sim-time-limit stops.
    void clearPendingEvents();

    //Writes one row to the optional CSV event audit log.
    void writeEventLog(const char *eventType, int nodeId, const std::string& failMode, double extraAttDb);

  public:
    FireController() = default;
    virtual ~FireController();

    //Read-only query API for TelemetryCollector and diagnostics
    int getAliveNodeCount() const { return aliveNodeCount; }
    int getFailedNodeCount() const { return static_cast<int>(totalExecutedFailures); }
    bool isNodeFailed(int nodeId) const;
    double getNodeExtraAttenuationDb(int nodeId) const;
    std::string getFailureCause(int nodeId) const;
};

}

#endif
