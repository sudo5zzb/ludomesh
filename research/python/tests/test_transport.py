import heapq, random, socket, struct, time, unittest
from collections import deque
from zeroduel import Room,Peer,Endpoint,encode_card,decode_card
from zeroduel.peer import ReplayWindow,REL,encode_inputs,decode_inputs
from zeroduel.lockstep import Lockstep
from zeroduel.gateway import pcp_request,parse_pcp,pmp_request,parse_pmp_address,parse_pmp_map,as_v6

class Clock:
    def __init__(self):self.t=0
    def __call__(self):return self.t

class Sim:
    """Simulated packet transit between the two endpoint sockets, not a relay service."""
    def __init__(self,seed=19,loss=.25,duplicate=.12):
        self.clock=Clock();self.rng=random.Random(seed);self.loss=loss;self.duplicate=duplicate
        self.sockets={};self.inflight=[];self.order=0;self.sent=0;self.dropped=0;self.duplicates=0;self.allowed=set();self.blackhole=set()
    def socket(self,addr):
        sock=SimSocket(self,addr);self.sockets[addr]=sock;self.allowed.add(addr);return sock
    def deliver(self,src,dst,data):
        assert dst in self.allowed, f"unexpected target {dst}"  # zero external traffic
        self.sent+=1
        if src in self.blackhole or dst in self.blackhole or self.rng.random()<self.loss:self.dropped+=1;return
        copies=2 if self.rng.random()<self.duplicate else 1
        for i in range(copies):
            if i:self.duplicates+=1
            self.order+=1
            delay=self.rng.uniform(.012,.082)+(.05 if i else 0)
            heapq.heappush(self.inflight,(self.clock.t+delay,self.order,src,dst,data))
    def advance(self,dt=.005):
        self.clock.t+=dt
        while self.inflight and self.inflight[0][0]<=self.clock.t:
            _,_,src,dst,data=heapq.heappop(self.inflight)
            if dst in self.sockets:self.sockets[dst].incoming.append((data,src))
    def rebind(self,sock,new):
        self.sockets.pop(sock.addr,None);sock.addr=new;self.sockets[new]=sock;self.allowed.add(new)

class SimSocket:
    def __init__(self,net,addr):self.net=net;self.addr=addr;self.incoming=deque()
    def getsockname(self):return self.addr
    def sendto(self,data,addr):self.net.deliver(self.addr,addr,data);return len(data)
    def recvfrom(self,n):
        if not self.incoming:raise BlockingIOError()
        data,src=self.incoming.popleft();return data[:n],src
    def close(self):pass

def real_pair(version=4):
    ip="127.0.0.1" if version==4 else "::1"; room=Room.create()
    a=Peer(room,0,families=(version,),binds={version:ip})
    b=Peer(room,1,families=(version,),binds={version:ip})
    b.add_candidates([Endpoint(ip,a.port)])
    return a,b

