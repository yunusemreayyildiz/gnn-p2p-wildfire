package wildfire.routing;

// --- Controlled Flooding Routing Protocol ("flooding") ---
// * Broadcasts MESH_DATA bounded by TTL, duplicate cache, and rebroadcast probability.
// * Uses lightweight sink beacons strictly to populate hop_to_sink telemetry (parentId stays -1).

simple FloodingRoutingApp extends BaseMeshRoutingApp
{
    parameters:
        double rebroadcastProb = default(0.5);          //Probability (0..1] that a sensor forwards a newly seen packet
        double beaconInterval @unit(s) = default(300s); //Periodic sink/gradient beacon interval for hop_to_sink
        double beaconJitter @unit(s) = default(30s);    //Random jitter around beaconInterval
        @class(wildfire::FloodingRoutingApp);
}
