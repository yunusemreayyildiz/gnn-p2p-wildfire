enum PacketType{
	DISCOVERY_BROADCAST = 1;
	ACK_REPLY = 2;
};

packet IoTPacket{
    int type @enum(PacketType);
    int srcAddr;
    int destAddr;
    int seqId;
}