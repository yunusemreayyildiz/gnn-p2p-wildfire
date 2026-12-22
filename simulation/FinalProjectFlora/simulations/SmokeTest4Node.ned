package wildfire.simulations;

import flora.LoRaPhy.LoRaMedium;
import inet.visualizer.contract.IIntegratedVisualizer;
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

        //INET canvas visualizer for decoded hop arrows and optional signal rings in Qtenv
        visualizer: <default("IntegratedCanvasVisualizer")> like IIntegratedVisualizer if typename != "" {
            parameters:
                @display("p=200,600");
        }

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
