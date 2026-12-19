package wildfire.routing;

// --- Default Routing Module for MeshLoRaNode ---
// * Used to verify that LoRa NIC, MAC and radio layers can successfully pass packets.
// * Default module to test layers before implementing full routing and clustering logic.

simple SmokeTestApp like IMeshApp
{
    parameters:
        int nodeId;
        string role = default("sensor");
        double failTime @unit(s) = default(-1s);
        int sourceNodeId = default(3);
        int sinkNodeId = default(0);
        double sendInterval @unit(s) = default(60s);
        double firstSendTime @unit(s) = default(10s);
        int maxHops = default(8); //ttl value
        int payloadBytes @unit(B) = default(16B);
        string logFile = default("results/smoke_test_metrics.csv"); //File path to write test results
        @class(wildfire::SmokeTestApp);
    gates:
        input lowerLayerIn;
        output lowerLayerOut;
}
