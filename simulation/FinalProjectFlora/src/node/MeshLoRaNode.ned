package wildfire.node;

import inet.mobility.static.StationaryMobility;
import inet.networklayer.common.InterfaceTable;
import wildfire.routing.IMeshApp;

// --- LoRa Network Device (Node) ---
// * Defines and connects internal modules of Node

module MeshLoRaNode
{
    parameters:
        int nodeId;
        string role = default("sensor"); //Role of node in network | Options: "sensor", "sink"
        double failTime @unit(s) = default(-1s); //The exact time node will fail, -1 for (always alive).
        @networkNode(); //Marks that this is a complete network device on network like (host, router, switch etc.)
        *.interfaceTableModule = default(absPath(".interfaceTable"));
        mobility.initFromDisplayString = false; //Avoids drawing node according to their display coordinates
        @display("i=misc/node,#16a34a,60;is=vs"); //Compact icon size so zoomed-out maps stay readable
    gates:
        input radioIn @directIn;
    submodules:
        //Module for creating and accessing interfaces like (Ethernet, Wi-Fi, loopback, PPP etc.)
        interfaceTable: InterfaceTable {
            @display("p=50,50");
        }

        //Module for keeping device at a fixed position
        mobility: StationaryMobility {
            @display("p=50,130");
        }

		//Registry of custom Network Interface Card
        LoRaNic: MeshLoRaNic {
            parameters:
                mac.nodeId = parent.nodeId;
                @display("p=150,200");
        }

		//The brain of node (processing, routing implementation etc.)
        app: <default("wildfire.routing.SmokeTestApp")> like IMeshApp {
            parameters:
                nodeId = parent.nodeId;
                role = parent.role;
                failTime = parent.failTime;
                @display("p=150,80");
        }
    //Data flow inside node
    connections allowunconnected:
        // INCOMING | radioIn -> LoRaNic.radioIn -> LoRaNic.upperLayerOut -> app.lowerLayerIn -> app.lowerLayerOut -> LoRaNic.upperLayerIn | OUTGOING
        app.lowerLayerOut --> LoRaNic.upperLayerIn;
        LoRaNic.upperLayerOut --> app.lowerLayerIn;
        radioIn --> LoRaNic.radioIn;
}
