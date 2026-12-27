"""Optional two-party result evidence, inspired by hash chains and signatures.
No chain/network/consensus dependency. Not anti-cheat or a trustworthy ranking.
Callers must authenticate and pin BOTH player keys through their game session.
"""
import hashlib, struct
from dataclasses import dataclass
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from cryptography.exceptions import InvalidSignature

class Ledger:
    def __init__(self,room_id):
        if len(room_id)!=16:raise ValueError("room id")
        self.room_id=bytes(room_id);self.frame=0
        self.digest=hashlib.sha256(b"ZD3/ledger/"+room_id).digest()
        self.last_state=bytes(32)
    def append(self,frame,a,b,state):
        if frame!=self.frame+1 or not 0<=a<=255 or not 0<=b<=255 or len(state)!=32:raise ValueError("noncanonical record")
        self.digest=hashlib.sha256(self.digest+struct.pack("!QBB",frame,a,b)+state).digest()
        self.frame=frame;self.last_state=bytes(state)
    def claim(self,result):
        if not self.frame or not 0<=result<=255:raise ValueError("claim")
        return b"ZD3/result/"+self.room_id+struct.pack("!QB",self.frame,result)+self.digest+self.last_state

def public_key(private):return private.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
def attest(private,claim):return private.sign(claim)

def verify_bilateral(claim,public_a,signature_a,public_b,signature_b):
    if (not isinstance(claim,bytes) or len(claim)!=len(b"ZD3/result/")+16+9+64 or
        not claim.startswith(b"ZD3/result/") or public_a==public_b):return False
    try:
        Ed25519PublicKey.from_public_bytes(public_a).verify(signature_a,claim)
        Ed25519PublicKey.from_public_bytes(public_b).verify(signature_b,claim)
        return True
    except (ValueError,InvalidSignature,TypeError):return False
