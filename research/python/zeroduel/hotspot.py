"""Certified exact aggregations for dense encounters. Research protocol; no external service.
For aggregable combat effects only. Local groups sign exact partials; rotating
participant committees can form compact hierarchical reductions, with inclusion proofs.
"""
import hashlib,struct,random,collections
from dataclasses import dataclass
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature
from .swarm import pub

# input block: epoch, player ID, 4 actions; same signed blocks in all comparison arms.
ACT=struct.Struct("!HH4B")
# epoch, encounter, tree node, covered members, six exact sum values, left/right digest
CH=struct.Struct("!HHHH6I32s32s")
ZERO=bytes(32)
def digest(wire):return hashlib.blake2s(wire,digest_size=8).digest()
def plus(a,b):return tuple(x+y for x,y in zip(a,b))
def add_all(vectors):
    result=(0,)*6
    for v in vectors:result=plus(result,v)
    return result

@dataclass(frozen=True)
class Action:
    epoch:int;player:int;commands:tuple;signature:bytes
    def body(self):return ACT.pack(self.epoch,self.player,*self.commands)
    def msg(self,match):return b"ZD6/action/"+match+self.body()
    def wire(self):return b"A"+self.body()+self.signature
    @classmethod
    def create(cls,key,match,epoch,player,seed):
        cmds=tuple((seed+player*7+epoch*3+i*(1+player%3))%4 for i in range(4))
        obj=cls(epoch,player,cmds,b"")
        return cls(epoch,player,cmds,key.sign(obj.msg(match)))
    @classmethod
    def parse(cls,w):
        if len(w)!=1+ACT.size+64 or w[:1]!=b"A":raise ValueError("action")
        e,p,*cmd=ACT.unpack_from(w,1)
        if any(x>3 for x in cmd):raise ValueError("command")
        return cls(e,p,tuple(cmd),w[-64:])
    def contribution(self):
        # 0 neutral, 1 team pressure, 2 team heal, 3 capture. Teams are parity.
        vals=[0]*6
        for c in self.commands:
            if c:vals[(self.player%2)*3+c-1]+=1
        return tuple(vals)

@dataclass(frozen=True)
class Claim:
    epoch:int;encounter:int;node:int;count:int;sums:tuple;left:bytes;right:bytes
    def body(self):return CH.pack(self.epoch,self.encounter,self.node,self.count,*self.sums,self.left,self.right)
    def hash(self):return hashlib.sha256(b"ZD6/claim/"+self.body()).digest()
    def msg(self,match):return b"ZD6/vote/"+match+self.body()
    @classmethod
    def parse(cls,w,off=0):
        e,g,t,n,*rest=CH.unpack_from(w,off)
        return cls(e,g,t,n,tuple(rest[:6]),rest[6],rest[7])
@dataclass(frozen=True)
class Cert:
    claim:Claim;signatures:tuple
    def wire(self):
        return b"C"+self.claim.body()+bytes([len(self.signatures)])+b"".join(struct.pack("!H",i)+s for i,s in self.signatures)
    @classmethod
    def parse(cls,w,off=0):
        if w[off:off+1]!=b"C":raise ValueError("cert")
        c=Claim.parse(w,off+1);p=off+1+CH.size;n=w[p];p+=1
        if n>8 or p+66*n>len(w):raise ValueError("cert length")
        return cls(c,tuple((struct.unpack_from("!H",w,p+66*i)[0],w[p+66*i+2:p+66*(i+1)]) for i in range(n))),p+66*n

@dataclass(frozen=True)
class LeafProof:
    claim:Claim
    actions:tuple
    def wire(self):
        return b"L"+self.claim.body()+bytes([len(self.actions)])+b"".join(a.wire() for a in self.actions)

def parse_proof(w,off=0):
    if w[off:off+1]==b"C":return Cert.parse(w,off)
    if w[off:off+1]!=b"L":raise ValueError("proof")
    c=Claim.parse(w,off+1);p=off+1+CH.size
    n=w[p];p+=1;size=1+ACT.size+64
    if n!=8 or p+n*size>len(w):raise ValueError("leaf proof")
    return LeafProof(c,tuple(Action.parse(w[p+i*size:p+(i+1)*size]) for i in range(n))),p+n*size

