import unittest,struct
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from zeroduel.swarm import *
from zeroduel.swarm_sim import run,Network,neighbors,command_for
from zeroduel.quorum import *
from zeroduel.swarm_live import launch
from zeroduel.roster import Card,group_invite,parse_group_invite,encode_manifest,decode_manifest,pair_room,roster_digest
from zeroduel.mux import SharedSocket
from zeroduel.invite import Endpoint
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

def group(n=10):
    match=b"m"*16;keys=[Ed25519PrivateKey.generate() for _ in range(n)];roster=tuple(pub(k) for k in keys)
    return match,keys,roster,[SwarmNode(i,match,key,roster) for i,key in enumerate(keys)]

class SwarmTests(unittest.TestCase):
    def test_signatures_forgery_equivocation_and_replay(self):
        m,keys,r,nodes=group(2);a,b=nodes
        a.wall_target=b.wall_target=1
        first=a.submit(1,0)
        packet=a.packet(1,.01,own_only=True)
        b.receive(0,packet,.05);b.receive(0,packet,.06)
        self.assertEqual(b.high[0],1);self.assertEqual(len(b.records[0]),1)
        fake=SignedInput(0,2,2,bytes(64));self.assertFalse(b._insert(fake,.1));self.assertFalse(b.conflict)
        self.assertFalse(b._insert(SignedInput.sign(keys[1],m,0,2,2),.1))
        conflict=SignedInput.sign(keys[0],m,0,1,5);self.assertFalse(b._insert(conflict,.1));self.assertTrue(b.conflict)
        self.assertIsNone(b.confirmed_hash())
    def test_graph_reachability_and_balanced_edges(self):
        e=circulant(10);self.assertEqual(len(e),20);self.assertTrue(connected(10,e))
        self.assertTrue(all(len(neighbors(e,i))==4 for i in range(10)))
        result=plan_graph(10,{edge:1 for edge in complete_graph(10)},degree=4)
        self.assertEqual(len(result),20);self.assertTrue(connected(10,result))
        with self.assertRaises(ValueError):plan_graph(10,{(i,i+1):1 for i in range(8)})
    def test_bounded_rollback(self):
        m,keys,r,nodes=group(2);a,b=nodes
        a.wall_target=20
        for f in range(1,21):a.submit(1,0)
        a.advance(20);self.assertEqual(a.state.frame,8)
        for f in range(1,21):a._insert(SignedInput.sign(keys[1],m,1,f,2),.5)
        a.advance(20);self.assertEqual(a.confirmed,20);self.assertEqual(a.state.frame,20)
        self.assertLessEqual(a.max_rollback,8);self.assertGreater(a.stats["rollbacks"],0)
    def test_partial_network_mesh_fails_overlay_recovers(self):
        a=run(mode="mesh",frames=50,seed=1,loss=.1,restricted=True)
        b=run(mode="adaptive",frames=50,seed=1,loss=.1,restricted=True)
        self.assertFalse(a["completed"],a);self.assertTrue(b["completed"],b)
        self.assertEqual(b["external_resources"],0);self.assertEqual(b["used_links"],20)
    def test_weak_network_and_transient_isolation(self):
        result=run(mode="adaptive",frames=80,seed=3,loss=.25,burst=True,isolate=True)
        self.assertTrue(result["completed"],result)
        self.assertEqual(result["received"],result["expected_deliveries"])
        self.assertLessEqual(result["max_rollback"],8)
    def test_permanent_edge_failure_participant_detour(self):
        direct=run(mode="mesh",frames=70,seed=1,loss=.15,edge_failure=True)
        alternate=run(mode="adaptive",frames=70,seed=1,loss=.15,edge_failure=True)
        self.assertFalse(direct["completed"])
        self.assertTrue(alternate["completed"],alternate)
        self.assertEqual(alternate["missing"],0)
    def test_explicit_packet_budget(self):
        capped=run(mode="budget2",frames=120,seed=1,loss=.25,burst=True,upload_kib=64)
        self.assertTrue(capped["completed"],capped)
        self.assertEqual(capped["budget_drops"],0,capped)
    def test_quorum_cert_and_forgery(self):
        m,keys,r,nodes=group();h=bytes(32)
        c=Checkpoints(m,r)
        for i in range(6):self.assertTrue(c.accept(Vote.create(keys[i],m,i,0,10,h)))
        self.assertFalse(c.certified(0,10,h))
        self.assertFalse(c.accept(Vote.create(keys[2],m,6,0,10,h)))
        self.assertTrue(c.accept(Vote.create(keys[6],m,6,0,10,h)))
        self.assertTrue(c.certified(0,10,h))
        self.assertFalse(c.accept(Vote.create(keys[6],m,6,0,10,b"x"*32)))
        self.assertFalse(c.certified(0,10,h));self.assertEqual(len(c.conflicts),1)
    def test_signed_roster_and_distinct_pair_keys(self):
        m,ed,r,nodes=group();secret=b"S"*32
        self.assertEqual(parse_group_invite(group_invite(m,secret)),(m,secret))
        x=[X25519PrivateKey.generate() for _ in ed]
        cards=[Card.create(m,k,x[i],[Endpoint("127.0.0.1",40000+i)]) for i,k in enumerate(ed)]
        manifest=encode_manifest(m,secret,[c.encode() for c in cards],circulant(10),200,300,"weave")
        decoded=decode_manifest(m,secret,manifest);self.assertEqual(decoded["roster_digest"],roster_digest(m,cards).hex())
        with self.assertRaises(ValueError):decode_manifest(m,b"T"*32,manifest)
        digest=roster_digest(m,cards)
        a=pair_room(secret,m,digest,0,1,x[0],cards[1].exchange_key)
        b=pair_room(secret,m,digest,1,0,x[1],cards[0].exchange_key)
        self.assertEqual(a,b)
        self.assertNotEqual(a.secret,pair_room(secret,m,digest,0,2,x[0],cards[2].exchange_key).secret)
        self.assertNotEqual(a.secret,pair_room(secret,m,digest,0,1,x[2],cards[1].exchange_key).secret)
    def test_socket_mux_routes_actual_udp(self):
        import time
        a=SharedSocket("127.0.0.1");b=SharedSocket("127.0.0.1")
        try:
            a1=a.create_channel(b"A"*16);b1=b.create_channel(b"A"*16);a2=a.create_channel(b"B"*16);b2=b.create_channel(b"B"*16)
            w1=b"ZD01"+bytes([1])+b"A"*16+b"hello";w2=b"ZD01"+bytes([1])+b"B"*16+b"other"
            a1.sendto(w1,b.sock.getsockname());a2.sendto(w2,b.sock.getsockname())
            for _ in range(100):
                b.pump()
                if b1.queue and b2.queue:break
                time.sleep(.001)
            self.assertEqual(b1.recvfrom(1200)[0],w1);self.assertEqual(b2.recvfrom(1200)[0],w2)
            self.assertEqual(a1.getsockname(),a2.getsockname())
        finally:a.close();b.close()
    def test_certified_bot_replacement_no_central_authority(self):
        m,keys,r,nodes=group();F=20;target=60
        # All players already hold and authenticate the exact certified checkpoint.
        for f in range(1,F+1):
            recs=[SignedInput.sign(k,m,i,f,command_for(i,f,1)) for i,k in enumerate(keys)]
            for node in nodes:
                node.wall_target=f
                for rec in recs:node._insert(rec,f*.05)
                node.advance(f);node.next_frame=f+1
        self.assertEqual(len({node.confirmed_hash() for node in nodes}),1)
        proposal=DropProposal(0,F,9,bytes.fromhex(nodes[0].confirmed_hash()))
        ballots=[DropBallot(i,k,m) for i,k in enumerate(keys)]
        signatures=tuple(b.sign(proposal) for b in ballots[:7])
        self.assertFalse(nodes[0].apply_drop(DropCertificate(proposal,signatures[:6])))
        with self.assertRaises(ValueError):ballots[0].sign(DropProposal(0,F,8,proposal.state_digest))
        cert=DropCertificate(proposal,signatures)
        for node in nodes[:9]:self.assertTrue(node.apply_drop(cert))
        self.assertFalse(nodes[9].apply_drop(cert))
        # 9 participants continue on their induced graph; player 9 is no longer reachable.
        e={edge for edge in circulant(10) if 9 not in edge};net=Network(10,e,4,.1)
        next_send=F*.05
        for step in range(1400):
            now=F*.05+step*.005;frame=min(target,int(now/.05+1e-6))
            net.receive(nodes,now)
            for node in nodes[:9]:
                node.wall_target=max(node.wall_target,frame)
                while node.next_frame<=frame:node.submit(command_for(node.id,node.next_frame,1),now)
                node.advance(frame)
            if all(node.confirmed==target and node.state.frame==target for node in nodes[:9]):break
            if now+1e-8>=next_send:
                for node in nodes[:9]:
                    for p in neighbors(e,node.id):net.send(node.id,p,node.packet(p,now),now)
                next_send+=.05
        self.assertEqual(min(node.confirmed for node in nodes[:9]),target)
        self.assertEqual(len({node.confirmed_hash() for node in nodes[:9]}),1)
        self.assertTrue(all(node.commands[target][9]==0 for node in nodes[:9]))
        self.assertEqual(nodes[9].confirmed,F)
        print("DROP CERTIFICATE: 7 of 10 signatures, 9 surviving clients confirmed",target,"frames, removed slot neutral",flush=True)
if __name__=="__main__":unittest.main()
