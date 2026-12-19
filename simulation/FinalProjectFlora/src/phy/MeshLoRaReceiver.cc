#include "MeshLoRaReceiver.h"

namespace wildfire {

Define_Module(MeshLoRaReceiver);

//Register global OMNeT++ signal ID for collisions
simsignal_t MeshLoRaReceiver::meshCollisionSignal = cComponent::registerSignal("meshCollision");

void MeshLoRaReceiver::initialize(int stage)
{
    flora::LoRaReceiver::initialize(stage);
    if (stage == INITSTAGE_LOCAL) {
        //Reset collision counter at simulation start
        meshNumCollisions = 0;
    }
}

void MeshLoRaReceiver::finish()
{
    //Save collision count to OMNeT++ scalar result file (.sca)
    recordScalar("meshNumCollisions", meshNumCollisions);
    flora::LoRaReceiver::finish();
}

bool MeshLoRaReceiver::computeIsReceptionAttempted(const inet::physicallayer::IListening *listening,
                                                   const inet::physicallayer::IReception *reception,
                                                   inet::physicallayer::IRadioSignal::SignalPart part,
                                                   const inet::physicallayer::IInterference *interference) const
{
    //Reuse FLoRa's capture-effect & timing collision check without casting MAC to LoRaMac
    if (isPacketCollided(reception, part, interference)) {
        meshNumCollisions++;
        const_cast<MeshLoRaReceiver *>(this)->emit(meshCollisionSignal, true);
        return false; //Discard collided reception
    }
    return true; //No collision; attempt decoding
}

}