class Plan:
    """Pre-agreed encounter membership for an epoch. Leaves are 8 seats.
    Rotating branch committees select two seats from each child subtree.
    """
    def __init__(self,epoch,encounter,members):
        self.epoch=epoch;self.encounter=encounter;self.members=tuple(members)
        if not (0<=epoch<=65535 and 0<=encounter<=65535) or len(set(self.members))!=len(self.members) or any(not isinstance(i,int) or not 0<=i<=65535 for i in self.members):
            raise ValueError("invalid epoch, encounter or duplicate seat")
        members=self.members
        self.scope=hashlib.sha256(b"ZD6/plan/"+struct.pack("!HH",epoch,encounter)+b"".join(struct.pack("!H",i) for i in self.members)).digest()
        self.leaves=len(members)//8
        if len(members)<8 or self.leaves&(self.leaves-1) or len(members)%8:raise ValueError("power-of-two leaf count")
        self.seats={};self.committees={};self.leaf_of={}
        for j in range(self.leaves):
            t=self.leaves+j;ss=self.members[j*8:(j+1)*8]
            self.seats[t]=ss;self.committees[t]=ss
            for p in ss:self.leaf_of[p]=t
        for t in range(self.leaves-1,0,-1):
            a,b=self.seats[2*t],self.seats[2*t+1]
            self.seats[t]=a+b
            rng=random.Random(epoch*100003+encounter*17+t*7919)
            self.committees[t]=tuple(sorted(self.publishers(2*t)+self.publishers(2*t+1)))
    def publishers(self,t):
        c=self.committees[t];p=(self.epoch+t)%len(c)
        return c[p],c[(p+1)%len(c)]
    def threshold(self,t):
        return 2*len(self.committees[t])//3+1

def leaf_claim(plan,t,records):
    ss=plan.seats[t];actions=[records[i] for i in ss]
    root=hashlib.sha256(b"ZD6/leaves/"+b"".join(a.wire() for a in actions)).digest()
    return Claim(plan.epoch,plan.encounter,t,len(ss),add_all(a.contribution() for a in actions),root,ZERO)
def combine(plan,t,left,right):
    a,b=left.claim,right.claim
    if (a.epoch,a.encounter,a.node)!=(plan.epoch,plan.encounter,2*t) or (b.epoch,b.encounter,b.node)!=(plan.epoch,plan.encounter,2*t+1):
        raise ValueError("wrong children")
    return Claim(plan.epoch,plan.encounter,t,a.count+b.count,plus(a.sums,b.sums),a.hash(),b.hash())
def verify_cert(cert,plan,match,keys):
    c=cert.claim;ss=plan.committees.get(c.node,())
    if isinstance(cert,LeafProof):
        if (c.epoch,c.encounter)!=(plan.epoch,plan.encounter) or c.node<plan.leaves or c.node not in plan.seats:return False
        try:
            if tuple(a.player for a in cert.actions)!=plan.seats[c.node] or any(a.epoch!=c.epoch for a in cert.actions):return False
            for a in cert.actions:keys[a.player].verify(a.signature,a.msg(match+plan.scope))
            return leaf_claim(plan,c.node,{a.player:a for a in cert.actions})==c
        except (ValueError,InvalidSignature,IndexError):return False
    if (c.epoch,c.encounter)!=(plan.epoch,plan.encounter) or not ss or c.count!=len(plan.seats[c.node]) or not plan.threshold(c.node)<=len(cert.signatures)<=len(ss):return False
    if sum(c.sums)>4*c.count:return False
    seen=set()
    try:
        for i,s in cert.signatures:
            if i not in ss or i in seen:return False
            keys[i].verify(s,c.msg(match+plan.scope));seen.add(i)
        return True
    except (InvalidSignature,ValueError):return False

def envelope(cert,path):
    data=cert.wire()
    return b"R"+struct.pack("!H",len(data))+data+bytes([len(path)])+b"".join(c.body() for c in path)
