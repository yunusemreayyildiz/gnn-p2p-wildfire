#include "MeshLoRaRadio.h"

namespace wildfire {

Define_Module(MeshLoRaRadio);

void MeshLoRaRadio::initialize(int stage)
{
    flora::LoRaRadio::initialize(stage);
    if (stage == INITSTAGE_LOCAL) {
        //Read LoRa PHY parameters from NED/INI so we don't depend on SimpleLoRaApp
        loRaTP = par("initialLoRaTP").doubleValueInUnit("dBm");
        loRaCF = inet::units::values::Hz(par("initialLoRaCF").doubleValueInUnit("Hz"));
        loRaSF = par("initialLoRaSF").intValue();
        loRaBW = inet::units::values::Hz(par("initialLoRaBW").doubleValueInUnit("Hz"));
        loRaCR = par("initialLoRaCR").intValue();
        loRaUseHeader = par("initialLoRaUseHeader").boolValue();
    }
}

void MeshLoRaRadio::shutdownRadio()
{
    Enter_Method("shutdownRadio");
    //Avoid shutting down twice
    if (nodeDead)
        return;
    nodeDead = true;

    //Cancel any pending mode switch so setRadioMode(OFF) won't throw an exception
    if (switchTimer && switchTimer->isScheduled()) {
        cancelEvent(switchTimer);
        radioMode = previousRadioMode;
        nextRadioMode = previousRadioMode;
    }

    //Abort any transmission or reception currently mid-air
    if (transmissionTimer && transmissionTimer->isScheduled())
        abortTransmission();
    if (receptionTimer != nullptr)
        abortReception(receptionTimer);

    //Power off the radio hardware permanently
    flora::LoRaRadio::setRadioMode(IRadio::RADIO_MODE_OFF);
}

void MeshLoRaRadio::setRadioMode(RadioMode newRadioMode)
{
    Enter_Method("setRadioMode");
    //Ignore requests to turn the radio back on after shutdown
    if (nodeDead && newRadioMode != IRadio::RADIO_MODE_OFF)
        return;
    flora::LoRaRadio::setRadioMode(newRadioMode);
}

void MeshLoRaRadio::handleSelfMessage(cMessage *message)
{
    //Delete lingering reception timers safely if node died while a signal was in progress
    if (nodeDead) {
        if (isReceptionTimer(message))
            delete message;
        return;
    }
    flora::LoRaRadio::handleSelfMessage(message);
}

void MeshLoRaRadio::handleUpperCommand(cMessage *command)
{
    //Discard upper-layer commands on a dead node to avoid memory leaks
    if (nodeDead) {
        delete command;
        return;
    }
    flora::LoRaRadio::handleUpperCommand(command);
}

void MeshLoRaRadio::handleUpperPacket(Packet *packet)
{
    //Drop outgoing packets from MAC if radio is already dead
    if (nodeDead) {
        delete packet;
        return;
    }
    flora::LoRaRadio::handleUpperPacket(packet);
}

void MeshLoRaRadio::handleSignal(WirelessSignal *signal)
{
    //Ignore incoming air signals on a dead node to avoid crashes or leaks
    if (nodeDead) {
        delete signal;
        return;
    }
    flora::LoRaRadio::handleSignal(signal);
}

}
