"""Ten-player research engine: authenticated inputs, bounded rollback, no authority node.
Transport-independent packet scheduler; production input signatures are Ed25519.
"""
import hashlib, struct, collections, hmac
from dataclasses import dataclass
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from cryptography.exceptions import InvalidSignature
from .quorum import verify_drop

MAGIC=b"ZDM4"
HDR=struct.Struct("!4sBBBB") # sender, roster size, record count, shortcut request flag
RECORD_HEAD=struct.Struct("!BIB") # player, frame, command
INV=struct.Struct("!II") # contiguous frame and next 32-frame bitmap
RECORD_SIZE=RECORD_HEAD.size+64
MAX_PAYLOAD=1000
MAX_FRAME_AHEAD=256
COMMANDS=range(7)

def pub(key):return key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)

@dataclass(frozen=True)
class SignedInput:
    origin:int
    frame:int
    command:int
    signature:bytes
    def wire(self):return RECORD_HEAD.pack(self.origin,self.frame,self.command)+self.signature
    def message(self,match_id):return b"ZD4/input/"+match_id+RECORD_HEAD.pack(self.origin,self.frame,self.command)
    @classmethod
    def sign(cls,key,match_id,origin,frame,command):
        row=cls(origin,frame,command,b"")
        return cls(origin,frame,command,key.sign(row.message(match_id)))
    @classmethod
    def read(cls,wire,offset):
        o,f,c=RECORD_HEAD.unpack_from(wire,offset)
        return cls(o,f,c,wire[offset+RECORD_HEAD.size:offset+RECORD_SIZE])

def connected(n,edges):
    found={0};front=[0]
    while front:
        u=front.pop()
        for a,b in edges:
            if u not in (a,b):continue
            v=b if a==u else a
            if v not in found:found.add(v);front.append(v)
    return len(found)==n

def normalize_edges(edges):
    return set(tuple(sorted((a,b))) for a,b in edges if a!=b)

def complete_graph(n):return {(i,j) for i in range(n) for j in range(i+1,n)}

def circulant(n,offsets=(1,4)):
    return normalize_edges((i,(i+k)%n) for i in range(n) for k in offsets)

def plan_graph(n,available,degree=4):
    """Deterministic, all endpoints can independently calculate from same link evidence.
    available maps (u,v)->estimated RTT milliseconds, actual reachability from direct probes.
    First ensure connected; then favor underconnected vertices and low-latency links.
    Does not discover links or magically bridge a network partition.
    """
    avail={tuple(sorted(k)):v for k,v in available.items() if k[0]!=k[1]}
    parent=list(range(n));degrees=[0]*n;chosen=set()
    def root(u):
        while parent[u]!=u:parent[u]=parent[parent[u]];u=parent[u]
        return u
    def add(e):
        a,b=e;parent[root(a)]=root(b);chosen.add(e);degrees[a]+=1;degrees[b]+=1
    for e in sorted(avail,key=lambda e:(avail[e],e)):
        if root(e[0])!=root(e[1]):add(e)
    if not connected(n,chosen):raise ValueError("participants form disconnected islands")
    budget=n*degree//2
    while len(chosen)<budget:
        rest=[e for e in avail if e not in chosen]
        if not rest:break
        # Prefer improving minimum degree, then balance, then cost/IDs.
        e=min(rest,key=lambda e:(max(degrees[e[0]],degrees[e[1]]),degrees[e[0]]+degrees[e[1]],avail[e],e))
        add(e)
    return chosen

