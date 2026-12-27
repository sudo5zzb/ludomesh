import unittest,hashlib
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from zeroduel.hotspot import *
from zeroduel.hotspot_sim import run
from zeroduel.effect_field import Actor,partial,merge,evaluate,naive

def fixture(n=16):
    keys=[Ed25519PrivateKey.generate() for _ in range(n)]
    roster=[Ed25519PublicKey.from_public_bytes(pub(k)) for k in keys]
    m=b"m"*16;p=Plan(1,0,range(n))
    actions={i:Action.create(k,m+p.scope,1,i,1) for i,k in enumerate(keys)}
    leaf={}
    for node in range(p.leaves,2*p.leaves):
        c=leaf_claim(p,node,actions)
        leaf[node]=LeafProof(c,tuple(actions[i] for i in p.seats[node]))
    return keys,roster,m,p,actions,leaf

class HotspotTests(unittest.TestCase):
    def test_raw_leaf_proof_exact_and_membership_bound(self):
        keys,roster,m,p,actions,leaf=fixture()
        proof=leaf[2];parsed,end=parse_proof(proof.wire())
        self.assertEqual(end,len(proof.wire()));self.assertEqual(parsed,proof)
        self.assertTrue(verify_cert(proof,p,m,roster))
        c=proof.claim
        altered=Claim(c.epoch,c.encounter,c.node,c.count,(c.sums[0]+1,*c.sums[1:]),c.left,c.right)
        self.assertFalse(verify_cert(LeafProof(altered,proof.actions),p,m,roster))
        self.assertFalse(verify_cert(LeafProof(c,proof.actions[:-1]+(proof.actions[0],)),p,m,roster))
        newp=Plan(1,0,range(8,16))
        self.assertFalse(verify_cert(proof,newp,m,roster))
        self.assertFalse(verify_cert(proof,p,b"x"*16,roster))
    def test_quorum_exact_tree_and_inclusion(self):
        keys,roster,m,p,actions,leaf=fixture()
        root=combine(p,1,leaf[2],leaf[3])
        expected=add_all(a.contribution() for a in actions.values())
        self.assertEqual(root.sums,expected)
        signers=p.committees[1][:p.threshold(1)]
        root_cert=Cert(root,tuple((i,keys[i].sign(root.msg(m+p.scope))) for i in signers))
        self.assertTrue(verify_cert(root_cert,p,m,roster))
        self.assertFalse(verify_cert(Cert(root,root_cert.signatures[:-1]),p,m,roster))
        self.assertFalse(verify_cert(Cert(root,root_cert.signatures[:-1]+(root_cert.signatures[0],)),p,m,roster))
        wire=envelope(root_cert,(root,))
        parsed,path=parse_envelope(wire)
        self.assertEqual(parsed,root_cert)
        self.assertTrue(included(root_cert,path,leaf[2].claim))
        self.assertFalse(included(root_cert,(),leaf[2].claim))
        a=leaf[2].claim
        bad=Claim(a.epoch,a.encounter,a.node,a.count,a.sums,b"x"*32,a.right)
        self.assertFalse(included(root_cert,path,bad))
        # Same-signature wrong arithmetic cannot be accepted.
        fake=Claim(root.epoch,root.encounter,root.node,root.count,(root.sums[0]+1,*root.sums[1:]),root.left,root.right)
        self.assertFalse(verify_cert(Cert(fake,root_cert.signatures),p,m,roster))
    def test_effect_once_and_conflicting_value_flags(self):
        keys,roster,m,p,actions,leaf=fixture()
        node=Member(0,keys[0],m,[pub(x) for x in keys],"raw")
        node.start(p,0,1);vals=add_all(a.contribution() for a in actions.values())
        node.finish(1,vals,.1);hp=node.hp
        node.finish(1,vals,.2);self.assertEqual(hp,node.hp);self.assertEqual(node.applied,1)
        node.finish(1,(vals[0]+1,*vals[1:]),.3);self.assertEqual(node.conflicts,1)
    def test_converge_and_split_stripe_exact(self):
        result=run(mode="stripe",n=32,trace=(8,16,32,16,8),seed=3,loss=.25,cap=64,correlated=True,split=True)
        self.assertTrue(result["completed"],result)
        self.assertEqual(result["wrong_effect"],0);self.assertEqual(result["hp_errors"],0)
        self.assertEqual(result["external_resources"],0)
    def test_tree_proofs_exact(self):
        result=run(mode="tree_fast",n=32,trace=(8,32,8),seed=2,loss=.15,cap=128,split=True)
        self.assertTrue(result["completed"],result)
        self.assertEqual(result["audit_invalid"],0)
        self.assertGreater(result["certificates"],0)
    def test_deterministic_same_network_trace(self):
        options=dict(mode="raw",n=16,trace=(8,16),seed=4,loss=.1)
        a=run(**options);b=run(**options)
        del a["wall_s"],b["wall_s"]
        self.assertEqual(a,b)
    def test_exact_spatial_field_merge_clipping_and_effect_type(self):
        import random
        rng=random.Random(9)
        actors=[Actor(i%2,rng.randrange(16),rng.randrange(16),rng.randrange(0,20),rng.randrange(1,10),i%3==0) for i in range(140)]
        expected=naive(actors)
        separate=merge(partial(actors[j:j+8],16) for j in range(0,len(actors),8))
        self.assertEqual(evaluate(actors,16,separate),expected)
        self.assertEqual(evaluate(actors,16,partial(actors,16)),expected)
    def test_visible_is_not_causal(self):
        a=run(mode="raw",n=32,trace=(32,),seed=1,visible=True)
        b=run(mode="raw",n=32,trace=(32,),seed=1,visible=False)
        self.assertTrue(a["completed"] and b["completed"])
        self.assertLess(a["bytes_total"],b["bytes_total"])
if __name__=="__main__":unittest.main()
