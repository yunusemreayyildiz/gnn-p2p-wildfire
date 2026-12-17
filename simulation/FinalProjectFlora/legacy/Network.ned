package src;

simple Node
{
    parameters:
        int address;
        double x @unit(m);
        double y @unit(m);
        double range @unit(m) = default(100m);
	gates:
	    input radioIn @directIn;
}

network Network
{
    parameters:
        @display("bgb=500,500;bgu=m;bgg=50,2,grey90");
	submodules:
		node[8]: Node {
			address = index;
			@display("i=misc/node,gray");
		}
}