import hashlib,unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from zeroduel.constellation import *
from zeroduel.constellation_sim import run
from zeroduel.handoff import Transfer,Proof,Ballot,RegionOwnership,valid
from zeroduel.locality import cell_plan,quality,study
from zeroduel.constellation_live import Direct,raw_public
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

def committee(n=8):
    keys=[Ed25519PrivateKey.generate() for _ in range(n)]
    return keys,tuple(pub(k) for k in keys)

class RegionalTests(unittest.TestCase):
    def test_certificate_threshold_tampering_and_replay_domain(self):
        k,r=committee();match=b"M"*16;c=Claim(0,1,8,5,7,bytes(32),bytes(32))
        sig=tuple((i,key.sign(c.message(match))) for i,key in enumerate(k[:6]))
        cert=Certificate(c,sig)
        self.assertEqual(Certificate.parse(cert.wire()),cert)
        self.assertTrue(verify_cert(cert,match,r,8))
        self.assertFalse(verify_cert(Certificate(c,sig[:5]),match,r,8))
        self.assertFalse(verify_cert(Certificate(c,sig[:5]+(sig[0],)),match,r,8))
        self.assertFalse(verify_cert(cert,b"X"*16,r,8))
        self.assertFalse(verify_cert(Certificate(Claim(0,1,8,50,7,bytes(32),bytes(32)),sig),match,r,8))

    def test_actual_world_same_as_reference_under_loss(self):
        a=run(n=32,frames=24,seed=9,loss=.25,cap=64,correlated=True,cluster=True)
        self.assertTrue(a["completed"],a)
        self.assertEqual(a["world_root"],a["reference_root"])
        self.assertTrue(a["conserved"])
        self.assertEqual(a["expected_certificates"],12)
        self.assertEqual(a["external_resources"],0)
        self.assertGreater(a["conservation"]["in_flight"],0)

    def test_reference_conservation(self):
        states,claims=reference(64,8,32,seed=3);c=conservation(states,claims,32,8,2)
        self.assertEqual(c["initial"]+c["produced"],c["spent"]+c["balances"]+c["in_flight"])
        self.assertEqual(len(claims),32)
        for z in range(8):
            self.assertEqual(claims[z,2].prev,claims[z,1].hash())

    def test_handoff_no_double_active_and_replay(self):
        akeys,ar=committee();bkeys,br=committee()
        match=b"m"*16;eid=b"e"*16;state=b"health=100;inventory=20"
        a=RegionOwnership(0,match);b=RegionOwnership(1,match);a.genesis(eid,state)
        t=Transfer(eid,1,0,1,7,hashlib.sha256(state).digest(),b"c"*32)
        av=[Ballot(i,k,match) for i,k in enumerate(akeys)]
        bv=[Ballot(i,k,match) for i,k in enumerate(bkeys)]
        freeze=Proof(t,"freeze",tuple(x.vote(t,"freeze") for x in av[:6]))
        accept=Proof(t,"accept",tuple(x.vote(t,"accept") for x in bv[:6]))
        self.assertFalse(a.freeze(Proof(t,"freeze",freeze.signatures[:5]),ar))
        self.assertTrue(a.can_act(eid))
        self.assertFalse(b.activate(freeze,Proof(t,"accept",accept.signatures[:5]),ar,br,state))
        self.assertTrue(a.freeze(freeze,ar))
        self.assertFalse(a.can_act(eid))
        self.assertFalse(b.can_act(eid)) # if destination unavailable, safe but frozen
        self.assertFalse(b.activate(freeze,accept,ar,br,state+b"fake"))
        self.assertTrue(b.activate(freeze,accept,ar,br,state))
        self.assertTrue(b.can_act(eid));self.assertFalse(a.can_act(eid))
        self.assertFalse(b.activate(freeze,accept,ar,br,state))
        self.assertTrue(a.finalize(accept,br))
        self.assertFalse(a.can_act(eid))
        conflict=Transfer(eid,1,0,2,7,t.state_hash,t.checkpoint)
        with self.assertRaises(ValueError):av[0].vote(conflict,"freeze")

    def test_real_udp_aead_distinct_directions(self):
        import socket,time
        held=[];ports=[]
        for _ in range(2):
            sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);sock.bind(("127.0.0.1",0));held.append(sock);ports.append(sock.getsockname()[1])
        for sock in held:sock.close()
        k=[X25519PrivateKey.generate() for _ in range(2)];pubs=[raw_public(x) for x in k]
        a=Direct(0,b"m"*16,k[0],pubs,ports);b=Direct(1,b"m"*16,k[1],pubs,ports)
        class Recipient:
            def __init__(self):self.records=[]
            def receive(self,src,wire,now):self.records.append((src,wire))
        r=Recipient()
        try:
            self.assertTrue(a.emit(0,1,b"local signed state",0))
            for _ in range(100):
                b.receive(r,0)
                if r.records:break
                time.sleep(.001)
            self.assertEqual(r.records,[(0,b"local signed state")])
            self.assertTrue(b.emit(1,0,b"reply",0))
            r=Recipient()
            for _ in range(100):
                a.receive(r,0)
                if r.records:break
                time.sleep(.001)
            self.assertEqual(r.records,[(1,b"reply")])
        finally:a.sock.close();b.sock.close()
    def test_locality_planner_hotspot_limit(self):
        x=study(128,8)
        self.assertGreater(x["localized_planned"]["local_ratio"],.90)
        self.assertLess(x["localized_naive"]["local_ratio"],.1)
        self.assertLess(x["fully_interacting_hotspot"]["local_ratio"],.1)
        self.assertEqual(x["localized_planned"]["max_cell"],8)
        cells=cell_plan(65,{(0,1):1},8)
        self.assertEqual(sorted(i for c in cells for i in c),list(range(65)))
if __name__=="__main__":unittest.main()
