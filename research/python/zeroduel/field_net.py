"""Network-integrated exact simultaneous effect ticks, with signed leaf bundles.
Same input and game semantics under raw and stripe. No trusted relays.
Everyone verifies all signed inputs; this is not succinct consensus or anti-cheat.
"""
import argparse,collections,hashlib,json,math,random,struct,time
from dataclasses import dataclass
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from .effect_field import Actor,partial,merge,evaluate,naive
from .field_rules import apply_tick,validate,tiled
from .hotspot import Member,digest,pub
from .hotspot_sim import Network,plans_for
from .swarm_sim import pct

# epoch (32-bit), seat (16-bit), x/y/radius/kind bytes, power uint16.
BODY=struct.Struct("!IHBBBBH")
RECORD=BODY.size+64
SIDE=32
GROUP=8
MAX_EPOCHS=4096
def actor_for(seat,epoch,seed,side=SIDE):
    r=random.Random(seed*1000003+seat*10007+epoch*313)
    return Actor(seat%2,r.randrange(side//4,side//2),
                 r.randrange(side//4,side//2),r.randrange(0,10),
                 1+r.randrange(10),r.randrange(2))
@dataclass(frozen=True)
class Record:
    epoch:int;seat:int;actor:Actor;sig:bytes
    def body(self):
        a=self.actor
        return BODY.pack(self.epoch,self.seat,a.x,a.y,a.radius,a.kind,a.power)
    def message(self,match,scope):
        return b"ZD7/field/tick/" + match + scope + self.body()
    def wire(self):return self.body()+self.sig
    @classmethod
    def create(cls,key,match,plan,seat,actor):
        if seat not in plan.leaf_of or actor.team!=seat%2:raise ValueError("seat/team mismatch")
        validate([actor],SIDE)
        obj=cls(plan.epoch,seat,actor,b"")
        return cls(obj.epoch,seat,actor,key.sign(obj.message(match,plan.scope)))
    @classmethod
    def parse(cls,wire):
        if len(wire)!=RECORD: raise ValueError("record size")
        e,i,x,y,r,k,p=BODY.unpack_from(wire)
        return cls(e,i,Actor(i%2,x,y,r,p,k),wire[BODY.size:])
def bundle(records):
    if len(records)!=GROUP:raise ValueError("group size")
    return b"B"+b"".join(r.wire() for r in records)
def root(pairs):
    return hashlib.sha256(b"ZD7/pairs/"+b"".join(struct.pack("!II",*p) for p in pairs)).hexdigest()

class FieldPeer(Member):
    def __init__(self,seat,key,match,roster,mode):
        super().__init__(seat,key,match,roster,"field_"+mode)
        self.strategy=mode
        self.records=collections.defaultdict(dict)
        self.bundles={};self.predictions={};self.pair_roots={};self.hp_trace={}
        self.prediction_time={};self.corrections={};self.cpu=0.
        self.view_hp=10000;self.view_trace={};self.replays=0;self.view_stalled=0;self.max_pending=0
    def strategy_for(self,e):
        return ("raw" if len(self.plans[e].members)<=32 else "stripe") if self.strategy=="adaptive" else self.strategy
    def start(self,plan,now,seed):
        e=plan.epoch
        if not 1<=e<=MAX_EPOCHS or len(plan.members)>4096:raise ValueError("epoch or population")
        self.plans[e]=plan;self.start_times[e]=now
        a=actor_for(self.seat,e,seed)
        rec=Record.create(self.key,self.match,plan,self.seat,a)
        self.records[e][self.seat]=rec
        self.replay_view()
        self.predictions[e]=self.view_hp
        self.prediction_time[e]=now
        ss=plan.members if self.strategy_for(e)=="raw" else plan.seats[plan.leaf_of[self.seat]]
        for dst in ss:self.queue(dst,b"A"+rec.wire(),e,0)
        self.progress(e,now)
    def replay_view(self):
        """Bounded speculative replay from last committed HP, not an authority.
        Missing contributors are neutral; received signed inputs correct the view.
        Exposed HP freezes at the last predicted tick when the horizon exceeds eight.
        """
        hp=self.hp;view={}
        pending=sorted(e for e in self.plans if e>self.applied)
        self.max_pending=max(self.max_pending,len(pending))
        if len(pending)>8:self.view_stalled+=1
        for e in pending[:8]:
            records=self.records[e]
            target=records[self.seat].actor
            dmg=heal=0
            for r in records.values():
                a=r.actor
                if abs(a.x-target.x)>a.radius or abs(a.y-target.y)>a.radius:continue
                if a.kind==0 and a.team!=target.team:dmg+=a.power
                elif a.kind==1 and a.team==target.team:heal+=a.power
            hp=apply_tick(hp,(dmg,heal));view[e]=hp
        self.view_hp=hp;self.view_trace=view;self.replays+=1
    def verified(self,r,plan):
        if r.epoch!=plan.epoch or r.seat not in plan.leaf_of:raise ValueError("scope")
        validate([r.actor],SIDE)
        self.keys[r.seat].verify(r.sig,r.message(self.match,plan.scope))
    def accept(self,records,plan):
        # Atomic validation: never install half a malformed proof.
        for r in records:
            old=self.records[plan.epoch].get(r.seat)
            if old is not None and old!=r:
                self.conflicts+=1;return False
        self.records[plan.epoch].update((r.seat,r) for r in records)
        return True
    def progress(self,e,now):
        if e in self.results or self.conflicts:return
        plan=self.plans[e];leaf=plan.leaf_of[self.seat];records=self.records[e]
        if self.strategy_for(e)=="stripe" and (e,leaf) not in self.bundles and all(i in records for i in plan.seats[leaf]):
            w=bundle(tuple(records[i] for i in plan.seats[leaf]))
            self.bundles[e,leaf]=w
            index=plan.seats[leaf].index(self.seat)
            for t in range(plan.leaves,2*plan.leaves):
                if t==leaf:continue
                for j,dst in enumerate(plan.seats[t]):
                    if (j+t+e)%GROUP==index:self.queue(dst,w,e,1)
        if len(records)!=len(plan.members):
            self.replay_view();return
        begin=time.perf_counter()
        actors=[records[i].actor for i in plan.members]
        # All modes compute identical full vectors using exact fields.
        fields=[partial([records[i].actor for i in plan.seats[t]],SIDE)
                for t in range(plan.leaves,2*plan.leaves)]
        pairs=evaluate(actors,SIDE,merge(fields))
        self.cpu+=time.perf_counter()-begin
        self.pair_roots[e]=root(pairs)
        self.results[e]=pairs[plan.members.index(self.seat)];self.result_time[e]=now
        while self.applied+1 in self.results:
            k=self.applied+1
            self.hp=apply_tick(self.hp,self.results[k])
            self.hp_trace[k]=self.hp
            self.corrections[k]=self.hp-self.predictions[k]
            self.applied=k;self.applied_at[k]=now
        self.replay_view()
    def receive(self,src,w,now):
        if not 0<=src<len(self.keys) or src==self.seat or len(w)>1000:return
        # ACK delivery is pair-authenticated by live transport; simulator trusts source.
        if w[:1]==b"P":
            if len(w)<2:return
            count=w[1];offset=2+8*count
            if not 1<=count<=32 or len(w)<=offset:return
            for i in range(2,offset,8):self.out.pop((src,w[i:i+8]),None)
            w=w[offset:]
        if w[:1]==b"K":
            if len(w)%8==1 and len(w)<=257:
                for i in range(1,len(w),8):self.out.pop((src,w[i:i+8]),None)
            return
        ident=digest(w)
        if (src,ident) in self.seen:
            self.ack_pending[src].add(ident);return
        try:
            kind=w[:1]
            if kind==b"A":
                r=Record.parse(w[1:]);e=r.epoch;plan=self.plans.get(e)
                if not plan or r.seat!=src:return
                ss=plan.members if self.strategy_for(e)=="raw" else plan.seats[plan.leaf_of[self.seat]]
                if src not in ss:return
                self.verified(r,plan)
                if not self.accept((r,),plan):return
            elif kind==b"B":
                if len(w)!=1+GROUP*RECORD:return
                rs=tuple(Record.parse(w[1+i*RECORD:1+(i+1)*RECORD]) for i in range(GROUP))
                e=rs[0].epoch;plan=self.plans.get(e)
                if not plan or self.strategy_for(e)!="stripe" or src not in plan.leaf_of:return
                t=plan.leaf_of[src]
                if tuple(r.seat for r in rs)!=plan.seats[t]:return
                for r in rs:self.verified(r,plan)
                if not self.accept(rs,plan):return
                self.bundles[e,t]=w
            elif kind==b"Q":
                if len(w)!=9:return
                e,t,attempt=struct.unpack("!IHH",w[1:]);plan=self.plans.get(e)
                if not plan or src not in plan.leaf_of or self.seat not in plan.seats.get(t,()):return
                if (e,t) in self.bundles:self.queue(src,self.bundles[e,t],e,1)
            else:return
            self.seen.add((src,ident));self.ack_pending[src].add(ident)
            self.progress(e,now)
        except (InvalidSignature,ValueError,IndexError,struct.error,KeyError):
            self.invalid+=1
    def tick(self,now,emit):
        if self.strategy in ("stripe","adaptive"):
            for e,plan in self.plans.items():
                if self.strategy_for(e)!="stripe" or e in self.results or now-self.start_times[e]<.25:continue
                own=plan.leaf_of[self.seat];j=plan.seats[own].index(self.seat)
                for t in range(plan.leaves,2*plan.leaves):
                    if t==own or (e,t) in self.bundles:continue
                    last,attempt=self.requested.get((e,t),(-1000,0))
                    if now-last>=.25:
                        target=plan.seats[t][(j+own+e+attempt+1)%GROUP]
                        self.queue(target,b"Q"+struct.pack("!IHH",e,t,attempt),e,1)
                        self.requested[e,t]=(now,attempt+1)
        # Reuse bounded-datagram scheduler/ACK machinery; unused v0.6 vote paths stay inactive.
        super().tick(now,emit)

def oracle(n,trace,seed):
    hp=[10000]*n;out={}
    for e,hot in enumerate(trace,1):
        for p in plans_for(n,hot,e):
            actors=[actor_for(i,e,seed) for i in p.members]
            pairs=naive(actors);rr=root(pairs)
            for i,pair in zip(p.members,pairs):
                hp[i]=apply_tick(hp[i],pair);out[e,i]=(pair,rr,hp[i])
    return out

def run(n=64,trace=(8,16,32,64,32,8),seed=1,mode="stripe",loss=.10,cap=128,period=.2,correlated=False,split=False,drain=8):
    start=time.perf_counter()
    keys=[Ed25519PrivateKey.from_private_bytes(hashlib.sha256(b"ZD7/test/"+struct.pack("!II",seed,i)).digest()) for i in range(n)]
    roster=[pub(k) for k in keys];match=seed.to_bytes(16,"big")
    nodes=[FieldPeer(i,k,match,roster,mode) for i,k in enumerate(keys)]
    plans={e:plans_for(n,hot,e) for e,hot in enumerate(trace,1)}
    net=Network(n,seed,loss,cap,correlated,split)
    next_send=0.;last_epoch=0;now=0
    for j in range(math.ceil((len(trace)*period+drain)/.025)):
        now=round(j*.025,6);due=min(len(trace),int(now/period+1e-7)+1)
        while last_epoch<due:
            last_epoch+=1
            for p in plans[last_epoch]:
                for i in p.members:nodes[i].start(p,now,seed)
        net.deliver(nodes,now)
        if all(m.applied==len(trace) for m in nodes):break
        if now+1e-8>=next_send:
            for node in nodes:node.tick(now,net.emit)
            next_send+=.05
    expected=oracle(n,trace,seed);missing=wrong=0;lat=[];hot_lat=[];worst=collections.defaultdict(list);corr=[];pred=[]
    for (e,i),(pair,rr,hp) in expected.items():
        node=nodes[i]
        if e in node.prediction_time:pred.append(node.prediction_time[e]-(e-1)*period)
        if e not in node.hp_trace:
            missing+=1
            if i<trace[e-1]:worst[i].append(False)
            continue
        wrong+=int((node.results[e],node.pair_roots[e],node.hp_trace[e])!=(pair,rr,hp))
        v=node.applied_at[e]-(e-1)*period;lat.append(v);corr.append(abs(node.corrections[e]))
        if i<trace[e-1]:hot_lat.append(v);worst[i].append(v<=.5+1e-8)
    conflict=sum(x.conflicts for x in nodes)
    return dict(n=n,trace=list(trace),seed=seed,mode=mode,loss=loss,cap=cap,period=period,
        correlated=correlated,split=split,expected=len(expected),committed=len(lat),
        missing=missing,wrong=wrong,conflicts=conflict,complete=not(missing or wrong or conflict),
        deadline100=sum(v<=.1+1e-8 for v in lat)/len(expected),
        deadline250=sum(v<=.25+1e-8 for v in lat)/len(expected),
        deadline500=sum(v<=.5+1e-8 for v in lat)/len(expected),
        hot_deadline500=sum(v<=.5+1e-8 for v in hot_lat)/sum(trace),
        worst_hot_seat500=min((sum(v)/len(v) for v in worst.values()),default=0),
        p95_ms=pct(lat,.95),hot_p95_ms=pct(hot_lat,.95),
        local_prediction_p95_ms=pct(pred,.95),prediction_changed=sum(v!=0 for v in corr),
        correction_max=max(corr,default=0),view_replays=sum(x.replays for x in nodes),view_stall_events=sum(x.view_stalled for x in nodes),max_pending_ticks=max(x.max_pending for x in nodes),view_final_errors=sum(x.view_hp!=x.hp for x in nodes if x.applied==len(trace)),packets=net.sent,bytes=sum(net.bytes.values()),
        peak_seat_bytes=max(net.bytes.values(),default=0),
        blocked=net.blocked,external_resources=0,virtual_s=now,wall_s=round(time.perf_counter()-start,3))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--n",type=int,default=64)
    p.add_argument("--trace",default="8,16,32,64,32,8");p.add_argument("--seed",type=int,default=1)
    p.add_argument("--mode",choices=["raw","stripe","adaptive"],default="adaptive")
    p.add_argument("--loss",type=float,default=.10);p.add_argument("--cap",type=int,default=128)
    p.add_argument("--period",type=float,default=.2);p.add_argument("--correlated",action="store_true")
    p.add_argument("--split",action="store_true")
    a=vars(p.parse_args());a["trace"]=tuple(map(int,a["trace"].split(",")))
    print(json.dumps(run(**a),sort_keys=True))
