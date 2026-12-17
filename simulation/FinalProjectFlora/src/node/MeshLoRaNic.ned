package wildfire.node;
import inet.linklayer.common.WirelessInterface;

// --- Custom LoRa Network Interface Card ---
// * Defines custom NIC card
// * Handles internal wiring of custom Radio and Medium Access implementation
// * Acts as a bridge between incoming and outgoing packets with queue implementation

module MeshLoRaNic extends WirelessInterface
{
    parameters:
        @display("i=block/ifcard");
        energySourceModule = default("");  //NOT IMPLEMENTED: Energy model to be used inside MeshLoRaNode
        *.interfaceTableModule = default(absPath(this.interfaceTableModule));

        //PHYSICAL LAYER (Radio)
        radio.typename = "wildfire.phy.MeshLoRaRadio";  //Plug custom radio module instead of INET's
        radio.antenna.mobilityModule = "^.^.^.mobility"; //Pass the StationaryMobility module for position access
        radio.transmitter.typename = "flora.LoRaPhy.LoRaTransmitter";
        radio.transmitter.headerLength = 0B;
        radio.receiver.typename = "wildfire.phy.MeshLoRaReceiver";

		//MAC LAYER & Packet Queue (Medium Access)
        mac.typename = "wildfire.mac.MeshLoRaMac"; //Use custom MAC module
        queue.typename = default("inet.queueing.queue.DropTailQueue");
        queue.packetCapacity = default(64); //The amount of packets queue can hold before dropping newly received packets
}
