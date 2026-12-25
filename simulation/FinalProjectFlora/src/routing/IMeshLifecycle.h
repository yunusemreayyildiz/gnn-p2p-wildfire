#ifndef WILDFIRE_ROUTING_IMESHLIFECYCLE_H_
#define WILDFIRE_ROUTING_IMESHLIFECYCLE_H_

// --- External Node Failure Lifecycle Hook ---
// * C++ interface implemented by routing and application modules (for example: SmokeTestApp and routing protocols in Phase 4).
// * Allows FireController to shut down any protocol cleanly when fire or random failure kills a node.

namespace wildfire {

class IMeshLifecycle
{
  public:
    virtual ~IMeshLifecycle() = default;

    //Called by FireController when this node suffers an external failure such as "fire" or "random".
    virtual void onExternalNodeFailure(const char *cause) = 0;
};

}
#endif
