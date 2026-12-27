import collections
import socket
import time
import unittest
from zeroduel.invite import Room, Endpoint
from zeroduel.peer import Peer
from zeroduel.rendezvous import (Server, Client, Pairing, WIRE, REQUEST, REGISTER, CHALLENGE, MATCH,
                                 encode, decode, invite, parse_invite)

class Clock:
    def __init__(self):self.t=100.0
    def __call__(self):return self.t

class Network:
    """In-memory UDP NAT model: no real packets or port probing.
    EIM: reuse public port for every destination. APDM: new random-like port per tuple.
    EIF: any source may enter an existing mapping. APDF: only a destination already contacted.
    Simulates independent mapping/filtering (RFC 4787). Not actual carrier equipment.
    """
    def __init__(self, server, clock, drop_match=False):
        self.server, self.clock = server, clock
        self.pairing = Pairing()
        self.mapping = {}
        self.server_requests = 0
        self.direct_packets = 0
        self.drop_match=drop_match

    def deliver(self, source, dest, wire):
        if dest == self.server:
            self.server_requests += 1
            for to, response in self.pairing.receive(wire, source, self.clock()):
                if self.drop_match and decode(response)[0] == MATCH and decode(response)[1] == 1:
                    self.drop_match=False
                    continue
                self.deliver(self.server, to, response)
            return
        if source != self.server:
            self.direct_packets += 1
        if dest in self.mapping:
            sock, permitted = self.mapping[dest]
            if sock.filter == "EIF" or source in permitted:
                sock.inbox.append((wire, source.socket_addr))

class NatSocket:
    def __init__(self, net, public, local, mapping="EIM", filtering="APDF"):
        self.net,self.public,self.local = net,public,local
        self.mapping_type,self.filter = mapping,filtering
        self.maps={}
        self.inbox=collections.deque()
    def getsockname(self):return (self.local, 50000)
    def sendto(self,wire,addr):
        dest=Endpoint.from_addr(addr)
        key=None if self.mapping_type=="EIM" else dest
        if key not in self.maps:
            # New ports distinct from mappings to other destinations.
            external=Endpoint(self.public, 40000 + 7*len(self.maps))
            self.maps[key]=(external,set())
            self.net.mapping[external]=(self,self.maps[key][1])
        external,permitted=self.maps[key]
        permitted.add(dest)
        self.net.deliver(external,dest,wire)
    def recvfrom(self,n):
        if not self.inbox:raise BlockingIOError
        data,addr=self.inbox.popleft()
        return data[:n],addr
    def close(self):pass

def simulated_pair(a_mapping, a_filter, b_mapping, b_filter, drop_match=False):
    clock=Clock(); service=Endpoint("192.0.2.1",33333);net=Network(service,clock,drop_match);room=Room.create()
    a=Peer(room,0,sockets={4:NatSocket(net,"198.51.100.2","10.0.0.2",a_mapping,a_filter)},clock=clock)
    b=Peer(room,1,sockets={4:NatSocket(net,"203.0.113.2","10.0.1.2",b_mapping,b_filter)},clock=clock)
    for p in (a,b):p.rendezvous=Client(p,service)
    for _ in range(1200):
        a.tick();b.tick();clock.t+=.01
        if a.state==b.state=="connected":break
    return clock,net,a,b

class RendezvousTests(unittest.TestCase):
    def test_invite_roundtrip(self):
        room=Room.create()
        self.assertEqual(room,parse_invite(invite(room)))
        self.assertEqual(len(invite(room)),68)

    def test_cookies_source_bound_and_bounded(self):
        pair=Pairing(secret=bytes(32),max_rooms=1)
        a=Endpoint("192.0.2.2",12345);b=Endpoint("198.51.100.3",12345)
        tag=b"a"*16;nonce=b"b"*16
        request=encode(REQUEST,0,tag,nonce)
        returned=pair.receive(request,a,100)
        self.assertEqual(len(returned),1)
        _,challenge=returned[0]
        self.assertEqual(len(challenge),len(request))
        cookie=decode(challenge)[4]
        self.assertEqual(pair.receive(encode(REGISTER,0,tag,nonce,cookie),b,100),[])
        self.assertEqual(len(pair.rooms),0)
        pair.receive(encode(REGISTER,0,tag,nonce,cookie),a,100)
        self.assertEqual(len(pair.rooms),1)
        self.assertEqual(pair.receive(b"ZD01"+bytes(85),a,100),[])
        self.assertEqual(pair.receive(encode(REGISTER,0,tag,nonce,cookie),a,170),[])
        pair.gc(192)
        self.assertEqual(len(pair.rooms),0)

    def test_actual_udp_then_server_offline(self):
        # Real kernel UDP sockets; no NAT, loopback only. Stop rendezvous before game messages.
        srv=Server(Endpoint("127.0.0.1",33347),ephemeral=True)
        service=Endpoint.from_addr(srv.sock.getsockname())
        room=Room.create()
        a=Peer(room,0,families=(4,),binds={4:"127.0.0.1"})
        b=Peer(room,1,families=(4,),binds={4:"127.0.0.1"})
        a.rendezvous=Client(a,service);b.rendezvous=Client(b,service)
        try:
            deadline=time.monotonic()+5
            while time.monotonic()<deadline and not a.state==b.state=="connected":
                a.tick();b.tick();srv.step();time.sleep(.002)
            self.assertEqual((a.state,b.state),("connected","connected"))
            self.assertEqual((a.rendezvous.sent,b.rendezvous.sent),(2,2))
            self.assertEqual(srv.pairing.stats["received"],4)
            srv.close()
            a.send_reliable(b"direct-A");b.send_reliable(b"direct-B")
            got_a=[];got_b=[]
            until=time.monotonic()+2
            while time.monotonic()<until and (not got_a or not got_b):
                got_a += [e.data for e in a.tick() if e.kind=="reliable"]
                got_b += [e.data for e in b.tick() if e.kind=="reliable"]
                time.sleep(.002)
            self.assertEqual((got_a,got_b),([b"direct-B"],[b"direct-A"]))
            self.assertEqual((a.rendezvous.sent,b.rendezvous.sent),(2,2))
        finally:
            srv.close();a.close();b.close()

    def test_eim_strict_filter_both_sides(self):
        _,net,a,b=simulated_pair("EIM","APDF","EIM","APDF")
        self.assertEqual((a.state,b.state),("connected","connected"))
        self.assertEqual(net.server_requests,4)
        self.assertEqual((a.rendezvous.sent,b.rendezvous.sent),(2,2))

    def test_asymmetric_mapping_permissive_peer(self):
        _,net,a,b=simulated_pair("APDM","APDF","EIM","EIF")
        self.assertEqual((a.state,b.state),("connected","connected"))
        self.assertEqual(net.server_requests,4)

    def test_dropped_match_retries_before_connect(self):
        clock,net,a,b=simulated_pair("EIM","APDF","EIM","APDF",True)
        self.assertEqual((a.state,b.state),("connected","connected"))
        self.assertEqual((a.rendezvous.sent,b.rendezvous.sent),(2,3))
        self.assertEqual(net.server_requests,5)

    def test_dual_dependent_mapping_fails(self):
        _,net,a,b=simulated_pair("APDM","APDF","APDM","APDF")
        self.assertNotEqual((a.state,b.state),("connected","connected"))
        self.assertGreaterEqual(net.server_requests,4)
        self.assertLessEqual(net.server_requests,12)
        self.assertIsNotNone(a.rendezvous.matched)
        self.assertIsNotNone(b.rendezvous.matched)

if __name__=="__main__":unittest.main()