def parse_envelope(w):
    if len(w)<4 or w[:1]!=b"R":raise ValueError("envelope")
    length=struct.unpack_from("!H",w,1)[0]
    c,end=parse_proof(w,3)
    if end!=3+length or end>=len(w):raise ValueError("envelope")
    n=w[end]
    if len(w)!=end+1+n*CH.size or n>12:raise ValueError("path")
    return c,tuple(Claim.parse(w,end+1+i*CH.size) for i in range(n))
def included(root,path,target):
    """Check root -> ancestors -> target via committed child hashes.
    Does not independently prove all subtree arithmetic; committees or full audit do.
    """
    if root.claim.node!=1:return False
    if not path:return root.claim==target
    if path[0]!=root.claim:return False
    for parent,child in zip(path,path[1:]+(target,)):
        if (child.epoch,child.encounter)!=(parent.epoch,parent.encounter):return False
        if child.node==2*parent.node:
            if child.hash()!=parent.left:return False
        elif child.node==2*parent.node+1:
            if child.hash()!=parent.right:return False
        else:return False
    return True

def vector_root(sums):
    return hashlib.sha256(b"ZD6/effect/"+struct.pack("!6I",*sums)).hexdigest()
def apply_effect(hp,player,sums,commands):
    team=player%2;other=1-team
    # Same rules across every network strategy. Saturating deterministic integer exact effect.
    attack=sums[other*3];heal=sums[team*3+1]
    return max(0,min(10000,hp-attack+heal+commands.count(0)))
def reward(sums):
    return 0 if sums[2]>=sums[5] else 1

