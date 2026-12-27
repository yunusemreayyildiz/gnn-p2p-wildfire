package wildfire.routing;

// --- Gradient / RPL-Like Tree Routing Protocol ("tree") ---
// * Sinks broadcast periodic MESH_BEACONs to build a multi-hop gradient tree.
// * Each sensor picks one parent_id (lowest hop, preferring strong RSSI with hysteresis)
// *   and forwards MESH_DATA via unicast eliminating nearby duplicate broadcast storms.
// * Automatically re-selects a backup parent when fire kills or smoke degrades the current parent.

simple TreeRoutingApp extends BaseMeshRoutingApp
{
    parameters:
        double beaconInterval @unit(s) = default(300s); //Periodic tree-maintenance beacon interval
        double beaconJitter @unit(s) = default(30s);    //Random jitter around beaconInterval
        double minParentRssiDbm = default(-126.0);      //Preferred RSSI threshold for parent selection
        double hysteresisRssiDb = default(3.0);         //Extra dB needed to switch away from current parent
        @class(wildfire::TreeRoutingApp);
}
