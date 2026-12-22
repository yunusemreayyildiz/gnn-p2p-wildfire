package wildfire.mac;

import inet.linklayer.base.MacProtocolBase;
import inet.linklayer.contract.IMacProtocol;

// --- Custom P2P LoRa MAC Module ---
// * Replaces FLoRa's LoRaWAN Class A MAC with an always-listening P2P mesh MAC.
// * Sits between aplication layer (for example, SmokeTestApp) and physical layers (MeshLoRaReceiver, MeshLoRaRadio...)
// * Handles packet framing and addressing, channel access, duty-cycle enforcement and battery tracking.

simple MeshLoRaMac extends MacProtocolBase like IMacProtocol
{
    parameters:
        string radioModule = default("^.radio");     //Relative path to sibling MeshLoRaRadio inside LoRaNic
        string address = default("auto");            //"auto" derives a deterministic MAC from nodeId
        int nodeId = default(-1);                    //Node ID passed down from MeshLoRaNode
        int headerLength @unit(B) = default(8B);     //LoRaMacFrame header size in bytes
        double bitrate @unit(bps) = default(1760bps); //Nominal SF9 bitrate reported to INET InterfaceTable
        double dutyCycle = default(0.01);            //EU868 TX duty cycle (0.01 = 1% max airtime; <=0 disables)
        double backoffMin @unit(s) = default(0.05s); //Min random jitter before TX
        double backoffMax @unit(s) = default(0.5s);  //Max random jitter before TX
        int maxBackoffAttempts = default(5);         //Max retries when channel is busy before congestion drop
        double batteryInitJ @unit(J) = default(2000J); //Starting battery energy (matches D1.csv)
        double supplyVoltageV = default(3.3);        //SX1276 supply voltage (Volts)
        double txCurrentMa = default(44.0);          //TX current draw at 14 dBm (mA)
        double rxCurrentMa = default(9.7);           //Active RX current draw (mA)
        double cadIdlePowerMw = default(0.15);       //Low-power CAD idle listening baseline (mW)
        bool enableVisualStateColors = default(true); //Dynamically color node icons by TX/RX/IDLE/DEAD state in Qtenv
        bool enableVisualStateLabels = default(true); //Show compact TX/RX/DEAD/SINK label above nodes in Qtenv
        bool enableTxRangeRing = default(true);       //Draw a live communication-range ring around TX nodes in Qtenv
        double txVisualRange @unit(m) = default(3700m); //Radius of the live TX ring (matches deterministic SF9 range)
        double rxVisualHoldTime @unit(s) = default(0.25s); //How long a decoded RX cyan flash stays visible in Qtenv
        @class(wildfire::MeshLoRaMac);
}