class TestDirect(unittest.TestCase):
    def real_transport(self,version):
        a,b=real_pair(version)
        try:
            received=[];snap=[]
            end=time.monotonic()+5
            sent=False
            while time.monotonic()<end:
                ae=a.tick();be=b.tick()
                received += [x.data for x in be if x.kind=="reliable"]
                snap += [x.data for x in ae if x.kind=="snapshot"]
                if not sent and a.state==b.state=="connected":
                    a.send_reliable(b"ready");a.send_reliable(b"fire")
                    b.send_snapshot(b"position");sent=True
                if received==[b"ready",b"fire"] and snap==[b"position"] and not a.pending:break
                time.sleep(.004)
            self.assertTrue(sent);self.assertEqual(received,[b"ready",b"fire"]);self.assertEqual(snap,[b"position"]);self.assertFalse(a.pending)
        finally:a.close();b.close()
    def test_real_ipv4(self):self.real_transport(4)
    def test_real_ipv6(self):self.real_transport(6)
    def test_invite(self):
        room=Room.create();eps=[Endpoint("127.0.0.1",34567),Endpoint("2001:db8::1",34567)]
        r,role,c=decode_card(room.card(eps))
        self.assertEqual((r,role,c),(room,0,eps))
        code=encode_card(room,eps,1)
        self.assertEqual(decode_card(code,room),(room,1,eps))
        with self.assertRaises(ValueError):decode_card(code,Room.create())
        with self.assertRaises(ValueError):decode_card(code[:-5]+"abcde",room)
        with self.assertRaises(ValueError):Endpoint.parse("localhost:3000")
    def test_replay_window(self):
        w=ReplayWindow();self.assertTrue(w.accept(3));self.assertTrue(w.accept(1));self.assertFalse(w.accept(1))
        self.assertTrue(w.accept(9999));self.assertFalse(w.accept(3))
    def test_weak_network_and_migration(self):
        net=Sim();aa=("192.0.2.1",1111);bb=("198.51.100.2",2222);sa=net.socket(aa);sb=net.socket(bb)
        room=Room.create();a=Peer(room,0,sockets={4:sa},clock=net.clock);b=Peer(room,1,sockets={4:sb},clock=net.clock)
        a.add_candidates([Endpoint(*bb)]);b.add_candidates([Endpoint(*aa)])
        connected_at=None;arrivals=[];last=-1;snaps=0;total=100;sending=0;rel_times={};latencies=[]
        for i in range(6000):
            ae=a.tick();be=b.tick()
            for e in be:
                if e.kind=="reliable":
                    x=int(e.data);arrivals.append(x);latencies.append(net.clock.t-rel_times[x])
                elif e.kind=="snapshot":
                    x=int(e.data);self.assertGreater(x,last);last=x;snaps+=1
            if a.state==b.state=="connected":
                if connected_at is None:connected_at=net.clock.t
                if sending<total and i%5==0:
                    try:a.send_reliable(str(sending).encode());rel_times[sending]=net.clock.t;sending+=1
                    except BufferError:pass
                if i%3==0:a.send_snapshot(str(i).encode())
            if sending==total and len(arrivals)==total and not a.pending and last>1000:break
            net.advance()
        self.assertIsNotNone(connected_at)
        self.assertEqual(arrivals,list(range(total)));self.assertGreater(snaps,50)
        self.assertGreater(a.stats["retransmit"],0);self.assertFalse(a.pending)
        # Fresh authenticated packet from peer's new address: challenge then rebind.
        new=("198.51.100.2",9999);net.rebind(sb,new)
        got=[]
        b.send_reliable(b"after-rebind")
        for _ in range(1600):
            got += [e.data for e in a.tick() if e.kind=="reliable"]
            b.tick();net.advance()
            if got and not b.pending:break
        self.assertEqual(a.active,Endpoint(*new));self.assertEqual(got,[b"after-rebind"])
        self.assertEqual(a.stats["path_changes"],1)
        p=sorted(latencies)
        print(f"WEAKNET seed=19 simulated-loss={net.dropped/net.sent:.1%} sent={net.sent} duplicated={net.duplicates} elapsed={net.clock.t:.3f}s handshake={connected_at:.3f}s reliable={len(arrivals)}/100 p95={p[94]*1000:.0f}ms snapshots={snaps} retransmits={a.stats['retransmit']} migration=OK",flush=True)
        # tampered packet does not deliver; duplicate authentic packet delivered once
        wire=b._packet(REL,struct.pack("!Q",b.next_send)+b"only-once")
        wrong=wire[:-1]+bytes([wire[-1]^1]);prev=a.stats["auth_fail"]
        sa.incoming.extend([(wrong,new),(wire,new),(wire,new)])
        events=a.tick()
        self.assertEqual([e.data for e in events if e.kind=="reliable"],[b"only-once"])
        self.assertEqual(a.stats["auth_fail"],prev+1)
        self.assertGreater(a.stats["duplicate"],0)


    def test_dual_path_failover(self):
        net=Sim(seed=72,loss=.12,duplicate=.08)
        aa=("192.0.2.1",1111);bb=("198.51.100.2",2222)
        av6=("2001:db8::1",1111,0,0);bv6=("2001:db8::2",2222,0,0)
        r=Room.create()
        a=Peer(r,0,sockets={4:net.socket(aa),6:net.socket(av6)},clock=net.clock)
        b=Peer(r,1,sockets={4:net.socket(bb),6:net.socket(bv6)},clock=net.clock)
        a.add_candidates([Endpoint.from_addr(bb),Endpoint.from_addr(bv6)])
        b.add_candidates([Endpoint.from_addr(aa),Endpoint.from_addr(av6)])
        for _ in range(3000):
            a.tick();b.tick();net.advance()
            if a.state==b.state=="connected":break
        self.assertEqual(a.state,"connected");self.assertEqual(b.state,"connected")
        self.assertEqual(a.active.version,b.active.version)
        primary=a.active.version
        net.blackhole.update((aa,bb) if primary==4 else (av6,bv6))
        start=net.clock.t
        a.send_reliable(b"survive path failure")
        got=[]
        for _ in range(3000):
            a.tick();got += [e.data for e in b.tick() if e.kind=="reliable"];net.advance()
            if got and not a.pending:break
        self.assertEqual(a.active.version,10-primary);self.assertEqual(b.active.version,10-primary)
        self.assertEqual(got,[b"survive path failure"])
        print(f"DUALPATH v{primary}->v{10-primary} queued delivery after {net.clock.t-start:.3f}s; no intermediary",flush=True)
    def test_lockstep_under_loss(self):
        net=Sim(seed=27,loss=.28,duplicate=.12)
        aa=("192.0.2.1",1111);bb=("198.51.100.2",2222)
        room=Room.create();a=Peer(room,0,sockets={4:net.socket(aa)},clock=net.clock)
        b=Peer(room,1,sockets={4:net.socket(bb)},clock=net.clock)
        a.add_candidates([Endpoint(*bb)]);b.add_candidates([Endpoint(*aa)])
        la,lb=Lockstep(a),Lockstep(b)
        sent_times={};first_arrival={};total=300;start=None;next_send=0
        for _ in range(9000):
            for e in a.tick():la.handle(e)
            for e in b.tick():
                lb.handle(e)
                if e.kind=="input":first_arrival.setdefault(e.data[0],net.clock.t)
            la.advance();lb.advance()
            if a.state==b.state=="connected":
                if start is None:start=net.clock.t;next_send=start
                if la.next_frame<=total and net.clock.t>=next_send:
                    f=la.next_frame;sent_times[f]=net.clock.t
                    la.submit(f%6);lb.submit((f*3+1)%6);next_send+=1/60
                if la.next_frame>total:la.flush(True);lb.flush(True)
                if la.arena.tick==lb.arena.tick==total and not a.pending and not b.pending:break
            net.advance()
        self.assertEqual(la.arena.tick,total);self.assertEqual(lb.arena.tick,total)
        self.assertEqual(la.arena.digest(),lb.arena.digest());self.assertEqual(la.conflicts+lb.conflicts,0)
        self.assertGreaterEqual(len(first_arrival),285)
        lats=sorted((t-sent_times[f])*1000 for f,t in first_arrival.items())
        p95=lats[int(.95*len(lats))-1]
        print(f"LOCKSTEP seed=27 simulated-loss={net.dropped/net.sent:.1%} frames={total} identical={la.arena.digest()[:16]} fast-input={len(first_arrival)}/{total} p95-first-arrival={p95:.0f}ms, elapsed={net.clock.t-start:.3f}s",flush=True)
        self.assertEqual(decode_inputs(encode_inputs([(1,b"x"),(2,b"y")])),[(1,b"x"),(2,b"y")])
        self.assertIsNone(decode_inputs(b"\x01bad"))
    def test_wrong_key(self):
        net=Sim(loss=0,duplicate=0);aa=("192.0.2.1",1111);bb=("198.51.100.2",2222)
        room=Room.create();bad=Room(room.room_id,b"X"*32)
        a=Peer(room,0,sockets={4:net.socket(aa)},clock=net.clock);b=Peer(bad,1,sockets={4:net.socket(bb)},clock=net.clock)
        a.add_candidates([Endpoint(*bb)]);b.add_candidates([Endpoint(*aa)])
        for _ in range(1000):a.tick();b.tick();net.advance()
        self.assertIsNone(a.active);self.assertIsNone(b.active);self.assertGreater(a.stats["auth_fail"],0)
    def test_gateway_codec(self):
        nonce=b"A"*12
        req=pcp_request("192.0.2.1",1234,nonce)
        self.assertEqual(len(req),60)
        resp=struct.pack("!BBBBII12x12sB3xHH16s",2,129,0,0,120,1,nonce,17,1234,5555,as_v6("198.51.100.1"))
        self.assertEqual(parse_pcp(resp,1234,nonce),(Endpoint("198.51.100.1",5555),120))
        with self.assertRaises(ValueError):parse_pcp(resp,1234,b"B"*12)
        self.assertEqual(len(pmp_request(1234)),12)
        self.assertEqual(parse_pmp_address(struct.pack("!BBHI4s",0,128,0,1,socket.inet_aton("198.51.100.1"))),"198.51.100.1")
        self.assertEqual(parse_pmp_map(struct.pack("!BBHIHHI",0,129,0,1,1234,5555,120),1234),(5555,120))
if __name__=="__main__":unittest.main()