class Member:
    """One simulated consumer; no process-wide shared state of accepted actions."""
    def __init__(self,seat,key,match,roster,mode):
        self.seat=seat;self.key=key;self.match=match;self.keys=[Ed25519PublicKey.from_public_bytes(k) for k in roster]
        self.mode=mode;self.plans={};self.own={};self.actions=collections.defaultdict(dict)
        self.claims={};self.votes=collections.defaultdict(dict);self.certs={};self.roots={};self.results={}
        self.result_time={};self.conflicts=0;self.invalid=0
        self.out={};self.ack_pending=collections.defaultdict(set);self.seen=set()
        self.published=set();self.start_times={};self.repair_at={};self.requested={};self.audit={};self.root_seen_at={};self.hp=10000;self.applied=0;self.applied_at={};self.awards={}
    def mode_for(self,e):
        if self.mode!="adaptive":return self.mode
        n=len(self.plans[e].members)
        return "raw" if n<=32 else "stripe" if n<=128 else "tree_fast"
    def finish(self,e,sums,now):
        if e in self.results:
            if self.results[e]!=sums:self.conflicts+=1
            return
        self.results[e]=sums;self.result_time[e]=now
        while self.applied+1 in self.results:
            k=self.applied+1
            self.hp=apply_effect(self.hp,self.seat,self.results[k],self.own[k].commands)
            self.awards[k]=reward(self.results[k]);self.applied=k;self.applied_at[k]=now
    def queue(self,dst,msg,epo,priority=1):
        if dst==self.seat:return
        k=dst,digest(msg)
        if k not in self.out:self.out[k]=[msg,epo,priority,-1e9]
    def start(self,plan,now,seed):
        e=plan.epoch;self.plans[e]=plan;self.start_times[e]=now
        action=Action.create(self.key,self.match+plan.scope,e,self.seat,seed);self.own[e]=action
        self.actions[e][self.seat]=action
        recipients=plan.members if self.mode_for(e)=="raw" else plan.seats[plan.leaf_of[self.seat]]
        for dst in recipients:self.queue(dst,action.wire(),e,0)
        self.progress(e,now)
    def make_vote(self,plan,c,now):
        k=c.epoch,c.node
        if k in self.claims:
            if self.claims[k]!=c:self.conflicts+=1
            return
        if self.seat not in plan.committees[c.node]:return
        self.claims[k]=c
        sig=self.key.sign(c.msg(self.match+plan.scope));self.votes[k,c.hash()][self.seat]=sig
        w=b"V"+c.body()+struct.pack("!H",self.seat)+sig
        for i in plan.committees[c.node]:self.queue(i,w,c.epoch,1)
        self.form_cert(plan,c,now)
    def form_cert(self,plan,c,now):
        k=c.epoch,c.node
        if k in self.certs:return
        vs=self.votes[k,c.hash()]
        if len(vs)>=plan.threshold(c.node):
            cert=Cert(c,tuple(sorted(vs.items())[:plan.threshold(c.node)]))
            self.install(plan,cert,now)
    def install(self,plan,cert,now):
        c=cert.claim;k=c.epoch,c.node;old=self.certs.get(k)
        if old:
            if old.claim!=c:self.conflicts+=1
            return
        if not verify_cert(cert,plan,self.match,self.keys):
            self.invalid+=1;return
        mine=self.claims.get(k)
        if mine is not None and mine!=c:self.conflicts+=1;return
        self.certs[k]=cert;self.audit[k]=cert
        if self.seat in plan.committees[c.node]:
            self.repair_at[k]=now+.45
            # everyone who assembles the proof knows it; two rotating primary publishers.
            if self.mode_for(c.epoch) in ("stripe","stripe_cert") or self.seat in plan.publishers(c.node):self.publish(plan,cert,now)
        elif self.mode_for(c.epoch) in ("flat","flat_fast") and c.node>=plan.leaves and self.seat in plan.publishers(plan.leaf_of[self.seat]):
            # A receiving player relays the certified partial only inside its own leaf.
            own_leaf=plan.leaf_of[self.seat]
            for i in plan.seats[own_leaf]:self.queue(i,cert.wire(),c.epoch,2)
    def publish(self,plan,cert,now):
        c=cert.claim;k=c.epoch,c.node
        if k in self.published:return
        self.published.add(k)
        # Striping distributes source load across all 8 members, one proof per destination seat.
        # Missing proofs trigger a request to another member, not bulk speculative flooding.
        if self.mode_for(c.epoch) in ("stripe","stripe_cert"):
            if c.node<plan.leaves:return
            members=plan.seats[c.node];index=members.index(self.seat)
            if self.seat in plan.publishers(c.node):
                for dst in members:self.queue(dst,cert.wire(),c.epoch,2)
            for t in range(plan.leaves,2*plan.leaves):
                if t==c.node:continue
                for j,dst in enumerate(plan.seats[t]):
                    if (j+t+c.epoch)%len(members)==index:self.queue(dst,cert.wire(),c.epoch,2)
            return
        # Distribute certificate in own committee (may have missed votes).
        for i in plan.committees[c.node]:self.queue(i,cert.wire(),c.epoch,2)
        if self.mode_for(c.epoch) in ("flat","flat_fast"):
            if c.node<plan.leaves:return
            for t in range(plan.leaves,2*plan.leaves):
                if t==c.node:continue
                for i in plan.publishers(t):self.queue(i,cert.wire(),c.epoch,2)
        elif c.node>1:
            for i in plan.committees[c.node//2]:self.queue(i,cert.wire(),c.epoch,2)
        else:
            self.roots[c.epoch,1]=(cert,())
            self.down(plan,1,cert,())
    def down(self,plan,t,root,path,force=False):
        k=plan.epoch,t
        own=self.certs.get(k)
        if own is None or not included(root,path,own.claim):return
        if self.seat not in plan.committees[t]:return
        tag=(plan.epoch,t,"down")
        if tag in self.published:return
        if self.seat not in plan.publishers(t) and not force:return
        self.published.add(tag)
        if t>=plan.leaves:
            for i in plan.seats[t]:self.queue(i,envelope(root,path),plan.epoch,3)
        else:
            more=path+(own.claim,)
            for child in (2*t,2*t+1):
                for i in plan.committees[child]:self.queue(i,envelope(root,more),plan.epoch,3)
    def progress(self,e,now):
        if e not in self.plans:return
        plan=self.plans[e];leaf=plan.leaf_of[self.seat]
        if self.mode_for(e)=="raw":
            if e not in self.results and all(i in self.actions[e] for i in plan.members):
                self.finish(e,add_all(self.actions[e][i].contribution() for i in plan.members),now)
            return
        if all(i in self.actions[e] for i in plan.seats[leaf]):
            c=leaf_claim(plan,leaf,self.actions[e])
            if self.mode_for(e) in ("flat_fast","tree_fast","stripe"):
                if (e,leaf) not in self.certs:
                    self.claims[e,leaf]=c
                    self.install(plan,LeafProof(c,tuple(self.actions[e][i] for i in plan.seats[leaf])),now)
            else:self.make_vote(plan,c,now)
        if self.mode_for(e) in ("flat","flat_fast","stripe","stripe_cert"):
            if e not in self.results and all((e,t) in self.certs for t in range(plan.leaves,2*plan.leaves)):
                self.finish(e,add_all(self.certs[e,t].claim.sums for t in range(plan.leaves,2*plan.leaves)),now)
            return
        for t in sorted((t for t,ss in plan.committees.items() if t<plan.leaves and self.seat in ss),reverse=True):
            if (e,2*t) in self.certs and (e,2*t+1) in self.certs:
                self.make_vote(plan,combine(plan,t,self.certs[e,2*t],self.certs[e,2*t+1]),now)
        if (e,1) in self.certs and self.seat in plan.committees[1]:
            self.roots[e,1]=(self.certs[e,1],())
            self.down(plan,1,*self.roots[e,1])
        for (ep,t),item in list(self.roots.items()):
            if ep!=e or (e,t) not in self.certs:continue
            root,path=item
            if included(root,path,self.certs[e,t].claim):
                self.down(plan,t,root,path)
                if t==leaf and e not in self.results:
                    self.finish(e,root.claim.sums,now)
    def receive(self,src,w,now):
        if w[:1]==b"P":
            if len(w)<2:return
            count=w[1];offset=2+8*count
            if not 1<=count<=32 or len(w)<=offset:return
            for i in range(2,offset,8):self.out.pop((src,w[i:i+8]),None)
            w=w[offset:]
        if w[:1]==b"K":
            if len(w)%8==1:
                for i in range(1,len(w),8):self.out.pop((src,w[i:i+8]),None)
            return
        ident=digest(w)
        if (src,ident) in self.seen:
            self.ack_pending[src].add(ident);return
        try:
            kind=w[:1]
            if kind==b"A":
                a=Action.parse(w);e=a.epoch;plan=self.plans.get(e)
                if not plan:return
                ss=plan.members if self.mode_for(e)=="raw" else plan.seats[plan.leaf_of[self.seat]]
                if a.player!=src or src not in ss:return
                self.keys[src].verify(a.signature,a.msg(self.match+plan.scope))
                old=self.actions[e].get(src)
                if old and old!=a:self.conflicts+=1;return
                self.actions[e][src]=a
            elif kind==b"V":
                if len(w)!=1+CH.size+2+64:return
                c=Claim.parse(w,1);e=c.epoch;plan=self.plans.get(e);signer=struct.unpack_from("!H",w,1+CH.size)[0]
                if not plan or c.encounter!=plan.encounter or signer!=src or signer not in plan.committees.get(c.node,()) or self.seat not in plan.committees.get(c.node,()):return
                self.keys[signer].verify(w[-64:],c.msg(self.match+plan.scope))
                self.votes[(e,c.node),c.hash()][signer]=w[-64:]
                if self.claims.get((e,c.node))==c:self.form_cert(plan,c,now)
            elif kind in (b"C",b"L"):
                cert,end=parse_proof(w);c=cert.claim;e=c.epoch;plan=self.plans.get(e)
                if not plan or end!=len(w) or c.encounter!=plan.encounter:return
                self.install(plan,cert,now)
            elif kind==b"Q":
                if len(w)!=7:return
                e,t,_=struct.unpack_from("!HHH",w,1);plan=self.plans.get(e)
                if not plan or src not in plan.members or self.seat not in plan.seats.get(t,()) or self.mode_for(e) not in ("stripe","stripe_cert"):return
                cert=self.certs.get((e,t))
                if cert:self.queue(src,cert.wire(),e,2)
            elif kind==b"R":
                root,path=parse_envelope(w);e=root.claim.epoch;plan=self.plans.get(e)
                if not plan or not verify_cert(root,plan,self.match,self.keys) or root.claim.node!=1:return
                # Identify which child subtree the destination belongs to. A receiver may be in more than one committee.
                if not path:t=1
                else:
                    parent=path[-1]
                    cand=[t for t in (2*parent.node,2*parent.node+1) if self.seat in plan.committees.get(t,())]
                    if not cand:return
                    # child subtrees are disjoint by construction
                    t=cand[0]
                self.roots[e,t]=(root,path);self.root_seen_at.setdefault((e,t),now)
                if (e,t) in self.certs and not included(root,path,self.certs[e,t].claim):self.conflicts+=1;return
            else:return
            self.seen.add((src,ident));self.ack_pending[src].add(ident)
            self.progress(e,now)
        except (InvalidSignature,ValueError,IndexError,struct.error):self.invalid+=1
    def tick(self,now,emit):
        for k,when in list(self.repair_at.items()):
            # Backup publisher if primary delivery is too late. Other committee members can replace it.
            if now>=when and k not in self.published and k in self.certs:
                e,t=k;self.publish(self.plans[e],self.certs[k],now)
                self.repair_at.pop(k,None)
        for (e,t),when in list(self.root_seen_at.items()):
            if now-when>=.35 and (e,t,"down") not in self.published and (e,t) in self.certs:
                self.down(self.plans[e],t,*self.roots[e,t],force=True)
        for e,plan in self.plans.items():
            if self.mode_for(e) not in ("stripe","stripe_cert") or e in self.results or now-self.start_times[e]<.25:continue
            own=plan.leaf_of[self.seat];j=plan.seats[own].index(self.seat)
            for t in range(plan.leaves,2*plan.leaves):
                if (e,t) in self.certs:continue
                k=e,t;last,attempt=self.requested.get(k,(-1e9,0))
                if now-last>=.25:
                    members=plan.seats[t]
                    target=members[(j+own+e+attempt+1)%len(members)]
                    if target!=self.seat:self.queue(target,b"Q"+struct.pack("!HHH",e,t,attempt),e,1)
                    self.requested[k]=(now,attempt+1)
        # Fair by epoch, priority, unsent before retransmit, rotating seat order.
        due=[(k,v) for k,v in self.out.items() if v[3]<=now]
        order=int(now/.05+1e-7)*17
        due.sort(key=lambda kv:(kv[1][1],kv[1][2],kv[1][3]>-1e8,(kv[0][0]+order)%len(self.keys)))
        due_dest={k[0] for k,_ in due}
        # Piggyback ACK when an outgoing message is due; otherwise send a small aggregate.
        for dst,ids in list(self.ack_pending.items()):
            if dst in due_dest:continue
            chunk=sorted(ids)[:32]
            if chunk and emit(self.seat,dst,b"K"+b"".join(chunk),now):ids.difference_update(chunk)
            if not ids:self.ack_pending.pop(dst,None)
        for k,v in due:
            dst=k[0];pending=self.ack_pending.get(dst,set())
            chunk=sorted(pending)[:min(32,max(0,(1000-len(v[0])-2)//8))]
            wire=(b"P"+bytes([len(chunk)])+b"".join(chunk)+v[0]) if chunk else v[0]
            if emit(self.seat,dst,wire,now):
                v[3]=now+.12
                if chunk:
                    pending.difference_update(chunk)
                    if not pending:self.ack_pending.pop(dst,None)
            else:continue
        for dst,ids in list(self.ack_pending.items()):
            chunk=sorted(ids)[:32]
            if chunk and emit(self.seat,dst,b"K"+b"".join(chunk),now):ids.difference_update(chunk)
            if not ids:self.ack_pending.pop(dst,None)
