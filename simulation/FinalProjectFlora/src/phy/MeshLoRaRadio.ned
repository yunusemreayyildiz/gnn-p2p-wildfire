package wildfire.phy;

import flora.LoRa.LoRaRadio;

// --- Custom LoRa Radio Module ---
// * Acts as the node's physical network chip. It receives the signal at radioIn and tracks the radio's current state.
// * Passes incoming transmission from LoRaMedium to MeshLoRaReceiver.
// * Extends FLoRa's LoRaRadio so P2P mesh nodes can configure LoRa PHY settings from NED/INI.

module MeshLoRaRadio extends LoRaRadio
{
    parameters:
        double initialLoRaTP @unit(dBm) = default(14dBm);   //Transmit power (EU868 max 14 dBm ≈ 25 mW)
        double initialLoRaCF @unit(Hz) = default(868MHz);   //Carrier frequency (European 868 MHz ISM band)
        int initialLoRaSF = default(9);                     //Spreading factor (7..12; SF9 balances range and airtime)
        double initialLoRaBW @unit(Hz) = default(125kHz);   //Channel bandwidth
        int initialLoRaCR = default(4);                     //Coding rate parameter for error correction
        bool initialLoRaUseHeader = default(true);          //Use explicit LoRa PHY header
        @class(wildfire::MeshLoRaRadio);
}
