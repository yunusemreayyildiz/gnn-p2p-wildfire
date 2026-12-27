package wildfire.routing;

// --- Shared Base Module for Mesh Routing Protocols ---
// * Provides all-sensor periodic traffic generation, neighbor table tracking,
// *   bounded duplicate suppression, signal-metric extraction, sink delivery logging,
// *   and FireController lifecycle shutdown handling (IMeshLifecycle).
// * Extended by FloodingRoutingApp, TreeRoutingApp, and HeedRoutingApp.

simple BaseMeshRoutingApp like IMeshApp
{
    parameters:
        int nodeId;
        string role = default("sensor");                  //"sensor" or "sink"
        double failTime @unit(s) = default(-1s);          //Optional self-fail timer (-1 = controlled by FireController)
        double dataInterval @unit(s) = default(1200s);    //Per-sensor packet generation interval (1 pkt / 20 min)
        double dataStartMin @unit(s) = default(60s);      //Earliest first data TX (allows initial tree/cluster setup)
        double dataStartMax @unit(s) = default(360s);     //Latest first data TX (staggers 238 sensors)
        int maxHops = default(20);                        //Initial TTL bound on every MESH_DATA packet
        int payloadBytes @unit(B) = default(16B);         //Application payload size in bytes
        double neighborTimeout @unit(s) = default(750s);  //Evict silent/dead neighbors after ~2.5 beacon intervals
        int seenCacheMaxSize = default(2000);             //Bounded FIFO duplicate-cache size for 168 h runs
        string summaryLogFile = default("");              //Optional CSV log of sink-delivered packets
        @class(wildfire::BaseMeshRoutingApp);
    gates:
        input lowerLayerIn;
        output lowerLayerOut;
}
