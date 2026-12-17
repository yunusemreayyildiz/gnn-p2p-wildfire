import inet.common.INETDefs;
import inet.common.packet.chunk.Chunk;
namespace wildfire;

// --- Packet Types & Packet Structure ---
// * Implements node communication types with purposes like (discovery, data transmission, state approvals...)
// * Packets include specific data to be sent or state to be updated

enum MeshMsgType {
    MESH_DATA = 1;          //Application data like temperature, battery
    MESH_BEACON = 2;        //Periodic discovery message
    MESH_CLUSTER_ADV = 3;   //Broadcast as Cluster Head so other nodes can request to join to cluster
    MESH_CLUSTER_JOIN = 4;  //Node request to join a specific cluster
    MESH_ACK = 5;           //Acknowledgment message confirming a packet has been received
}

class MeshPacket extends inet::FieldsChunk {
    int msgType @enum(MeshMsgType) = MESH_DATA; //Type or role of the packet
    int originNodeId = -1;   //Original node that first generated the packet
    int srcNodeId = -1;      //Previous node which forwarded the packet (previous hop)
    int nextHopId = -1;      // -1 for broadcasting
    int destNodeId = -1;     // -1 for any sink / broadcasting
    int seqId = 0;
    int hopCount = 0;
    int ttl = 16;                //Time to Live (max allowed hops before dropping the packet)
    simtime_t creationTime = 0;
    int senderHopToSink = -1;
    double metric = 0.0;
    bool isFinalCH = false;
}