@dataclass(frozen=True)
class Arena:
    frame:int
    # Each hero: lane, position, hp, respawn ticks
    heroes:tuple
    points:tuple
    @classmethod
    def create(cls,n):
        return cls(0,tuple((i%3,2 if i<n//2 else 18,100,0) for i in range(n)),(0,0))
    def step(self,commands):
        n=len(self.heroes);half=n//2
        out=[];attack=[];pts=list(self.points)
        for i,((lane,pos,hp,resp),cmd) in enumerate(zip(self.heroes,commands)):
            team=i//half
            if resp:
                out.append((lane,2 if team==0 else 18,100 if resp==1 else 0,resp-1));attack.append(False);continue
            if cmd==1:pos=min(20,pos+1)
            elif cmd==2:pos=max(0,pos-1)
            elif cmd==3:lane=max(0,lane-1)
            elif cmd==4:lane=min(2,lane+1)
            elif cmd==6:hp=min(100,hp+1)
            out.append((lane,pos,hp,0));attack.append(cmd==5)
        damage=[0]*n
        for i,do in enumerate(attack):
            if not do:continue
            lane,pos,hp,resp=out[i]
            others=[j for j,(l,p,h,r) in enumerate(out) if j//half!=i//half and not r and l==lane and abs(p-pos)<=2]
            if others:
                j=min(others,key=lambda j:(abs(out[j][1]-pos),j));damage[j]+=12
        for i,(lane,pos,hp,resp) in enumerate(out):
            if resp:continue
            hp=max(0,hp-damage[i])
            if hp==0:pts[1-i//half]+=1;out[i]=(lane,pos,0,20)
            else:
                out[i]=(lane,pos,hp,0)
                if (i<half and pos==20) or (i>=half and pos==0):pts[i//half]+=1
        return Arena(self.frame+1,tuple(out),tuple(pts))
    def digest(self):
        payload=struct.pack("!III",self.frame,*self.points)+b"".join(struct.pack("!4B",*h) for h in self.heroes)
        return hashlib.sha256(payload).hexdigest()

class SwarmNode:
    def __init__(self,index,match_id,private,roster,prediction=8,predictor="hold"):
        self.id=index;self.match_id=match_id;self.private=private;self.roster=tuple(roster);self.n=len(roster)
        if not 2<=self.n<=10 or not 0<=index<self.n or pub(private)!=roster[index]:raise ValueError("roster")
        if len(match_id)!=16 or len(set(roster))!=self.n:raise ValueError("unique group identity")
        self.keys=[Ed25519PublicKey.from_public_bytes(k) for k in roster]
        self.records=[{} for _ in roster];self.high=[0]*self.n
        self.inventories={};self.last_sent={};self.newest=[0]*self.n
        self.prediction=prediction;self.predictor=predictor;self.state=Arena.create(self.n);self.snapshots={0:self.state}
        self.commands={};self.dirty=None;self.conflict=False
        self.stats=collections.Counter();self.arrivals={};self.wire_bytes=0
        self.next_frame=1;self.wall_target=0;self.max_rollback=0;self.epoch=0;self.bots={}
        self.last_seen={};self.direct_requests={};self.activated=set();self.extra_until=0
    @property
    def confirmed(self):
        return min(max(h,self.wall_target) if i in self.bots and h>=self.bots[i]-1 else h for i,h in enumerate(self.high))
    def apply_drop(self,certificate):
        """Install a pre-agreed quorum certificate at a fully known checkpoint.
        No automatic timeout voting. A removed slot supplies neutral deterministic inputs;
        retain 10 hero slots, no input forgery and no server.
        """
        p=certificate.proposal
        if (p.epoch!=self.epoch or p.dropped==self.id or p.dropped in self.bots or
            p.checkpoint!=self.confirmed or p.checkpoint not in self.snapshots or
            bytes.fromhex(self.snapshots[p.checkpoint].digest())!=p.state_digest or
            not verify_drop(certificate,self.match_id,self.roster,set(range(self.n))-set(self.bots))):
            return False
        # Restrict this prototype to an exactly agreed certified checkpoint.
        self.bots[p.dropped]=p.checkpoint+1
        self.records[p.dropped]={f:r for f,r in self.records[p.dropped].items() if f<=p.checkpoint}
        self.high[p.dropped]=self.newest[p.dropped]=p.checkpoint
        self.state=self.snapshots[p.checkpoint]
        self.snapshots={f:v for f,v in self.snapshots.items() if f<=p.checkpoint}
        self.commands={f:v for f,v in self.commands.items() if f<=p.checkpoint}
        self.dirty=None;self.epoch+=1
        return True
    def _insert(self,record,now,local=False):
        if not 0<=record.origin<self.n or not 1<=record.frame<=self.wall_target+MAX_FRAME_AHEAD or record.command not in COMMANDS:
            self.stats["invalid"]+=1;return False
        if record.origin in self.bots and record.frame>=self.bots[record.origin]:return False
        table=self.records[record.origin];old=table.get(record.frame)
        if old and old.wire()==record.wire():return False
        if not local:
            try:self.keys[record.origin].verify(record.signature,record.message(self.match_id))
            except (ValueError,InvalidSignature):
                self.stats["invalid"]+=1;return False
        if old:
            # A valid conflicting signature is evidence; stop confirmed gameplay.
            self.conflict=True;self.stats["equivocation"]+=1;return False
        table[record.frame]=record;self.newest[record.origin]=max(self.newest[record.origin],record.frame)
        self.arrivals[(record.origin,record.frame)]=now
        while self.high[record.origin]+1 in table:self.high[record.origin]+=1
        if record.frame<=self.state.frame and self.commands[record.frame][record.origin]!=record.command:
            self.dirty=record.frame if self.dirty is None else min(self.dirty,record.frame)
        return True
    def submit(self,command,now):
        if command not in COMMANDS:raise ValueError("command")
        frame=self.next_frame;self.next_frame+=1
        rec=SignedInput.sign(self.private,self.match_id,self.id,frame,command)
        assert self._insert(rec,now,True)
        return rec
    def inventory(self):
        result=[]
        for origin,h in enumerate(self.high):
            if origin in self.bots and h>=self.bots[origin]-1:
                result.append((max(h,self.wall_target),0));continue
            bits=0
            for f in range(h+1,min(h+33,self.newest[origin]+1)):
                if f in self.records[origin]:bits|=1<<(f-h-1)
            result.append((h,bits))
        return result
    @staticmethod
    def known(row,frame):
        h,bits=row
        return frame<=h or (0<frame-h<=32 and bool(bits>>(frame-h-1)&1))
    def packet(self,dest,now,own_only=False,urgent=False,roles=None,max_payload=MAX_PAYLOAD):
        capacity=max(0,(min(max_payload,MAX_PAYLOAD)-HDR.size-INV.size*(1 if own_only else self.n))//RECORD_SIZE)
        remote=self.inventories.get(dest,[(0,0)]*self.n)
        origins=[self.id] if own_only else [self.id]+[i for i in range(self.n) if i!=self.id]
        # Fast lane: latest unknown input per origin; repair lane: oldest gaps.
        # A 60 ms retransmit interval prevents all neighbors resending every duplicate immediately.
        latest=[];repair=[]
        for o in origins:
            h=remote[o][0];top=self.newest[o]
            # Bounded scan around acknowledged frontier and recent input; no unbounded history traversal.
            lo=max(1,h+1);hi=min(top,h+MAX_FRAME_AHEAD)
            missing=[f for f in range(lo,hi+1) if f in self.records[o] and not self.known(remote[o],f)]
            if roles is not None:
                # A preselected primary forwards instantly; second path waits briefly for inventory;
                # other neighbors perform repairs only when the gap persists. All data stays in game peers.
                wait=(0,.06,.16)[roles.get(o,2)]
                missing=[f for f in missing if now-self.arrivals[o,f]+1e-8>=wait]
            if not missing:continue
            for f in missing:
                last=self.last_sent.get((dest,o,f),-1e9)
                if now-last>=.06:repair.append((f,o))
            recent=missing[-1];last=self.last_sent.get((dest,o,recent),-1e9)
            if now-last>=.04:latest.append((recent,o))
        # Prioritize newest own input, rotate peer-origin tie-break to avoid starvation.
        latest.sort(key=lambda x:(x[1]!=self.id, -x[0], (x[1]+int(now*20))%self.n))
        repair.sort()
        fast=min(capacity,max(1,capacity-4)) if not own_only else capacity
        picked=latest[:fast]
        for row in repair:
            if row not in picked:picked.append(row)
            if len(picked)>=capacity:break
        for row in latest:
            if row not in picked and len(picked)<capacity:picked.append(row)
        picked=picked[:capacity]
        for f,o in picked:self.last_sent[(dest,o,f)]=now
        inv=self.inventory()
        if own_only:inv=[inv[dest]]
        wire=HDR.pack(MAGIC,self.id,self.n,len(picked),int(urgent)|(2 if own_only else 0))+b"".join(INV.pack(*row) for row in inv)+b"".join(self.records[o][f].wire() for f,o in picked)
        self.stats["packets"]+=1;self.stats["records_sent"]+=len(picked)
        self.wire_bytes+=len(wire)
        return wire
    def receive(self,source,wire,now):
        if len(wire)<HDR.size+INV.size or len(wire)>MAX_PAYLOAD:return
        magic,claimed,n,count,flags=HDR.unpack_from(wire)
        compact=bool(flags&2);off=HDR.size+INV.size*(1 if compact else self.n)
        if magic!=MAGIC or source!=claimed or source==self.id or n!=self.n or flags&~3 or len(wire)!=off+count*RECORD_SIZE:return
        if flags&1:self.direct_requests[source]=now
        prior=self.inventories.get(source,[(0,0)]*self.n)
        new_inv=list(prior)
        if compact:new_inv[self.id]=INV.unpack_from(wire,HDR.size)
        else:new_inv=[INV.unpack_from(wire,HDR.size+i*INV.size) for i in range(self.n)]
        # Merge monotone ACK frontiers, not stale out-of-order snapshots.
        merged=[]
        for (h,b),(old_h,old_b) in zip(new_inv,prior):
            if h<old_h:merged.append((old_h,old_b))
            elif h==old_h:merged.append((h,b|old_b))
            else:merged.append((h,b))
        self.inventories[source]=merged;self.last_seen[source]=now
        for i in range(count):self._insert(SignedInput.read(wire,off+i*RECORD_SIZE),now)
    def _step(self,frame):
        # Neutral prediction is intentionally simple; can substitute game-aware input predictor.
        previous=self.commands.get(frame-1,(0,)*self.n)
        cmds=tuple(0 if i in self.bots and frame>=self.bots[i] else table[frame].command if frame in table else previous[i] if self.predictor=="hold" else 0 for i,table in enumerate(self.records))
        self.commands[frame]=cmds;self.state=self.state.step(cmds);self.snapshots[frame]=self.state
    def advance(self,target):
        self.wall_target=max(self.wall_target,target)
        if self.conflict:return
        old=self.state.frame
        if self.dirty is not None:
            start=self.dirty;self.state=self.snapshots[start-1]
            depth=old-start+1;self.stats["rollbacks"]+=1;self.stats["resimulated_frames"]+=depth
            self.max_rollback=max(self.max_rollback,depth)
            for f in range(start,old+1):self._step(f)
            self.dirty=None
        ceiling=min(target,self.confirmed+self.prediction)
        for f in range(self.state.frame+1,ceiling+1):self._step(f)
    def confirmed_hash(self):
        f=min(self.confirmed,self.state.frame)
        return self.snapshots[f].digest() if not self.conflict else None
