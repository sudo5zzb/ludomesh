"""Offline participant cards and immutable roster binding. No directory or matchmaking service.
A room invitation is a bearer secret; each participant generates their own keys.
Production UI/cross-device gathering of candidates not included in this prototype.
"""
import json,hmac,hashlib,struct
from dataclasses import dataclass
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey,X25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from cryptography.exceptions import InvalidSignature
from .invite import Room,Endpoint,b64,unb64
from .swarm import pub

def crypto_pub(key):return key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)

def pair_room(group_secret,match,roster_hash,local_index,remote_index,local_x_private,remote_x_public):
    a,b=sorted((local_index,remote_index));ctx=match+roster_hash+bytes([a,b])
    shared=local_x_private.exchange(X25519PublicKey.from_public_bytes(remote_x_public))
    room_id=hmac.digest(group_secret,b"ZD4/pair/id/"+ctx,"sha256")[:16]
    secret=hmac.digest(shared,b"ZD4/pair/key/"+group_secret+ctx,"sha256")
    return Room(room_id,secret)

@dataclass(frozen=True)
class Card:
    signing_key:bytes
    exchange_key:bytes
    endpoints:tuple
    signature:bytes
    def body(self):
        return json.dumps({"s":b64(self.signing_key),"x":b64(self.exchange_key),"e":[str(e) for e in self.endpoints]},separators=(",",":"),sort_keys=True).encode()
    def encode(self):return "ZDM4."+b64(self.body()+self.signature)
    @classmethod
    def create(cls,match,ed,x,endpoints):
        endpoints=tuple(dict.fromkeys(endpoints))
        if not 1<=len(endpoints)<=8:raise ValueError("candidates")
        card=cls(pub(ed),crypto_pub(x),endpoints,b"")
        return cls(card.signing_key,card.exchange_key,endpoints,ed.sign(b"ZD4/join/"+match+card.body()))
    @classmethod
    def decode(cls,match,encoded):
        if not isinstance(encoded,str) or not encoded.startswith("ZDM4.") or len(encoded)>4096:raise ValueError("card")
        try:
            wire=unb64(encoded[5:]);body,sig=wire[:-64],wire[-64:];data=json.loads(body)
            card=cls(unb64(data["s"]),unb64(data["x"]),tuple(Endpoint.parse(x) for x in data["e"]),sig)
            if not 1<=len(card.endpoints)<=8 or card.body()!=body or len(card.exchange_key)!=32:raise ValueError("card")
            Ed25519PublicKey.from_public_bytes(card.signing_key).verify(sig,b"ZD4/join/"+match+body)
            return card
        except (ValueError,InvalidSignature,KeyError,TypeError) as exc:raise ValueError("invalid join card") from exc

def roster_digest(match,cards):
    """Input order fixes players/team assignments. All players must confirm same digest."""
    if not 2<=len(cards)<=10 or len({c.signing_key for c in cards})!=len(cards) or len({c.exchange_key for c in cards})!=len(cards):
        raise ValueError("distinct participants required")
    return hashlib.sha256(b"ZD4/roster/"+match+b"".join(hashlib.sha256(c.body()+c.signature).digest() for c in cards)).digest()

def group_invite(match,secret):
    if len(match)!=16 or len(secret)!=32:raise ValueError("group")
    return "ZDG4."+b64(match+secret)

def parse_group_invite(code):
    if not code.startswith("ZDG4.") or len(code)!=69:raise ValueError("group invite")
    raw=unb64(code[5:])
    if len(raw)!=48:raise ValueError("group invite")
    return raw[:16],raw[16:]

def encode_manifest(match,secret,cards,edges,start,frames,mode):
    from .swarm import connected
    cards=[Card.decode(match,c) for c in cards]
    if len(cards)!=10:raise ValueError("5v5 requires 10 join cards")
    edges=sorted(tuple(sorted(e)) for e in edges)
    if any(len(e)!=2 or e[0]==e[1] or e[0]<0 or e[1]>=10 for e in edges) or len(set(edges))!=len(edges) or not connected(10,edges):raise ValueError("invalid connected graph")
    if not 1<=frames<=36000 or mode not in ("mesh","sparse","weave"):raise ValueError("game config")
    raw=json.dumps(dict(cards=[c.encode() for c in cards],edges=edges,start_at=start,frames=frames,mode=mode,roster_digest=roster_digest(match,cards).hex()),separators=(",",":"),sort_keys=True).encode()
    mac=hmac.digest(secret,b"ZD4/manifest/"+match+raw,"sha256")
    return "ZDMAN4."+b64(raw+mac)

def decode_manifest(match,secret,code):
    if not code.startswith("ZDMAN4.") or len(code)>64000:raise ValueError("manifest")
    wire=unb64(code[7:]);raw,mac=wire[:-32],wire[-32:]
    if not hmac.compare_digest(mac,hmac.digest(secret,b"ZD4/manifest/"+match+raw,"sha256")):raise ValueError("manifest MAC")
    data=json.loads(raw)
    # Canonical reconstruct verifies cards, unique roster, edges, timing config and digest.
    check=encode_manifest(match,secret,data["cards"],data["edges"],data["start_at"],data["frames"],data["mode"])
    if check!=code:raise ValueError("manifest content")
    return data
