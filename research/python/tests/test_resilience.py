import collections, socket, threading,time,unittest
from zeroduel.invite import Room,Endpoint,encode_card,decode_card
from zeroduel.peer import Peer
from zeroduel.rendezvous import Client,Pairing,Race,Server,decode,REQUEST,REGISTER,MATCH
from zeroduel.stun import Probe,binding,mapped_response,parse_mapped,gather
from zeroduel.nat64 import embed
from zeroduel.receipt import Ledger,public_key,attest,verify_bilateral
from zeroduel.mailbox import seal,unseal,Item
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from test_rendezvous import Clock,Network,NatSocket

class StunNetwork(Network):
    def __init__(self,server,clock,stun):
        super().__init__(server,clock);self.stun=stun;self.stun_requests=0
    def deliver(self,source,dest,wire):
        if dest==self.stun:
            self.stun_requests+=1
            self.deliver(dest,source,mapped_response(wire,source))
            return
        super().deliver(source,dest,wire)

class MultiNetwork(Network):
    def __init__(self,services,clock):
        super().__init__(services[0],clock)
        self.nodes={ep:Pairing() for ep in services}
        self.active=set(services)
        self.lost=set()
        self.requests=collections.Counter()
    def deliver(self,source,dest,wire):
        if dest in self.nodes:
            self.server_requests+=1;self.requests[dest]+=1
            if dest not in self.active:return
            kind=decode(wire)[0]
            if kind in self.lost:self.lost.remove(kind);return
            for to,response in self.nodes[dest].receive(wire,source,self.clock()):
                self.deliver(dest,to,response)
            return
        # no service->peer traffic is interpreted as a game packet in this model
        if source not in self.nodes:self.direct_packets+=1
        if dest in self.mapping:
            sock,permitted=self.mapping[dest]
            if sock.filter=="EIF" or source in permitted:sock.inbox.append((wire,source.socket_addr))

def peers(net,clock,am="EIM",af="APDF",bm="EIM",bf="APDF"):
    room=Room.create()
    a=Peer(room,0,sockets={4:NatSocket(net,"198.51.100.2","10.0.0.2",am,af)},clock=clock)
    b=Peer(room,1,sockets={4:NatSocket(net,"203.0.113.2","10.0.1.2",bm,bf)},clock=clock)
    return a,b

def drive(clock, a,b=None,seconds=10,until_connected=False):
    # virtual time; callers can keep B inactive before join.
    for _ in range(int(seconds/.01)):
        a.tick()
        if b:b.tick()
        clock.t+=.01
        if until_connected and b and a.state==b.state=="connected":return True
    return bool(b and a.state==b.state=="connected")

def setup_case(delay=0,first_off=False,lose=False,change=False,mapping="EIM"):
    clock=Clock()
    s1=Endpoint("192.0.2.1",33333);s2=Endpoint("192.0.2.2",33333)
    net=MultiNetwork([s1,s2],clock)
    if lose:net.lost.add(REQUEST)
    a,b=peers(net,clock,am=mapping,bm=mapping)
    use=[s1,s2] if first_off else [s1]
    a.rendezvous=Race(a,use)
    if delay:
        drive(clock,a,seconds=delay/2)
        if change:
            # Rebind A to a different public address. All former bindings disappear.
            old=a.sockets[4]
            for ep in list(net.mapping):
                if net.mapping[ep][0] is old:del net.mapping[ep]
            old.public="198.51.100.22";old.maps.clear()
        if first_off:net.active.remove(s1)
        drive(clock,a,seconds=delay/2)
    elif first_off:net.active.remove(s1)
    b.rendezvous=Race(b,use)
    joined=clock.t
    success=drive(clock,a,b,seconds=30,until_connected=True)
    # Actual authenticated game message after setup; all service nodes removed.
    input_a=input_b=False
    if success:
        before=net.server_requests;net.active.clear()
        a.send_input(1,b"A");b.send_input(1,b"B")
        for _ in range(200):
            input_a |= any(e.kind=="input" and e.data==(1,b"B") for e in a.tick())
            input_b |= any(e.kind=="input" and e.data==(1,b"A") for e in b.tick())
            clock.t+=.01
        assert net.server_requests==before, "game contacted server after establishment"
    return dict(success=success and input_a and input_b,setup=round(clock.t-joined-(2 if success else 0),3),requests=net.server_requests,
                per_node=[net.requests[s1],net.requests[s2]])

