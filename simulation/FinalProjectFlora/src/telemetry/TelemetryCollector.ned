package wildfire.telemetry;

// --- Periodic Network Telemetry Collector ---
// * Network-wide observer that samples ONLY internal network state from each node every windowS.
// * Never accesses FireController or WildfirePathLoss (prevents fire-feature leakage for RQ2).
// * Completely inert when enabled == false or outputFile is empty.

simple TelemetryCollector
{
    parameters:
        double windowS @unit(s) = default(300s); //Aggregation window length ending at each sample time t
        string outputFile = default("");         //Staging CSV output path (empty disables sampling)
        bool enabled = default(true);            //Master toggle for telemetry export
        @display("i=block/table");
        @class(wildfire::TelemetryCollector);
}
