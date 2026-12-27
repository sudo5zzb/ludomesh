"""Packet-level model with an explicit outbound-only mapping lifetime.
All maps, addresses and packets are synthetic; no network scanning or provider traffic.
"""
import collections,random,unittest,heapq
from zeroduel import Peer,Room,Endpoint
from zeroduel.rendezvous import Race,Pairing
from zeroduel.lockstep import Lockstep
from test_rendezvous import Clock
from zeroduel.nat64 import embed
from zeroduel.stun import Probe,mapped_response
from zeroduel.invite import encode_card,decode_card

class ExpiringNetwork:
    def __init__(self,clock,ttl=8,loss=0,seed=1,jitter=False,burst=False,stun=False):
        self.clock=clock;self.ttl=ttl;self.loss=loss;self.rng=random.Random(seed)
        self.endpoint=Endpoint("192.0.2.1",33333);self.pairing=Pairing()
        self.active=True;self.maps={};self.requests=0;self.direct_sent=0;self.direct_loss=0
        self.jitter=jitter;self.burst=burst;self.stun=stun;self.inflight=[];self.sequence=0;self.phase=(seed%10)/10
    def deliver(self,source,dest,wire):
        if dest==self.endpoint:
            self.requests+=1
            if self.active:
                if self.stun:self.deliver(self.endpoint,source,mapped_response(wire,source))
                else:
                    for to,packet in self.pairing.receive(wire,source,self.clock()):
                        self.deliver(self.endpoint,to,packet)
            return
        if source!=self.endpoint:
            self.direct_sent+=1
            if (self.burst and (self.clock()+self.phase)%2<.5) or self.rng.random()<self.loss:self.direct_loss+=1;return
            if self.jitter:
                self.sequence+=1
                heapq.heappush(self.inflight,(self.clock()+self.rng.uniform(.012,.082),self.sequence,source,dest,wire))
                return
        self.arrive(source,dest,wire)
    def advance(self):
        self.clock.t+=.01
        while self.inflight and self.inflight[0][0]<=self.clock():
            _,_,src,dst,packet=heapq.heappop(self.inflight)
            self.arrive(src,dst,packet)
    def arrive(self,source,dest,wire):
        if dest not in self.maps:return
        sock,entry=self.maps[dest]
        if self.clock()-entry[1]>=self.ttl:
            del self.maps[dest];return
        # EIF accepts any source, but only outbound packets refresh mapping.
        sock.queue.append((wire,source.socket_addr))

class ExpiringSocket:
    def __init__(self,net,ip,private):
        self.net=net;self.ip=ip;self.private=private
        self.maps={};self.next_port=40000;self.queue=collections.deque()
    def getsockname(self):return self.private,50000
    def sendto(self,wire,addr):
        dest=Endpoint.from_addr(addr)
        old=self.maps.get(dest)
        if old is None or self.net.clock()-old[1]>=self.net.ttl:
            if old:self.net.maps.pop(old[0],None)
            entry=[Endpoint(self.ip,self.next_port),self.net.clock()]
            self.next_port+=1;self.maps[dest]=entry;self.net.maps[entry[0]]=(self,entry)
        else:
            entry=old;entry[1]=self.net.clock()
        self.net.deliver(entry[0],dest,wire)
    def recvfrom(self,n):
        if not self.queue:raise BlockingIOError
        packet,src=self.queue.popleft();return packet[:n],src
    def close(self):pass

def run_lanes(seed=1,loss=0,rotation=3,duration=120,jitter=False,burst=False,stun=False):
    clock=Clock();net=ExpiringNetwork(clock,loss=loss,seed=seed,jitter=jitter,burst=burst,stun=stun);room=Room.create()
    a=Peer(room,0,sockets={4:ExpiringSocket(net,"198.51.100.2","10.0.0.2")},clock=clock,experimental_lanes=True,lane_rotation=rotation)
    b=Peer(room,1,sockets={4:ExpiringSocket(net,"203.0.113.2","10.0.1.2")},clock=clock,experimental_lanes=True,lane_rotation=rotation)
    if stun:
        for p in (a,b):
            p.probe=Probe(p,[net.endpoint]);p.probe.start()
            wire,addr=p.sockets[4].recvfrom(1201);assert p.probe.consume(wire,Endpoint.from_addr(addr))
        a.add_candidates(decode_card(encode_card(room,b.probe.candidates,1),room)[2])
        b.add_candidates(decode_card(encode_card(room,a.probe.candidates,0))[2])
        net.active=False # reflection service gone even before handshake
    else:
        for p in (a,b):p.rendezvous=Race(p,[net.endpoint])
    for _ in range(2000):
        a.tick();b.tick();net.advance()
        if a.state==b.state=="connected" and a.lanes.tx and b.lanes.tx:break
    if not (a.state==b.state=="connected" and a.lanes.tx and b.lanes.tx):
        return dict(connected=False,frames=0,rotations=(0,0),service=net.requests,loss=loss,seed=seed)
    net.active=False;before=net.requests
    la,lb=Lockstep(a),Lockstep(b);start=clock.t;next_input=start
    target=int(duration*10)
    for _ in range(int((duration+25)*100)):
        for p,g in ((a,la),(b,lb)):
            for e in p.tick():g.handle(e)
            g.advance()
        if clock.t>=next_input and la.next_frame<=target and a.state==b.state=="connected":
            try:
                if la.next_frame!=lb.next_frame:raise AssertionError("input generators diverged")
                la.submit(la.next_frame%6);lb.submit((lb.next_frame*3)%6)
                next_input+=.1
            except BufferError:pass
        if la.next_frame>target:la.flush(True);lb.flush(True)
        net.advance()
        if la.arena.tick==lb.arena.tick==target and not a.pending and not b.pending:break
        if a.state=="failed" or b.state=="failed":break
    return dict(connected=True,frames=min(la.arena.tick,lb.arena.tick),target=target,hash_equal=la.arena.digest()==lb.arena.digest(),
        ledger_equal=la.ledger.digest==lb.ledger.digest,rotations=(a.lanes.rotations,b.lanes.rotations),
        service=before,game_service=net.requests-before,elapsed=round(clock.t-start,2),loss=loss,seed=seed,
        actual_direct_loss=round(net.direct_loss/max(1,net.direct_sent),4),jitter=jitter,burst=burst,stun=stun)

class TestLanes(unittest.TestCase):
    def test_directional_lease_rotation_without_server(self):
        result=run_lanes()
        self.assertEqual(result["frames"],1200,result)
        self.assertTrue(result["hash_equal"] and result["ledger_equal"],result)
        self.assertGreater(min(result["rotations"]),10,result)
        self.assertEqual(result["game_service"],0,result)
        print("DIRECTIONAL EXPIRING NAT",result,flush=True)
    def test_no_developer_node_even_before_handshake(self):
        result=run_lanes(stun=True,duration=60,jitter=True,loss=.05)
        self.assertEqual(result["frames"],600,result)
        self.assertEqual(result["service"],2,result)
        self.assertEqual(result["game_service"],0,result)
    def test_without_rotation_expires(self):
        result=run_lanes(rotation=100000,duration=30)
        self.assertTrue(result["connected"],result)
        self.assertLess(result["frames"],300,result)
        print("DIRECTIONAL WITHOUT ROTATION",result,flush=True)
    def test_directional_moderate_loss(self):
        result=run_lanes(seed=22,loss=.10,duration=30)
        self.assertEqual(result["frames"],300,result)
        self.assertTrue(result["hash_equal"],result)
        self.assertEqual(result["game_service"],0,result)

if __name__=="__main__":unittest.main()
