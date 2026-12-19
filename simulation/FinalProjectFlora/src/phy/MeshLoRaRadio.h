#ifndef WILDFIRE_PHY_MESHLORARADIO_H_
#define WILDFIRE_PHY_MESHLORARADIO_H_

#include "LoRa/LoRaRadio.h"

// --- Custom LoRa Radio Transceiver ---
// * Basic custom implementation of radio mode.
// * Adapts FLoRa's LoRaRadio for multi-hop P2P mesh networking.
// * Initializes LoRa PHY parameters from NED instead of SimpleLoRaApp.
// * Transmits outgoing packet to MeshLoRaMedium and passes incoming packet to MeshLoRaReceiver

namespace wildfire {

class MeshLoRaRadio : public flora::LoRaRadio
{
  protected:
    //Radio shutdown state
    bool nodeDead = false; //True after shutdownRadio() is called; drops all future TX/RX activity

  protected:
    //Reads initial LoRa PHY parameters from NED during INITSTAGE_LOCAL.
    virtual void initialize(int stage) override;

    //Handles internal radio timers (switches, TX end, RX end); ignores/cleans timers if dead.
    virtual void handleSelfMessage(cMessage *message) override;

    //Handles configuration commands from upper layers; discards them if radio is dead.
    virtual void handleUpperCommand(cMessage *command) override;

    //Handles outgoing frames from the MAC layer; drops them if radio is dead.
    virtual void handleUpperPacket(Packet *packet) override;

    //Handles incoming wireless signals from LoRaMedium; drops them if radio is dead.
    virtual void handleSignal(WirelessSignal *signal) override;

  public:
    MeshLoRaRadio() = default;
    virtual ~MeshLoRaRadio() = default;

    //Immediately powers off the radio and safely aborts any ongoing TX/RX timers.
    void shutdownRadio();

    //Returns true if the radio has been permanently shut down.
    bool isRadioDead() const { return nodeDead; }

    //Changes radio mode (OFF/SLEEP/RX/TX); prevents turning a dead radio back on.
    virtual void setRadioMode(RadioMode newRadioMode) override;
};

}

#endif
