package wildfire.simulations;

import flora.LoRaPhy.LoRaMedium;
import wildfire.node.MeshLoRaNode;

// --- 4-Node Linear Smoke Test Network ---
// * Minimal topology verifying multi-hop forwarding, runtime shutdown and RSSI/SNR logging.
// * Uses FLoRa's LoRaMedium paired with our custom WildfirePathLoss model.

network SmokeTest4Node
{
    parameters:
        int numNodes = default(4);       //Number of nodes in the test topology
        @display("bgb=7000,1000;bgu=m"); //7 km x 1 km area in meters
    submodules:

        //Shared wireless medium carrying LoRa signals between all nodes
        radioMedium: LoRaMedium {
            parameters:
                pathLoss.typename = "wildfire.phy.WildfirePathLoss"; //Use forest log distance + shadowing path loss
                @display("p=200,200");
        }

        //Array of sensor/sink nodes (coordinates and failTime configured in omnetpp.ini)
        node[numNodes]: MeshLoRaNode {
            parameters:
                nodeId = index; //Assign nodeId 0..numNodes-1
        }
}
