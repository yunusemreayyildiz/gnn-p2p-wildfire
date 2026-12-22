#ifndef WILDFIRE_PHY_WILDFIREPATHLOSS_H_
#define WILDFIRE_PHY_WILDFIREPATHLOSS_H_

#include <map>
#include <utility>
#include "LoRaPhy/LoRaPathLossOulu.h"
#include "inet/common/geometry/common/Coord.h"

// --- Forest Wildfire Path Loss Model ---
// * Main usage is calculating and storing how reliable is the link path between TX (transmitter) and RX (receiver).
// * Computes outdoor forest signal attenuation using log-distance path loss + log-normal shadowing.
// * Provides per-node dynamic attenuation hooks for S1 gradual smoke/heat degradation.

// -- Note: Node Fail Modes --
// * S0 (Sudden Death): A node works normally until t_fail_s, then shuts down instantly.
// * S1 (Gradual Degradation): As the fire front approaches a node, dense smoke and heat progressively weaken 
// *   its radio signal (adding extra path loss in dB) before the node finally dies at t_fail_s.
// * t_fail_s: Comes directly from the Python fire model.

namespace wildfire {

class WildfirePathLoss : public flora::LoRaPathLossOulu
{
  protected:
    //Channel range & dynamic fire/smoke state
    inet::units::values::m maxRange = inet::units::values::m(15000.0); //Upper-bound cap so INET doesn't clip extreme links
    double rangeRefTxPowerDbm = 14.0;      //Reference TX power for computeRange()
    double rangeRefSensitivityDbm = -130.0; //Reference SF9 sensitivity for computeRange()
    double shadowingRangeSigmas = 3.0;     //Shadowing headroom in sigmas when sigma > 0

    //<int: nodeId, std::pair<3D position of node, extra attenuation in dB >= 0>
    std::map<int, std::pair<inet::Coord, double>> extraAttenuationMap;

  protected:
    //Reads maxRange parameter from NED during INITSTAGE_LOCAL.
    virtual void initialize(int stage) override;

  public:
    WildfirePathLoss() = default;
    virtual ~WildfirePathLoss() = default;

    //Sets extra attenuation (in dB) for a node experiencing approaching smoke/heat in S1 mode.
    void setNodeExtraAttenuation(int nodeId, const inet::Coord& pos, double attenuationDb);

    //Removes extra attenuation entry for a node (for example, after full shutdown).
    void clearNodeExtraAttenuation(int nodeId);

    //Returns the highest active extra attenuation affecting either the TX (Transmitter) or RX (Receiver) position.
    double getExtraAttenuationDbAt(const inet::Coord& txPos, const inet::Coord& rxPos) const;

    //Computes path loss fraction (0..1) from distance only (no fire attenuation lookup).
    virtual double computePathLoss(inet::units::values::mps propagationSpeed,
                                   inet::units::values::Hz frequency,
                                   inet::units::values::m distance) const override;

    //Computes path loss fraction (0..1) using 3D TX/RX positions, shadowing and S1 extra fire loss.
    virtual double computePathLoss(const inet::physicallayer::ITransmission *transmission,
                                   const inet::physicallayer::IArrival *arrival) const override;

    //Calculates farthest distance a signal could possibly still be heard in all potentially reachable shadowed links.
    virtual inet::units::values::m computeRange(inet::units::values::mps propagationSpeed,
                                                inet::units::values::Hz frequency,
                                                double loss) const override;
};

}
#endif
