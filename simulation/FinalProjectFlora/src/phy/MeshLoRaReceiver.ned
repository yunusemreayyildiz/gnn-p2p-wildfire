package wildfire.phy;

import flora.LoRaPhy.LoRaReceiver;

// --- Custom LoRa Receiver Module ---
// * Gets the radio signal from MeshLoRaRadio and does the decoding job and hands it over to MeshLoRaMac.
// * It's extended version of FLoRa's LoRaReceiver with a clean collision signal for P2P mesh nodes.

module MeshLoRaReceiver extends LoRaReceiver
{
    parameters:
        @signal[meshCollision](type=bool); //Emitted when an incoming packet collides and is discarded
        @class(wildfire::MeshLoRaReceiver);
}
