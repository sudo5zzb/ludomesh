"""Research-only, leaderless checkpoint attestations; NOT consensus or anti-cheat.
All participants must already agree on roster and deterministic game rules.
"""
import struct, collections
from dataclasses import dataclass
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature

HEAD=struct.Struct("!BII32s")
MAGIC=b"ZDC4"
SIZE=len(MAGIC)+HEAD.size+64

@dataclass(frozen=True)
class Vote:
    player:int;epoch:int;frame:int;digest:bytes;signature:bytes
    def body(self):return HEAD.pack(self.player,self.epoch,self.frame,self.digest)
    def signing(self,match_id):return b"ZD4/checkpoint/"+match_id+self.body()
    def wire(self):return MAGIC+self.body()+self.signature
    @classmethod
    def create(cls,key,match_id,player,epoch,frame,digest):
        v=cls(player,epoch,frame,bytes(digest),b"")
        return cls(player,epoch,frame,bytes(digest),key.sign(v.signing(match_id)))
    @classmethod
    def parse(cls,wire):
        if len(wire)!=SIZE or not wire.startswith(MAGIC):raise ValueError("vote")
        p,e,f,d=HEAD.unpack_from(wire,len(MAGIC));return cls(p,e,f,d,wire[-64:])

class Checkpoints:
    def __init__(self,match_id,roster):
        self.match_id=match_id
        self.roster=[Ed25519PublicKey.from_public_bytes(k) for k in roster]
        self.threshold=2*len(roster)//3+1
        self.votes={};self.conflicts=[]
    def accept(self,vote):
        if not 0<=vote.player<len(self.roster) or vote.frame<1:return False
        try:self.roster[vote.player].verify(vote.signature,vote.signing(self.match_id))
        except (ValueError,InvalidSignature):return False
        key=vote.epoch,vote.frame,vote.player
        prev=self.votes.get(key)
        if prev:
            if prev.digest!=vote.digest:self.conflicts.append((prev,vote))
            return False
        self.votes[key]=vote;return True
    def count(self,epoch,frame,digest):
        return sum(v.epoch==epoch and v.frame==frame and v.digest==digest for v in self.votes.values())
    def certified(self,epoch,frame,digest):
        return not self.conflicts and self.count(epoch,frame,digest)>=self.threshold

DROP_HEAD=struct.Struct("!IIB32s")

@dataclass(frozen=True)
class DropProposal:
    epoch:int
    checkpoint:int
    dropped:int
    state_digest:bytes
    def message(self,match_id):
        return b"ZD4/drop/"+match_id+DROP_HEAD.pack(self.epoch,self.checkpoint,self.dropped,self.state_digest)

@dataclass(frozen=True)
class DropCertificate:
    proposal:DropProposal
    signatures:tuple # distinct (player, signature) pairs

class DropBallot:
    """A participant signs at most one explicit removal proposal per epoch.
    Policy/user authorization and agreement on when to propose are intentionally outside this primitive.
    Persistent production vote logs are needed across process restart.
    """
    def __init__(self,player,key,match_id):
        self.player=player;self.key=key;self.match_id=match_id;self.signed={}
    def sign(self,proposal):
        msg=proposal.message(self.match_id)
        prev=self.signed.get(proposal.epoch)
        if prev is not None and prev!=msg:raise ValueError("conflicting proposal for epoch")
        self.signed[proposal.epoch]=msg
        return self.player,self.key.sign(msg)

def verify_drop(cert,match_id,roster,allowed=None):
    p=cert.proposal
    if not 0<=p.dropped<len(roster) or p.checkpoint<1 or len(p.state_digest)!=32:return False
    allowed=set(range(len(roster))) if allowed is None else set(allowed)
    distinct=set()
    try:
        msg=p.message(match_id)
        for signer,signature in cert.signatures:
            if signer in distinct or signer not in allowed:return False
            Ed25519PublicKey.from_public_bytes(roster[signer]).verify(signature,msg)
            distinct.add(signer)
        return len(distinct)>=2*len(roster)//3+1
    except (ValueError,InvalidSignature,struct.error,IndexError):return False
