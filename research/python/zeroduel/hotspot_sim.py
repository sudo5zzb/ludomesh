"""Matched hotspot traces; fixed total population, actual signed input/certificate protocol.
Network is an emulator; no real WAN or developer infrastructure.
"""
import argparse,collections,heapq,json,time,random,math,statistics
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from .hotspot import *
from .swarm_sim import pct

class Network:
    def __init__(self,n,seed,loss,cap,correlated=False,split=False):
        self.n=n;self.seed=seed;self.loss=loss;self.cap=cap;self.correlated=correlated;self.split=split
        self.slots=collections.Counter();self.bytes=collections.Counter();self.sent=0;self.lost=0;self.blocked=0;self.seq=0
        self.inflight=[];self.per_window=collections.Counter();self.link_slots=collections.Counter()
    def emit(self,src,dst,wire,now):
        if len(wire)>1000:raise ValueError(f"oversize {len(wire)}")
        slot=int(now/.05+1e-7);size=len(wire)+83
        if size+self.slots[src,slot]>self.cap*1024*.05:self.blocked+=1;return False
        self.slots[src,slot]+=size;self.bytes[src]+=size;self.per_window[src,int(now//5)]+=size
        self.sent+=1
        # Path-level accessible link state and correlated access loss.
        link_slot=(src,dst,slot)
        self.link_slots[link_slot]+=1
        rng=random.Random((self.seed*1000003+slot*65537+src*53+dst*211+self.link_slots[link_slot]*7919)&0xffffffff)
        blackout=self.correlated and ((src%31==0 or dst%31==0) and .4<=now<.65)
        if self.split and .6<=now<1.0:
            blackout|=(src<self.n//2)!=(dst<self.n//2)
        if blackout or rng.random()<self.loss:self.lost+=1;return True
        self.seq+=1;heapq.heappush(self.inflight,(now+rng.uniform(.012,.082),self.seq,src,dst,wire))
        return True
    def deliver(self,nodes,now):
        while self.inflight and self.inflight[0][0]<=now:
            _,_,src,dst,wire=heapq.heappop(self.inflight)
            nodes[dst].receive(src,wire,now)

def plans_for(n,hot,e,visible=False):
    if n%8 or hot>n or hot<8 or hot%8:raise ValueError("size")
    # same fixed total population: active causal encounter plus independent cold 8-player cells.
    # For visible-only crowd, all groups remain local regardless of apparent proximity.
    first=8 if visible else hot
    groups=[tuple(range(first))]+[tuple(range(start,start+8)) for start in range(first,n,8)]
    return [Plan(e,j,ss) for j,ss in enumerate(groups)]

def run(mode="tree",n=128,trace=(8,16,32,64,128,64,32,16,8),seed=1,loss=.1,cap=128,period=.2,visible=False,correlated=False,split=False,drain=8):
    start=time.perf_counter();keys=[Ed25519PrivateKey.from_private_bytes(hashlib.sha256(b"ZD6/simulation-only/"+struct.pack("!II",seed,i)).digest()) for i in range(n)];roster=[pub(k) for k in keys]
    match=seed.to_bytes(16,"big");nodes=[Member(i,k,match,roster,mode) for i,k in enumerate(keys)]
    plans={e:plans_for(n,hot,e,visible) for e,hot in enumerate(trace,1)}
    net=Network(n,seed,loss,cap,correlated,split)
    step=.025;send_period=.05;next_send=0.;last_epoch=0;now=0
    for j in range(math.ceil((len(trace)*period+drain)/step)):
        now=round(j*step,6);due=min(len(trace),int(now/period+1e-7)+1)
        while last_epoch<due:
            last_epoch+=1
            for p in plans[last_epoch]:
                for i in p.members:nodes[i].start(p,now,seed)
        net.deliver(nodes,now)
        if all(len(m.results)==len(trace) for m in nodes):break
        if now+1e-7>=next_send:
            for node in nodes:node.tick(now,net.emit)
            next_send+=send_period
    proof_errors=0;missing=0;durations=[];hot_lat=[];cold_lat=[];applied_hot=[];seat_hot=collections.defaultdict(list);by_stage=[];expected_hp=[10000]*n
    unique_awards=0;award_disagreement=0
    for e,groups in plans.items():
        expected_stage=0;arrived_stage=0;times=[];hot=trace[e-1]
        for p in groups:
            # Independent reference from exact same commands. No runtime authority or state changes.
            cmds={i:tuple((seed+i*7+e*3+k*(1+i%3))%4 for k in range(4)) for i in p.members} if False else {i:tuple((seed+i*7+e*3+k*(1+i%3))%4 for k in range(4)) for i in p.members}
            vals=add_all(Action(e,i,cmds[i],b"").contribution() for i in p.members)
            award=reward(vals);awards=set();unique_awards+=1
            for i in p.members:
                node=nodes[i];expected_hp[i]=apply_effect(expected_hp[i],i,vals,cmds[i])
                expected_stage+=1
                result=node.results.get(e)
                if result is None:
                    if i<hot:seat_hot[i].append(False)
                    missing+=1;continue
                if result!=vals:proof_errors+=1
                awards.add(node.awards.get(e,award))
                if i<hot:
                    latency=node.result_time[e]-(e-1)*period
                    hot_lat.append(latency);seat_hot[i].append(latency<=.5+1e-8)
                    if e in node.applied_at:applied_hot.append(node.applied_at[e]-(e-1)*period)
                else:cold_lat.append(node.result_time[e]-(e-1)*period)
                if i<hot:times.append(node.result_time[e]-(e-1)*period);arrived_stage+=1
                durations.append(node.result_time[e]-(e-1)*period)
            if len(awards)>1 or (awards and award not in awards):award_disagreement+=1
        by_stage.append(dict(epoch=e,hot=hot,hot_delivered=arrived_stage,deadline250=round(sum(x<=.25+1e-8 for x in times)/hot,5),
                             deadline500=round(sum(x<=.5+1e-8 for x in times)/hot,5),p95_ms=pct(times,.95)))
    hp_errors=sum(node.hp!=expected_hp[i] for i,node in enumerate(nodes))
    expected=n*len(trace);hot_expected=sum(trace);cold_expected=expected-hot_expected
    # Offline recursive evidence audit. Each logical cert may have different valid signer subsets; compare claim digest.
    corpus={};audit_conflicts=0
    for m in nodes:
        for (e,t),cert in m.audit.items():
            p=m.plans[e];k=(e,p.encounter,t)
            old=corpus.get(k)
            if old and old.claim!=cert.claim:audit_conflicts+=1
            corpus[k]=cert
    audit_invalid=0
    if mode!="raw":
        for e,groups in plans.items():
            for p in groups:
                # adaptive raw epochs have no certs; flat epochs only leaf certs.
                for t in range(p.leaves,2*p.leaves):
                    c=corpus.get((e,p.encounter,t))
                    if c:
                        if not verify_cert(c,p,match,nodes[p.members[0]].keys):audit_invalid+=1
                        records={i:nodes[i].own[e] for i in p.seats[t]}
                        if c.claim!=leaf_claim(p,t,records):audit_invalid+=1
                for t in range(p.leaves-1,0,-1):
                    c=corpus.get((e,p.encounter,t))
                    if c:
                        a=corpus.get((e,p.encounter,2*t));b=corpus.get((e,p.encounter,2*t+1))
                        if not a or not b or not verify_cert(c,p,match,nodes[p.members[0]].keys) or c.claim!=combine(p,t,a,b):audit_invalid+=1
    times=[x for x in net.bytes.values()]
    return dict(mode=mode,n=n,trace=list(trace),visible=visible,seed=seed,loss=loss,cap=cap,period=period,correlated=correlated,split=split,
        completed=missing==proof_errors==hp_errors==award_disagreement==audit_conflicts==audit_invalid==0 and not any(x.conflicts for x in nodes),
        expected=expected,received=len(durations),missing=missing,wrong_effect=proof_errors,hp_errors=hp_errors,award_disagreement=award_disagreement,
        audit_conflicts=audit_conflicts,audit_invalid=audit_invalid,member_conflicts=sum(m.conflicts for m in nodes),certificates=len(corpus),unique_awards_reference=unique_awards,
        deadline250=round(sum(x<=.25+1e-8 for x in durations)/expected,5),deadline500=round(sum(x<=.5+1e-8 for x in durations)/expected,5),
        hot_deadline250=round(sum(x<=.25+1e-8 for x in hot_lat)/hot_expected,5),hot_deadline500=round(sum(x<=.5+1e-8 for x in hot_lat)/hot_expected,5),
        cold_deadline500=round(sum(x<=.5+1e-8 for x in cold_lat)/max(1,cold_expected),5),hot_p95_ms=pct(hot_lat,.95),hot_applied_p95_ms=pct(applied_hot,.95),hot_applied_deadline500=round(sum(x<=.5+1e-8 for x in applied_hot)/hot_expected,5),worst_hot_seat_deadline500=round(min((sum(x)/len(x) for x in seat_hot.values()),default=0),5),
        cold_p95_ms=pct(cold_lat,.95),p95_ms=pct(durations,.95),packets=net.sent,bytes_total=sum(times),max_seat_bytes=max(times,default=0),
        max_seat_avg_kib_s=round(max(times,default=0)/max(now,.001)/1024,2),blocked=net.blocked,actual_loss=round(net.lost/max(1,net.sent),4),
        worst_5_window_bytes=max(net.per_window.values(),default=0),elapsed_virtual=round(now,3),wall_s=round(time.perf_counter()-start,2),
        by_stage=by_stage,external_resources=0)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--mode",choices=["raw","flat","tree","flat_fast","tree_fast","stripe","stripe_cert","adaptive"],default="adaptive")
    p.add_argument("--n",type=int,default=128);p.add_argument("--trace",default="8,16,32,64,128")
    p.add_argument("--seed",type=int,default=1);p.add_argument("--loss",type=float,default=.1);p.add_argument("--cap",type=int,default=128)
    p.add_argument("--period",type=float,default=.2);p.add_argument("--visible",action="store_true");p.add_argument("--correlated",action="store_true");p.add_argument("--split",action="store_true")
    a=vars(p.parse_args());a["trace"]=tuple(map(int,a["trace"].split(",")))
    print(json.dumps(run(**a),sort_keys=True))
