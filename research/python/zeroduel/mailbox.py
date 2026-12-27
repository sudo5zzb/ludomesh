"""BEP44-compatible sealed contact record prototype. NO DHT network client.
Replicate signed ciphertext through a deliberately chosen transport later.
Records authenticate holders of the invitation (not distinct players).
"""
import hashlib, hmac, json, secrets, struct, time
from dataclasses import dataclass
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .invite import Endpoint

def keys(room,role):
    if role not in (0,1):raise ValueError("role")
    ctx=room.room_id+bytes([role])
    signer=Ed25519PrivateKey.from_private_bytes(hmac.digest(room.secret,b"ZD3/mailbox/sign/"+ctx,"sha256"))
    cipher=AESGCM(hmac.digest(room.secret,b"ZD3/mailbox/seal/"+ctx,"sha256"))
    public=signer.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
    return signer,cipher,public

def sign_bytes(seq,value):
    if not isinstance(seq,int) or not 0<=seq<2**63 or not isinstance(value,bytes) or len(value)>995:
        raise ValueError("invalid BEP44 sequence/value")
    return b"3:seqi"+str(seq).encode()+b"e1:v"+str(len(value)).encode()+b":"+value

@dataclass(frozen=True)
class Item:
    key:bytes
    sequence:int
    value:bytes
    signature:bytes
    @property
    def target(self):return hashlib.sha1(self.key).digest() # BEP44 DHT lookup key, not security primitive
    def fields(self):return {b"k":self.key,b"seq":self.sequence,b"v":self.value,b"sig":self.signature}

def seal(room,role,sequence,endpoints,now=None,ttl=300):
    now=int(time.time() if now is None else now)
    if not 1<=ttl<=900:raise ValueError("ttl")
    endpoints=list(dict.fromkeys(str(e) for e in endpoints))
    if not 1<=len(endpoints)<=8:raise ValueError("candidates")
    signer,cipher,public=keys(room,role)
    if not 0<=sequence<2**63:raise ValueError("sequence")
    raw=json.dumps({"expires":now+ttl,"eps":endpoints},separators=(",",":"),sort_keys=True).encode()
    nonce=secrets.token_bytes(12);aad=room.room_id+bytes([role])+struct.pack("!Q",sequence)
    value=nonce+cipher.encrypt(nonce,raw,aad)
    return Item(public,sequence,value,signer.sign(sign_bytes(sequence,value)))

def unseal(room,role,item,now=None,last_sequence=-1):
    now=int(time.time() if now is None else now)
    _,cipher,public=keys(room,role)
    if item.key!=public or item.sequence<=last_sequence:raise ValueError("wrong mailbox or stale sequence")
    try:
        Ed25519PublicKey.from_public_bytes(item.key).verify(item.signature,sign_bytes(item.sequence,item.value))
        nonce=item.value[:12];aad=room.room_id+bytes([role])+struct.pack("!Q",item.sequence)
        raw=cipher.decrypt(nonce,item.value[12:],aad)
        obj=json.loads(raw)
        if type(obj["expires"])!=int or not now<obj["expires"]<=now+900:raise ValueError("expired or implausible")
        if not isinstance(obj["eps"],list) or not 1<=len(obj["eps"])<=8:raise ValueError("candidates")
        return [Endpoint.parse(ep) for ep in obj["eps"]]
    except Exception as exc:raise ValueError("invalid sealed item") from exc
