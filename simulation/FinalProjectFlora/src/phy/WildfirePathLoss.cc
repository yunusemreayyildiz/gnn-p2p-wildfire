#include "WildfirePathLoss.h"
#include <algorithm>
#include <cmath>
#include "inet/common/INETMath.h"

namespace wildfire {

Define_Module(WildfirePathLoss);

void WildfirePathLoss::initialize(int stage)
{
    flora::LoRaPathLossOulu::initialize(stage);
    if (stage == INITSTAGE_LOCAL) {
        //Read range-bound parameters used by INET's medium cache and rangeFilter
        maxRange = inet::units::values::m(par("maxRange").doubleValueInUnit("m"));
        rangeRefTxPowerDbm = par("rangeRefTxPower").doubleValueInUnit("dBm");
        rangeRefSensitivityDbm = par("rangeRefSensitivity").doubleValueInUnit("dBm");
        shadowingRangeSigmas = par("shadowingRangeSigmas").doubleValue();

        //Optionally suppress Qtenv's built-in sendDirect signal lines on the network canvas
        if (hasGUI() && par("hideRawSignalAnimations").boolValue()) {
            if (omnetpp::cModule *net = getSimulation()->getSystemModule())
                net->setBuiltinAnimationsAllowed(false);
        }
    }
}

void WildfirePathLoss::setNodeExtraAttenuation(int nodeId, const inet::Coord& pos, double attenuationDb)
{
    //Clamp to >= 0 dB so smoke/heat can only weaken (never amplify) a signal
    extraAttenuationMap[nodeId] = std::make_pair(pos, std::max(0.0, attenuationDb));
}

void WildfirePathLoss::clearNodeExtraAttenuation(int nodeId)
{
    //Remove attenuation record once node is cleared or shut down
    extraAttenuationMap.erase(nodeId);
}

double WildfirePathLoss::getExtraAttenuationDbAt(const inet::Coord& txPos, const inet::Coord& rxPos) const
{
    //Skip finding if no node is in S1 degradation mode
    if (extraAttenuationMap.empty())
        return 0.0;

    double txExtra = 0.0;
    double rxExtra = 0.0;
    //Match degraded nodes within 1.0 m of either TX or RX endpoint
    for (const auto& kv : extraAttenuationMap) {
        const inet::Coord& nodePos = kv.second.first;
        double attDb = kv.second.second;
        if (nodePos.distance(txPos) < 1.0)
            txExtra = std::max(txExtra, attDb);
        if (nodePos.distance(rxPos) < 1.0)
            rxExtra = std::max(rxExtra, attDb);
    }
    return std::max(txExtra, rxExtra);
}

double WildfirePathLoss::computePathLoss(inet::units::values::mps propagationSpeed,
                                         inet::units::values::Hz frequency,
                                         inet::units::values::m distance) const
{
    //Avoid log10(0) for co-located positions
    double d = std::max(distance.get(), 1.0);

    //Add zero-mean Gaussian shadowing only when sigma > 0
    double shadowDb = (sigma > 0.0) ? normal(0.0, sigma) : 0.0;

    //Log-distance formula in dB, then convert to linear power fraction
    double plDb = B + 10.0 * n * std::log10(d / d0.get()) - antennaGain + shadowDb;
    return inet::math::dB2fraction(-plDb);
}

double WildfirePathLoss::computePathLoss(const inet::physicallayer::ITransmission *transmission,
                                         const inet::physicallayer::IArrival *arrival) const
{
    //Compute 3D Euclidean distance using node (x, y, elevation_m) coordinates
    const inet::Coord& txPos = transmission->getStartPosition();
    const inet::Coord& rxPos = arrival->getStartPosition();
    double d = std::max(txPos.distance(rxPos), 1.0);

    double shadowDb = (sigma > 0.0) ? normal(0.0, sigma) : 0.0;
    double extraDb = getExtraAttenuationDbAt(txPos, rxPos); //Extra S1 fire/smoke loss in dB
    double plDb = B + 10.0 * n * std::log10(d / d0.get()) - antennaGain + shadowDb + extraDb;
    return inet::math::dB2fraction(-plDb);
}

inet::units::values::m WildfirePathLoss::computeRange(inet::units::values::mps propagationSpeed,
                                                      inet::units::values::Hz frequency,
                                                      double loss) const
{
    //Compute effective communication range matching the log-distance path-loss formula
    double marginDb = rangeRefTxPowerDbm - B + antennaGain - rangeRefSensitivityDbm;
    if (sigma > 0.0 && shadowingRangeSigmas > 0.0)
        marginDb += shadowingRangeSigmas * sigma; //Add fading headroom so shadowed hops are preserved
    double computed = d0.get() * std::pow(10.0, marginDb / (10.0 * n)) + 1.0; //+1m guard for strict '<' rangeFilter
    return inet::units::values::m(std::min(computed, maxRange.get()));
}

}
