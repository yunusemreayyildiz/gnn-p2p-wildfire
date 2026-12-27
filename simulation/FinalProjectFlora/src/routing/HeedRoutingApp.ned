package wildfire.routing;

// --- Energy & Link-Aware Clustering Protocol ("heed_like") ---
// * Periodically elects Cluster Heads (CHs) based on residual battery energy and link quality.
// * Cluster members send MESH_DATA unicast to their chosen CH; CHs relay multi-hop toward sinks.
// * Uses MeshPacket fields (MESH_CLUSTER_ADV, MESH_CLUSTER_JOIN, metric, isFinalCH).

simple HeedRoutingApp extends BaseMeshRoutingApp
{
    parameters:
        double beaconInterval @unit(s) = default(300s);       //Periodic sink-gradient beacon interval
        double beaconJitter @unit(s) = default(30s);          //Random jitter around beaconInterval
        double clusterRoundInterval @unit(s) = default(600s); //Interval between CH re-election rounds
        double chContentionWindow @unit(s) = default(20s);    //Backoff window (high-score nodes advertise first)
        double firstClusterRound @unit(s) = default(35s);     //First CH election after initial gradient setup
        double energyWeight = default(0.6);                   //Weight for residual battery ratio [0..1]
        double linkWeight = default(0.4);                     //Weight for normalized RSSI link quality [0..1]
        @class(wildfire::HeedRoutingApp);
}
