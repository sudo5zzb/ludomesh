"""Regional peer-certified world research prototype.
Each player independently simulates its own cell. Cross-region transfers use delayed quorum-certified effects.
No external server. Fixed membership/adjacency and deterministic game semantics in this prototype.
"""
import collections, hashlib, struct
from dataclasses import dataclass
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from cryptography.exceptions import InvalidSignature
from .swarm import SwarmNode,pub
from .swarm_sim import command_for

CLAIM=struct.Struct("!HIIII32s32s") # region, epoch, frame, left, right, state digest, previous claim digest
VOTE=b"Z5V";CERT=b"Z5C";ACK=b"Z5A"
ACK_BODY=struct.Struct("!HI32s")
ZERO=bytes(32)

@dataclass(frozen=True)
class Claim:
    zone:int;epoch:int;frame:int;left:int;right:int;state:bytes;prev:bytes
    def wire(self):return CLAIM.pack(self.zone,self.epoch,self.frame,self.left,self.right,self.state,self.prev)
    @classmethod
    def parse(cls,wire,off=0):return cls(*CLAIM.unpack_from(wire,off))
    def hash(self):return hashlib.sha256(b"ZD5/claim/"+self.wire()).digest()
    def message(self,match):return b"ZD5/cert/"+match+self.wire()

@dataclass(frozen=True)
class Certificate:
    claim:Claim
    signatures:tuple # local seat id, Ed25519 signature
    def wire(self):
        return CERT+self.claim.wire()+bytes([len(self.signatures)])+b"".join(bytes([i])+s for i,s in self.signatures)
    @classmethod
    def parse(cls,wire):
        off=3+CLAIM.size
        if len(wire)<off+1 or wire[:3]!=CERT:raise ValueError("certificate")
        claim=Claim.parse(wire,3);count=wire[off]
        if not count or len(wire)!=off+1+65*count:raise ValueError("certificate size")
        return cls(claim,tuple((wire[off+1+i*65],wire[off+2+i*65:off+66+i*65]) for i in range(count)))

def verify_cert(cert,match,roster,period):
    c=cert.claim;size=len(roster)
    if c.epoch<1 or c.frame!=c.epoch*period or not 2*size//3+1<=len(cert.signatures)<=size:return False
    seen=set()
    try:
        for i,sig in cert.signatures:
            if i in seen or not 0<=i<size:return False
            Ed25519PublicKey.from_public_bytes(roster[i]).verify(sig,c.message(match));seen.add(i)
        return True
    except (InvalidSignature,ValueError):return False

class ZoneState:
    def __init__(self,size):
        self.balances=[10]*size;self.score=0;self.produced=0;self.spent=0
        self.frame=0;self.left=0;self.right=0
    def begin_epoch(self,left,right):
        # Inbound resource is credited to a communal slot; each prior certificate is used once.
        self.balances[0]+=left+right
    def step(self,commands):
        for i,cmd in enumerate(commands):
            if cmd==1:self.balances[i]+=1;self.produced+=1
            elif cmd in (2,3) and self.balances[i]:
                self.balances[i]-=1
                if cmd==2:self.left+=1
                else:self.right+=1
            elif cmd==4 and self.balances[i]:
                self.balances[i]-=1;self.balances[(i+1)%len(self.balances)]+=1
            elif cmd==5 and self.balances[i]:
                self.balances[i]-=1;self.spent+=1;self.score+=1
            elif cmd==6:
                self.score+=0
        self.frame+=1
    def finish(self,zone,epoch,prev):
        left,right=self.left,self.right;self.left=self.right=0
        return Claim(zone,epoch,self.frame,left,right,self.root(),prev)
    def root(self):
        return hashlib.sha256(struct.pack("!IIIIII",self.frame,self.score,self.produced,self.spent,self.left,self.right)+b"".join(struct.pack("!I",b) for b in self.balances)).digest()

