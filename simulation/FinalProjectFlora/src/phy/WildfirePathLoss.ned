package wildfire.phy;

import flora.LoRaPhy.LoRaPathLossOulu;

// --- Forest Wildfire Path Loss Model ---
// * Extended version of FloRa's Oulu log-distance shadowing model for 1-3 km forest hops.
// * Used for getting quality of link path by calculating how much signal power is lost.
// * Uses 3D distance (x, y, elevation_m) and supports extra smoke/heat attenuation.

module WildfirePathLoss extends LoRaPathLossOulu
{
    parameters:
        d0 = default(1000m); //Reference distance for baseline path loss B
        B = default(128.95); //Baseline path loss at d0 (in dB)
        n = default(3.0);    //Path-loss exponent (higher = faster signal drop in forest)
        sigma = default(4.0);       //Shadowing std deviation in dB (0 = deterministic, >0 = random fading)
        antennaGain = default(2.0); //Combined antenna gain (in dB)
        double maxRange @unit(m) = default(15000m); //Upper-bound range reported to INET's medium cache
        double rangeRefTxPower @unit(dBm) = default(14dBm); //Reference TX power used for communication range bound
        double rangeRefSensitivity @unit(dBm) = default(-130dBm); //Reference SF9 RX sensitivity used for range bound
        double shadowingRangeSigmas = default(3.0); //Shadowing headroom in sigmas when sigma > 0 (0 = deterministic range)
        bool hideRawSignalAnimations = default(false); //False shows Qtenv's live red sendDirect lines (filtered by rangeFilter)
        @class(wildfire::WildfirePathLoss);
}
