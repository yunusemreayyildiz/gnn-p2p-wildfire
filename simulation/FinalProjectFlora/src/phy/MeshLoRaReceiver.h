#ifndef WILDFIRE_PHY_MESHLORARECEIVER_H_
#define WILDFIRE_PHY_MESHLORARECEIVER_H_

#include "LoRaPhy/LoRaReceiver.h"

// --- Custom LoRa Receiver (Collision Handler) ---
// * Receives radio signal from MeshLoRaRadio, drops if signal is collided else decodes it and passes it to MeshLoRaMac.
// * Subclasses FLoRa's LoRaReceiver for P2P mesh compatibility.

namespace wildfire {

class MeshLoRaReceiver : public flora::LoRaReceiver
{
  public:
    static simsignal_t meshCollisionSignal; //Signal subscribed to by MeshLoRaMac to count packet collisions

  protected:
    mutable long meshNumCollisions = 0; //Total collisions detected at this receiver

  public:
    MeshLoRaReceiver() = default;
    virtual ~MeshLoRaReceiver() = default;

    //Resets collision counter during INITSTAGE_LOCAL.
    virtual void initialize(int stage) override;

    //Records meshNumCollisions scalar at the end of the simulation.
    virtual void finish() override;

    //Checks whether an arriving signal collided with overlapping interference; returns true if packet is decodable.
    virtual bool computeIsReceptionAttempted(const inet::physicallayer::IListening *listening,
                                             const inet::physicallayer::IReception *reception,
                                             inet::physicallayer::IRadioSignal::SignalPart part,
                                             const inet::physicallayer::IInterference *interference) const override;
};

} // namespace wildfire

#endif // WILDFIRE_PHY_MESHLORARECEIVER_H_