def region_match(match,zone):return hashlib.sha256(b"ZD5/region/"+match+struct.pack("!H",zone)).digest()[:16]
def neighbors(zone,zones):return ((zone-1)%zones,(zone+1)%zones)
def publishers(zone,epoch,size):
    return ((zone+epoch)%size,(zone+epoch+size//2)%size)
def targets(zone,epoch,size):
    return ((zone+epoch+1)%size,(zone+epoch+1+size//2)%size)

class Replica:
    def __init__(self,seat,match,private,all_rosters,period=8,cross_delay=2):
        self.seat=seat;self.match=match;self.private=private;self.rosters=all_rosters
        self.size=len(all_rosters[0]);self.zones=len(all_rosters);self.zone,self.local=divmod(seat,self.size)
        self.period=period;self.cross_delay=cross_delay;self.state=ZoneState(self.size)
        self.node=SwarmNode(self.local,region_match(match,self.zone),private,all_rosters[self.zone])
        self.claims={};self.votes=collections.defaultdict(dict);self.certs={};self.prev=ZERO
        self.conflicts=0;self.last_sent={};self.acked=set();self.ack_pending=set()
        self.cert_sources={};self.stats=collections.Counter();self.committed_at={}
        self.local_boundary_wait=0;self.last_target=0
    def attach_claim(self,c):
        self.claims[c.epoch]=c;self.prev=c.hash()
        key=(c.epoch,c.hash())
        self.votes[key][self.local]=self.private.sign(c.message(self.match))
        self.maybe_cert(c)
    def maybe_cert(self,c):
        key=(c.epoch,c.hash());votes=self.votes[key]
        if len(votes)>=2*self.size//3+1 and (c.zone,c.epoch) not in self.certs:
            self.certs[c.zone,c.epoch]=Certificate(c,tuple(sorted(votes.items())[:2*self.size//3+1]))
    def advance(self,target,now):
        self.last_target=target;self.node.wall_target=target
        if self.conflicts:return
        while self.state.frame<min(target,self.node.confirmed):
            f=self.state.frame+1;e=(f-1)//self.period+1
            if (f-1)%self.period==0 and e>self.cross_delay:
                prior=e-self.cross_delay;left,right=neighbors(self.zone,self.zones)
                a=self.certs.get((left,prior));b=self.certs.get((right,prior))
                if not a or not b:
                    self.local_boundary_wait+=1;break
                # Adjacent certificate chains are checked in order at application.
                if prior==1:
                    if a.claim.prev!=ZERO or b.claim.prev!=ZERO:self.conflicts+=1;return
                else:
                    old_a=self.certs.get((left,prior-1));old_b=self.certs.get((right,prior-1))
                    if not old_a or not old_b or a.claim.prev!=old_a.claim.hash() or b.claim.prev!=old_b.claim.hash():
                        self.conflicts+=1;return
                self.state.begin_epoch(a.claim.right,b.claim.left)
            self.state.step(tuple(records[f].command for records in self.node.records))
            self.committed_at[f]=now
            if f%self.period==0:
                c=self.state.finish(self.zone,e,self.prev)
                known=self.certs.get((self.zone,e))
                if known and known.claim!=c:self.conflicts+=1;return
                self.attach_claim(c)
    def receive(self,source,wire,now):
        src_zone,src_local=divmod(source,self.size)
        if wire[:4]==b"ZDM4":
            if src_zone==self.zone:self.node.receive(src_local,wire,now)
            return
        try:
            if wire.startswith(VOTE):
                if src_zone!=self.zone or len(wire)!=3+CLAIM.size+65:return
                c=Claim.parse(wire,3);i=wire[3+CLAIM.size];s=wire[-64:]
                if c.zone!=self.zone or i!=src_local or c.epoch<1 or c.frame!=c.epoch*self.period:return
                key=(c.epoch,c.hash())
                if i not in self.votes[key]:
                    Ed25519PublicKey.from_public_bytes(self.rosters[self.zone][i]).verify(s,c.message(self.match))
                    self.votes[key][i]=s
                if self.claims.get(c.epoch)==c:self.maybe_cert(c)
            elif wire.startswith(CERT):
                cert=Certificate.parse(wire);c=cert.claim
                if c.zone not in (self.zone,*neighbors(self.zone,self.zones)) or not 0<=c.zone<self.zones:return
                key=c.zone,c.epoch;old=self.certs.get(key)
                if old and old.claim==c:
                    self.ack_pending.add((source,c.zone,c.epoch,c.hash()));return
                if not verify_cert(cert,self.match,self.rosters[c.zone],self.period):
                    self.stats["invalid"]+=1;return
                if old and old.claim!=c:self.conflicts+=1;return
                if c.zone==self.zone and c.epoch in self.claims and self.claims[c.epoch]!=c:self.conflicts+=1;return
                self.certs[key]=cert;self.cert_sources[key]=src_zone
                self.ack_pending.add((source,c.zone,c.epoch,c.hash()))
            elif wire.startswith(ACK):
                if len(wire)!=3+ACK_BODY.size:return
                zone,epoch,digest=ACK_BODY.unpack_from(wire,3)
                cert=self.certs.get((zone,epoch))
                if cert and cert.claim.hash()==digest:self.acked.add((source,zone,epoch))
        except (InvalidSignature,ValueError,struct.error,IndexError):
            self.stats["invalid"]+=1
    def send(self,now,emit):
        base=self.zone*self.size
        # Acknowledgements first (small); bounded by the aggregate device link.
        for dst,z,e,h in sorted(self.ack_pending):
            if emit(self.seat,dst,ACK+ACK_BODY.pack(z,e,h),now):
                self.ack_pending.remove((dst,z,e,h))
        # Input packets go only to participants of current region. No other zone sees raw local commands.
        for j in range(self.size):
            if j==self.local:continue
            emit(self.seat,base+j,self.node.packet(j,now,own_only=True),now)
        for e,c in sorted(self.claims.items()):
            if (self.zone,e) in self.certs:continue
            sig=self.votes[e,c.hash()][self.local]
            wire=VOTE+c.wire()+bytes([self.local])+sig
            for j in range(self.size):
                if j==self.local:continue
                dst=base+j;key=(dst,"vote",self.zone,e)
                if now-self.last_sent.get(key,-1e9)>=.12 and emit(self.seat,dst,wire,now):self.last_sent[key]=now
        for (zone,e),cert in sorted(self.certs.items(),key=lambda x:(x[0][1],x[0][0])):
            # Own region proofs: any replica can certify. Two rotating replicas publish across zone boundaries.
            # Foreign proofs: only original ingress recipients distribute within their local committee.
            destinations=set()
            if zone==self.zone:
                if self.local in publishers(zone,e,self.size):
                    destinations.update(base+j for j in range(self.size) if j!=self.local)
                    for other in neighbors(zone,self.zones):
                        destinations.update(other*self.size+j for j in targets(other,e,self.size))
                # If both designated publishers are offline, other replicas may publish after a bounded local wait.
                # This is an independent timeout, not a leader election.
                elif now-self.committed_at.get(e*self.period,now)>.6:
                    destinations.update(base+j for j in range(self.size) if j!=self.local)
                    for other in neighbors(zone,self.zones):
                        destinations.update(other*self.size+j for j in targets(other,e,self.size))
            elif self.local in targets(self.zone,e,self.size):
                destinations.update(base+j for j in range(self.size) if j!=self.local)
            # Once ACK is received, no repeated third-party or participant cert sends on that link.
            for dst in sorted(destinations):
                if (dst,zone,e) in self.acked:continue
                key=(dst,"cert",zone,e)
                if now-self.last_sent.get(key,-1e9)>=.15 and emit(self.seat,dst,cert.wire(),now):self.last_sent[key]=now

def reference(n,size,frames,period=8,cross_delay=2,seed=1):
    """Independent fully replicated same-semantics oracle. Not a production server."""
    zones=n//size;states=[ZoneState(size) for _ in range(zones)];claims={};prev=[ZERO]*zones
    for f in range(1,frames+1):
        e=(f-1)//period+1
        for z,s in enumerate(states):
            if (f-1)%period==0 and e>cross_delay:
                left,right=neighbors(z,zones);old=e-cross_delay
                s.begin_epoch(claims[left,old].right,claims[right,old].left)
            s.step(tuple(command_for(z*size+i,f,seed) for i in range(size)))
        if f%period==0:
            for z,s in enumerate(states):
                c=s.finish(z,e,prev[z]);claims[z,e]=c;prev[z]=c.hash()
    return states,claims

def world_root(roots):return hashlib.sha256(b"ZD5/world/"+b"".join(roots)).hexdigest()
def conservation(states,claims,frames,period,cross_delay):
    """Units either in balances, spent, or in-flight from certified epochs not yet applied."""
    last=frames//period
    applied=max(0,last-cross_delay)
    outstanding=sum(c.left+c.right for (zone,e),c in claims.items() if e>applied)
    genesis=sum(len(s.balances)*10 for s in states)
    return dict(initial=genesis,produced=sum(s.produced for s in states),spent=sum(s.spent for s in states),
                balances=sum(sum(s.balances) for s in states),in_flight=outstanding)
