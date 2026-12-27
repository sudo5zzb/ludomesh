import unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from zeroduel.field_room import manifest,decode
from zeroduel.roster import Card
from zeroduel.invite import Endpoint
class FieldRoomTests(unittest.TestCase):
    def setUp(self):
        self.m=b"m"*16;self.s=b"k"*32
        self.cards=[Card.create(self.m,Ed25519PrivateKey.generate(),X25519PrivateKey.generate(),[Endpoint("127.0.0.1",30000+i)]).encode() for i in range(16)]
    def test_context_and_tampering(self):
        a=manifest(self.m,self.s,self.cards,(8,16,8),1234567,"adaptive")
        d,ctx=decode(self.m,self.s,a)
        self.assertEqual(d["trace"],[8,16,8])
        b=manifest(self.m,self.s,self.cards[::-1],(8,16,8),1234567,"adaptive")
        self.assertNotEqual(ctx,decode(self.m,self.s,b)[1])
        with self.assertRaises(ValueError):decode(self.m,b"z"*32,a)
        with self.assertRaises(ValueError):manifest(self.m,self.s,self.cards[:-1]+self.cards[:1],(16,),1,"adaptive")
        with self.assertRaises(ValueError):manifest(self.m,self.s,self.cards,(24,),1,"adaptive")
if __name__=="__main__":unittest.main()
