package wildfire.fire;

// --- Wildfire & Random Failure Controller ---
// * Reads generated fire_trace CSV files (from prepare_scenario.py) and schedules node failures.
// * Supports S0 (sudden death at t_fail_s) and S1 (gradual smoke/heat attenuation before t_fail_s).
// * Stays completely inert when fireTraceFile is empty so Phase 2 connectivity tests remain unchanged.

simple FireController
{
    parameters:
        string fireTraceFile = default("");                  //Path to D1_fire_trace_*.csv (empty = disabled)
        string degradationMode @enum("S0", "S1") = default("S0"); //S0 = sudden death, S1 = gradual smoke loss + death
        double degradationLeadTime @unit(s) = default(1800s); //How long before t_fail_s smoke starts weakening links
        double degradationStepInterval @unit(s) = default(300s); //Update step interval during the S1 attenuation ramp
        double maxSmokeAttenuationDb = default(15.0);        //Peak extra path loss (dB) just before failure in S1
        bool applyS1ToRandom = default(false);               //If false, random hardware failures skip S1 smoke ramp
        bool allowSinkFailure = default(true);               //Follow fire_trace faithfully (including sink failures)
        string eventLogFile = default("");                   //Optional CSV audit log of smoke steps and node failures
        string pathLossModule = default("^.radioMedium.pathLoss"); //Path to WildfirePathLoss submodule
        @display("i=block/control,#dc2626,50");
        @class(wildfire::FireController);
}
