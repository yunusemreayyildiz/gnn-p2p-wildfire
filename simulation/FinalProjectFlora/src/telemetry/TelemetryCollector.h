#ifndef WILDFIRE_TELEMETRY_TELEMETRYCOLLECTOR_H_
#define WILDFIRE_TELEMETRY_TELEMETRYCOLLECTOR_H_

#include <fstream>
#include <string>
#include <vector>
#include <omnetpp.h>
#include "inet/common/InitStages.h"
#include "../mac/MeshLoRaMac.h"
#include "../routing/BaseMeshRoutingApp.h"

// --- Periodic Internal Network Telemetry Collector ---
// * Singleton observer that polls every node's MAC and routing app once per windowS interval.
// * Exports raw staging CSV matching the network_telemetry schema columns (without fire features).
// * Uses scheduling priority 10 so same-timestamp shutdowns execute before the sample is taken.

namespace wildfire {

class TelemetryCollector : public omnetpp::cSimpleModule
{
  protected:
    //Parameters loaded from NED/INI
    double windowS = 300.0;
    std::string outputFile;
    bool enabled = true;

    //Module references (strictly internal network modules; never FireController or WildfirePathLoss)
    int numNodes = 0;
    std::vector<MeshLoRaMac *> nodeMacs;
    std::vector<BaseMeshRoutingApp *> nodeApps;

    //Sampling timer & CSV writer
    omnetpp::cMessage *sampleTimer = nullptr;
    std::ofstream csvStream;

    //Export counters (recorded as OMNeT++ scalars in finish())
    long windowsExported = 0;
    long rowsExported = 0;

  protected:
    virtual int numInitStages() const override { return inet::NUM_INIT_STAGES; }
    virtual void initialize(int stage) override;
    virtual void handleMessage(omnetpp::cMessage *msg) override;
    virtual void finish() override;

    //Polls every node's internal window counters, writes one CSV row per node, and resets accumulators.
    void collectWindowSample();

    //Writes a nullable double as fixed-precision text or empty string when NaN.
    void writeNullableDouble(double val, int precision);

  public:
    TelemetryCollector() = default;
    virtual ~TelemetryCollector();
};

}

#endif
