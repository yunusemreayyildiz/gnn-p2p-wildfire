package wildfire.simulations;

import flora.LoRaPhy.LoRaMedium;
import inet.visualizer.contract.IIntegratedVisualizer;
import wildfire.fire.FireController;
import wildfire.node.MeshLoRaNode;
import wildfire.telemetry.TelemetryCollector;

// --- Marmaris 239-Node Wildfire Mesh Network ---
// * Full-scale P2P LoRa sensor network built from the Marmaris 2021 D1 deployment.
// * Node positions, roles, radio settings and battery values come from generated INI files.
// * Uses FLoRa's LoRaMedium paired with our custom 3D WildfirePathLoss model.

network WildfireMeshNetwork
{
    parameters:
        int numNodes = default(239);        //Number of sensor and sink nodes in the deployment
        double areaWidth @unit(m) = default(17940m);  //Local X extent in meters (UTM easting span)
        double areaHeight @unit(m) = default(18800m); //Local Y extent in meters (UTM northing span)
        @display("bgb=17940,18800;bgu=m");  //17.94 km x 18.80 km playground in meters
    submodules:

        //INET canvas visualizer for decoded hop arrows and optional signal rings in Qtenv
        visualizer: <default("IntegratedCanvasVisualizer")> like IIntegratedVisualizer if typename != "" {
            parameters:
                @display("p=300,1200");
        }

        //Shared wireless medium carrying LoRa signals between all nodes
        radioMedium: LoRaMedium {
            parameters:
                pathLoss.typename = "wildfire.phy.WildfirePathLoss"; //3D log-distance + shadowing path loss
                @display("p=300,300");
        }

        //Dynamic wildfire / random failure coordinator (inert when fireTraceFile is empty)
        fireController: FireController {
            parameters:
                @display("p=300,2100");
        }

        //Periodic internal network telemetry sampler (inert when outputFile is empty)
        telemetryCollector: TelemetryCollector {
            parameters:
                @display("p=300,3000");
        }

        //Array of sensor/sink nodes configured by Topology_D1 in simulation/data_in/D1_topology.ini
        node[numNodes]: MeshLoRaNode {
            parameters:
                nodeId = index; //Assign nodeId 0..numNodes-1
        }
}