class ResilienceTests(unittest.TestCase):
    def test_stun_rfc_vectors_transaction_malformed(self):
        req,tid=binding(bytes(range(12)))
        for ep in (Endpoint("198.51.100.3",42000),Endpoint("2001:db8::abcd",23456)):
            result=mapped_response(req,ep)
            self.assertEqual(parse_mapped(result,tid),ep)
            self.assertIsNone(parse_mapped(result,b"x"*12))
            self.assertIsNone(parse_mapped(result[:-1],tid))
    def test_real_kernel_stun_same_socket_and_offline_game(self):
        # Local fixture mimics public STUN. No custom matching server or external traffic.
        svc=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);svc.bind(("127.0.0.1",0));svc.settimeout(.2)
        service=Endpoint.from_addr(svc.getsockname());finished=threading.Event(); observed=[]
        def reflect():
            while not finished.is_set():
                try:request,addr=svc.recvfrom(1024)
                except (TimeoutError,OSError):continue
                observed.append(Endpoint.from_addr(addr))
                svc.sendto(mapped_response(request,observed[-1]),addr)
        thread=threading.Thread(target=reflect);thread.start()
        room=Room.create();a=Peer(room,0,families=(4,),binds={4:"127.0.0.1"});b=Peer(room,1,families=(4,),binds={4:"127.0.0.1"})
        try:
            pa=gather(a,[str(service)]);pb=gather(b,[str(service)])
            self.assertEqual((pa.sent,pb.sent),(1,1));self.assertEqual(len(observed),2)
            self.assertEqual((pa.candidates[0].port,pb.candidates[0].port),(a.port,b.port))
            a.add_candidates(decode_card(encode_card(room,pb.candidates,1),room)[2])
            b.add_candidates(decode_card(encode_card(room,pa.candidates,0))[2])
            finished.set();thread.join(1);svc.close()
            deadline=time.monotonic()+4
            while time.monotonic()<deadline and not a.state==b.state=="connected":
                a.tick();b.tick();time.sleep(.002)
            self.assertEqual((a.state,b.state),("connected","connected"))
            a.send_reliable(b"offline");received=[]
            until=time.monotonic()+2
            while time.monotonic()<until and not received:
                a.tick();received += [e.data for e in b.tick() if e.kind=="reliable"];time.sleep(.002)
            self.assertEqual(received,[b"offline"])
        finally:
            finished.set();thread.join(1);svc.close();a.close();b.close()
    def test_manual_stun_cards_two_strict_filter_nats(self):
        clock=Clock();service=Endpoint("192.0.2.1",33333);reflect=Endpoint("192.0.2.3",3478)
        net=StunNetwork(service,clock,reflect);a,b=peers(net,clock)
        for p in (a,b):
            p.probe=Probe(p,[reflect]);p.probe.start()
            wire,addr=p.sockets[4].recvfrom(1201);self.assertTrue(p.probe.consume(wire,Endpoint.from_addr(addr)))
        a.add_candidates(decode_card(encode_card(a.room,b.probe.candidates,1),a.room)[2])
        b.add_candidates(decode_card(encode_card(a.room,a.probe.candidates,0))[2])
        self.assertTrue(drive(clock,a,b,seconds=5,until_connected=True))
        self.assertEqual(net.stun_requests,2);self.assertEqual(net.server_requests,0)
    def test_nat64_rfc6052_table(self):
        ep=Endpoint("192.0.2.33",2222)
        vectors={"2001:db8::/32":"2001:db8:c000:221::","2001:db8:100::/40":"2001:db8:1c0:2:21::",
                 "2001:db8:122::/48":"2001:db8:122:c000:2:2100::",
                 "2001:db8:122:300::/56":"2001:db8:122:3c0:0:221::",
                 "2001:db8:122:344::/64":"2001:db8:122:344:c0:2:2100::",
                 "2001:db8:122:344::/96":"2001:db8:122:344::c000:221"}
        import ipaddress
        for pref,want in vectors.items():
            self.assertEqual(ipaddress.ip_address(embed(pref,ep).ip),ipaddress.ip_address(want),pref)
        self.assertEqual(embed("64:ff9b::/96",Endpoint("8.8.8.8",53)).ip,"64:ff9b::808:808")
        with self.assertRaises(ValueError):embed("64:ff9b::/96",Endpoint("10.0.0.1",53))
    def test_nat64_direct_packet_model_no_service(self):
        import ipaddress
        clock=Clock();room=Room.create();pref="2001:db8:64::/96"
        # IPv6-only A routes through an existing network NAT64 translator to public IPv4 B.
        # The model's translator rewrites headers, never interprets game data.
        a4=Endpoint("198.51.100.3",50000);b4=Endpoint("203.0.113.5",50001)
        class Sock:
            def __init__(self,version):
                self.version=version;self.q=collections.deque()
            def getsockname(self):
                return ("2001:db8::2",50000,0,0) if self.version==6 else b4.socket_addr
            def sendto(self,wire,addr):
                ep=Endpoint.from_addr(addr)
                if self.version==6:
                    if ep==embed(pref,b4):sb.q.append((wire,a4.socket_addr))
                elif ep==a4:sa.q.append((wire,embed(pref,b4).socket_addr))
            def recvfrom(self,n):
                if not self.q:raise BlockingIOError
                wire,addr=self.q.popleft();return wire[:n],addr
            def close(self):pass
        sa,sb=Sock(6),Sock(4)
        a=Peer(room,0,sockets={6:sa},clock=clock,nat64_prefix=pref)
        b=Peer(room,1,sockets={4:sb},clock=clock)
        a.add_candidates([b4])
        self.assertTrue(drive(clock,a,b,seconds=5,until_connected=True))
        self.assertEqual(a.active,embed(pref,b4));self.assertEqual(b.active,a4)
        a.send_reliable(b"translated direct")
        recovered=[]
        for _ in range(100):
            a.tick()
            recovered.extend(e.data for e in b.tick() if e.kind=="reliable")
            clock.t+=.01
        self.assertEqual(recovered,[b"translated direct"])
    def test_delayed_join_no_node_failure(self):
        for seconds in (30,120):
            result=setup_case(delay=seconds)
            self.assertTrue(result["success"],result)
    def test_first_node_disappears_before_join(self):
        result=setup_case(delay=30,first_off=True)
        self.assertTrue(result["success"],result)
        self.assertGreater(result["per_node"][1],0)
    def test_lost_request_and_host_switch(self):
        result=setup_case(delay=30,lose=True,change=True)
        self.assertTrue(result["success"],result)
    def test_double_strict_remains_impossible(self):
        self.assertFalse(setup_case(mapping="APDM")["success"])
    def test_sealed_mailbox_replica_survives_loss(self):
        room=Room.create();es=[Endpoint("198.51.100.1",42000)]
        item=seal(room,0,7,es,now=100)
        replicas={i:{item.target:item} for i in range(3)}
        del replicas[0];del replicas[1]
        self.assertEqual(unseal(room,0,replicas[2][item.target],now=200),es)
        self.assertNotIn(b"198.51.100.1",item.value)
        self.assertEqual(len(item.target),20)
        self.assertLess(len(item.value),1000)
        with self.assertRaises(ValueError):unseal(room,0,item,now=500)
        with self.assertRaises(ValueError):unseal(room,0,item,now=200,last_sequence=7)
        with self.assertRaises(ValueError):unseal(room,1,item,now=200)
        with self.assertRaises(ValueError):unseal(room,0,Item(item.key,item.sequence,item.value[:-1]+bytes([item.value[-1]^1]),item.signature),now=200)
    def test_bilateral_receipt(self):
        room=Room.create();a=Ledger(room.room_id);b=Ledger(room.room_id)
        for f in range(1,4):
            for x in (a,b):x.append(f,1,2,bytes([f])*32)
        self.assertEqual(a.claim(1),b.claim(1))
        ka,kb=Ed25519PrivateKey.generate(),Ed25519PrivateKey.generate()
        claim=a.claim(1);sa=attest(ka,claim);sb=attest(kb,claim)
        self.assertTrue(verify_bilateral(claim,public_key(ka),sa,public_key(kb),sb))
        self.assertFalse(verify_bilateral(b.claim(2),public_key(ka),sa,public_key(kb),sb))
        self.assertFalse(verify_bilateral(claim,public_key(ka),sa,public_key(ka),sa))

if __name__=="__main__":unittest.main()
