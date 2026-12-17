package wildfire.routing;

// --- Default Node Structure Interface ---
// * Defines default node parameters

moduleinterface IMeshApp
{
    parameters:
        int nodeId;
        string role;
        double failTime @unit(s);
        @display("i=block/app");
    gates:
        input lowerLayerIn;
        output lowerLayerOut;
}
