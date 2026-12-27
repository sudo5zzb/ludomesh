import unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from zeroduel.field_net import *
from zeroduel.hotspot import Plan

class FieldNetworkTests(unittest.TestCase):
    def setUp(self):
        self.ks=[Ed25519PrivateKey.generate() for _ in range(16)]
        self.match=b"m"*16;self.roster=[pub(k) for k in self.ks]
        self.p=Plan(1,0,range(16))
        self.peer=FieldPeer(0,self.ks[0],self.match,self.roster,"stripe")
        self.peer.start(self.p,0,1)
    def make(self,i,plan=None,actor=None):
        p=plan or self.p
        return Record.create(self.ks[i],self.match,p,i,actor or actor_for(i,p.epoch,1))
    def test_bundle_atomic_and_scope(self):
        rs=[self.make(i) for i in range(8,16)]
        w=bundle(rs)
        corrupt=w[:-1]+bytes([w[-1]^1])
        self.peer.receive(8,corrupt,.1)
        self.assertEqual(set(self.peer.records[1]),{0})
        wrong=Plan(1,1,range(16))
        self.peer.receive(8,bundle([self.make(i,wrong) for i in range(8,16)]),.1)
        self.assertEqual(set(self.peer.records[1]),{0})
        self.peer.receive(8,w,.1)
        self.peer.receive(8,w,.2)
        self.assertEqual(len(self.peer.records[1]),9)
        for i in range(1,8):self.peer.receive(i,b"A"+self.make(i).wire(),.2)
        self.assertEqual(self.peer.applied,1)
        self.assertEqual(self.peer.hp_trace[1],oracle(16,(16,),1)[1,0][2])
    def test_equivocation_flags(self):
        r=self.make(1)
        self.peer.receive(1,b"A"+r.wire(),.1)
        a=r.actor
        other=self.make(1,actor=Actor(a.team,a.x,a.y,a.radius,a.power+1,a.kind))
        self.peer.receive(1,b"A"+other.wire(),.2)
        self.assertEqual(self.peer.conflicts,1)
        self.assertEqual(self.peer.applied,0)
    def test_out_of_order_commits(self):
        p2=Plan(2,0,range(16));self.peer.start(p2,.2,1)
        def feed(p):
            for i in range(1,8):self.peer.receive(i,b"A"+self.make(i,p).wire(),.3)
            self.peer.receive(8,bundle([self.make(i,p) for i in range(8,16)]),.3)
        feed(p2);self.assertEqual(self.peer.applied,0)
        feed(self.p);self.assertEqual(self.peer.applied,2)
        self.assertEqual(self.peer.view_hp,self.peer.hp)
        self.assertFalse(self.peer.view_trace)
        expected=oracle(16,(16,16),1)
        self.assertEqual(self.peer.hp_trace,{e:expected[e,0][2] for e in (1,2)})
    def test_equal_network_rules(self):
        for mode in ("raw","stripe","adaptive"):
            report=run(n=32,trace=(8,16,32,16,8),seed=3,mode=mode,loss=.25,cap=64,correlated=True,split=True)
            self.assertTrue(report["complete"],report)
            self.assertEqual(report["wrong"],0)
            self.assertEqual(report["view_final_errors"],0)
            self.assertEqual(report["external_resources"],0)
if __name__=="__main__":unittest.main()
