"""Research primitive: certified freeze -> certified activation across region ownership.
Not an automatic consensus or live player migration implementation.
"""
import hashlib,struct
from dataclasses import dataclass
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature

BODY=struct.Struct("!16sIIII32s32s")

@dataclass(frozen=True)
class Transfer:
    entity:bytes
    generation:int
    source:int
    destination:int
    epoch:int
    state_hash:bytes
    checkpoint:bytes
    def body(self):return BODY.pack(self.entity,self.generation,self.source,self.destination,self.epoch,self.state_hash,self.checkpoint)
    def digest(self):return hashlib.sha256(b"ZD5/handoff/"+self.body()).digest()
    def message(self,match,phase):
        if phase not in ("freeze","accept"):raise ValueError("phase")
        return b"ZD5/handoff/"+phase.encode()+b"/"+match+self.body()

@dataclass(frozen=True)
class Proof:
    transfer:Transfer
    phase:str
    signatures:tuple

class Ballot:
    def __init__(self,seat,key,match):
        self.seat=seat;self.key=key;self.match=match;self.signed={}
    def vote(self,transfer,phase):
        k=(transfer.entity,transfer.generation,phase);msg=transfer.message(self.match,phase)
        if k in self.signed and self.signed[k]!=msg:raise ValueError("double vote")
        self.signed[k]=msg
        return self.seat,self.key.sign(msg)

def valid(proof,match,roster,phase):
    t=proof.transfer
    if (proof.phase!=phase or t.source==t.destination or t.generation<1 or
        len(t.entity)!=16 or len(t.state_hash)!=32 or len(t.checkpoint)!=32):return False
    seen=set()
    try:
        for i,sig in proof.signatures:
            if i in seen or not 0<=i<len(roster):return False
            Ed25519PublicKey.from_public_bytes(roster[i]).verify(sig,t.message(match,phase))
            seen.add(i)
        return len(seen)>=2*len(roster)//3+1
    except (InvalidSignature,ValueError,struct.error):return False

@dataclass
class Owned:
    generation:int
    state:bytes
    status:str="active"
    frozen_for:bytes|None=None

class RegionOwnership:
    """State operations only run on an active entry, never on frozen/tombstoned ownership.
    Freeze is irrevocable in this research primitive, so loss may strand an entity.
    """
    def __init__(self,region,match):
        self.region=region;self.match=match;self.records={};self.seen={}
    def genesis(self,entity,state):
        if entity in self.records:raise ValueError("already exists")
        self.records[entity]=Owned(0,state);self.seen[entity]=0
    def can_act(self,entity):
        r=self.records.get(entity);return bool(r and r.status=="active")
    def freeze(self,proof,roster):
        t=proof.transfer;r=self.records.get(t.entity)
        if (t.source!=self.region or not r or r.status!="active" or t.generation!=r.generation+1 or
            hashlib.sha256(r.state).digest()!=t.state_hash or not valid(proof,self.match,roster,"freeze")):return False
        r.status="frozen";r.frozen_for=t.digest();self.seen[t.entity]=t.generation
        return True
    def activate(self,freeze,accept,src_roster,dst_roster,state):
        t=freeze.transfer
        if (t!=accept.transfer or t.destination!=self.region or hashlib.sha256(state).digest()!=t.state_hash or
            t.generation<=self.seen.get(t.entity,-1) or self.can_act(t.entity) or
            not valid(freeze,self.match,src_roster,"freeze") or not valid(accept,self.match,dst_roster,"accept")):return False
        self.records[t.entity]=Owned(t.generation,state);self.seen[t.entity]=t.generation
        return True
    def finalize(self,accept,dst_roster):
        t=accept.transfer;r=self.records.get(t.entity)
        if (not r or r.status!="frozen" or r.frozen_for!=t.digest() or
            not valid(accept,self.match,dst_roster,"accept")):return False
        r.status="tombstone";r.generation=t.generation
        return True
