"""Packet-level scale experiment; each replica independently simulates a region.
Actual Ed25519 input and certificate checks, no physical WAN traffic. A separate
reference computes the same gameplay semantics strictly for offline verification.
"""
import argparse,collections,heapq,json,math,random,time
from .constellation import *
from .swarm_sim import pct
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

class Network:
    def __init__(self,n,size,seed,loss,cap,correlated=False,cluster=False):
        self.n=n;self.size=size;self.seed=seed;self.loss=loss;self.cap=cap
        self.correlated=correlated;self.cluster=cluster
        self.queue=[];self.seq=0;self.sent=0;self.lost=0;self.blocked=0
        self.per_node=collections.Counter();self.per_node_recv=collections.Counter()
        self.slots=collections.Counter();self.type=collections.Counter();self.edges=set()
        self.worst_5=collections.Counter()
    def emit(self,src,dst,wire,now):
        # Signed inputs, votes and certificates run over modeled game datagrams.
        # Estimate 83B per datagram for existing v0.3 encrypted snapshot and IPv4 UDP.
        size=len(wire)+83;slot=int(now/.05+1e-7)
        if size+self.slots[src,slot]>self.cap*1024*.05:
            self.blocked+=1;return False
        self.slots[src,slot]+=size;self.per_node[src]+=size;self.worst_5[src,int(now//5)]+=size
        self.sent+=1;self.type[wire[:3].decode("ascii",errors="replace")]+=1
        self.edges.add(tuple(sorted((src,dst))))
        self.seq+=1
        rng=random.Random((self.seed*1000003+slot*65537+src*53+dst*211+self.seq*7)&0xffffffff)
        # Access outage affects all logical links of one device (rather than individual edges only).
        bad=self.correlated and ((src%17==0 or dst%17==0) and .45<=now<.75)
        # Short island cut between two cell groups. Both sides still make local progress until causal boundary.
        if self.cluster and self.n>=self.size*4 and .5<=now<1.0:
            bad|=(src<self.n//2)!=(dst<self.n//2)
        if bad or rng.random()<self.loss:
            self.lost+=1;return True
        heapq.heappush(self.queue,(now+rng.uniform(.012,.082),self.seq,src,dst,wire,size))
        return True
    def deliver(self,replicas,now):
        while self.queue and self.queue[0][0]<=now:
            _,_,src,dst,wire,size=heapq.heappop(self.queue)
            self.per_node_recv[dst]+=size;replicas[dst].receive(src,wire,now)

def run(n=32,size=8,frames=32,seed=1,loss=.1,cap=128,period=8,cross_delay=2,correlated=False,cluster=False):
    assert n%size==0 and n//size>=3 and 4<=size<=10 and frames%period==0
    start=time.perf_counter();match=seed.to_bytes(16,"big")
    keys=[Ed25519PrivateKey.generate() for _ in range(n)]
    rosters=[tuple(pub(k) for k in keys[i:i+size]) for i in range(0,n,size)]
    replicas=[Replica(i,match,k,rosters,period,cross_delay) for i,k in enumerate(keys)]
    net=Network(n,size,seed,loss,cap,correlated,cluster)
    tick=.05;step=.01;next_send=0.;now=0.;epoch_count=frames//period;target=0
    max_lag=0;sample_count=0;next_sample=0.;lagged=0
    for step_number in range(int((frames*tick+10)/step)):
        now=round(step_number*step,6);target=min(frames,int(now/tick+1e-7)+1)
        net.deliver(replicas,now)
        for r in replicas:
            r.node.wall_target=target
            while r.node.next_frame<=target:
                r.node.submit(command_for(r.seat,r.node.next_frame,seed),now)
            r.advance(target,now)
        if now+1e-8>=next_sample and sample_count<frames:
            for r in replicas:
                lag=max(0,target-r.state.frame);max_lag=max(max_lag,lag);lagged+=int(lag>0)
            next_sample+=tick;sample_count+=1
        done=all(r.state.frame==frames and (r.zone,epoch_count) in r.certs and not r.conflicts for r in replicas)
        if done:break
        if now+1e-8>=next_send:
            for r in replicas:r.send(now,net.emit)
            next_send+=tick
    states,expected=reference(n,size,frames,period,cross_delay,seed)
    verified=all(r.state.root()==states[r.zone].root() for r in replicas)
    local_hashes=[len({r.state.root() for r in replicas[z*size:(z+1)*size]}) for z in range(n//size)]
    final_claims={}
    for z in range(n//size):
        for e in range(1,epoch_count+1):
            values=[r.certs.get((z,e)) for r in replicas[z*size:(z+1)*size]]
            usable=[v for v in values if v]
            if usable:final_claims[z,e]=usable[0].claim
    claims_equal=final_claims==expected
    observed=conservation([replicas[z*size].state for z in range(n//size)],final_claims,frames,period,cross_delay)
    conserved=observed["initial"]+observed["produced"]==observed["spent"]+observed["balances"]+observed["in_flight"]
    latency=[];deadline_total=0
    for r in replicas:
        for (origin,frame),at in r.node.arrivals.items():
            if origin!=r.local and frame<=frames:latency.append(at-(frame-1)*tick)
        deadline_total+=size-1
    den=n*(size-1)*frames
    all_lags=[t-(f-1)*tick for r in replicas for f,t in r.committed_at.items()]
    per_node=list(net.per_node.values());ordered=sorted(per_node)
    expected_claims=len(expected)
    return dict(players=n,group_size=size,regions=n//size,frames=frames,period=period,cross_delay_epochs=cross_delay,seed=seed,loss=loss,
        completed=done and verified and claims_equal and conserved,replicas_match_reference=verified,zone_conflicts=sum(r.conflicts for r in replicas),
        all_zones_consistent=all(x==1 for x in local_hashes),expected_certificates=expected_claims,certificates=len(final_claims),
        certificates_match_reference=claims_equal,world_root=world_root([replicas[z*size].state.root() for z in range(n//size)]),
        reference_root=world_root([s.root() for s in states]),conservation=observed,conserved=conserved,
        local_inputs_expected=den,local_inputs_delivered=len(latency),local_deadline250=round(sum(v<=.2500001 for v in latency)/den,5),
        local_input_p95_ms=pct(latency,.95),commit_p95_ms=pct(all_lags,.95),committed_min=min(r.state.frame for r in replicas),
        max_lag_frames=max_lag,lagged_node_samples=round(lagged/max(1,n*sample_count),5),
        elapsed_virtual=round(now,3),wall_runtime_s=round(time.perf_counter()-start,2),packets=net.sent,lost=net.lost,
        bytes_total=sum(per_node),bytes_per_peer_mean=round(sum(per_node)/n,2),bytes_per_peer_p95=ordered[math.ceil(len(ordered)*.95)-1],
        bytes_per_peer_max=max(per_node),worst_5_window_bytes=max(net.worst_5.values(),default=0),
        approx_peer_upload_kib_s=round(max(per_node)/max(now,.001)/1024,2),cap_kib_s=cap,blocked_attempts=net.blocked,
        links_used=len(net.edges),traffic_by_type=dict(net.type),external_resources=0,
        correlated_access=correlated,split_heal=cluster)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--n",type=int,default=32);p.add_argument("--size",type=int,default=8)
    p.add_argument("--frames",type=int,default=32);p.add_argument("--seed",type=int,default=1);p.add_argument("--loss",type=float,default=.1)
    p.add_argument("--cap",type=int,default=128);p.add_argument("--period",type=int,default=8);p.add_argument("--cross-delay",type=int,default=2)
    p.add_argument("--correlated",action="store_true");p.add_argument("--cluster",action="store_true")
    print(json.dumps(run(**vars(p.parse_args())),sort_keys=True))
