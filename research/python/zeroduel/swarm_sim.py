"""Deterministic packet-level network emulator for 10 independently executing game peers.
No packets leave this process. Uses the actual signed game packet codec and scheduler.
"""
import collections,heapq,random,math,time,json,statistics
from .swarm import *
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

def pct(values,p):
    return round(sorted(values)[max(0,math.ceil(len(values)*p)-1)]*1000,1) if values else None

def command_for(player,frame,seed):
    # Intentional runs of consistent actions plus changes; not independent random every tick.
    return ((frame//4)+player*3+(frame//17)*2+seed)%7

class Network:
    def __init__(self,n,available,seed,loss,burst=False,isolate=False,edge_failure=False,upload_kib=0):
        self.n=n;self.available=normalize_edges(available);self.seed=seed;self.loss=loss
        self.burst=burst;self.isolate=isolate;self.edge_failure=edge_failure;self.upload_kib=upload_kib;self.inflight=[];self.seq=0
        self.slot_usage=collections.Counter();self.budget_drops=0
        self.sent=0;self.dropped=0;self.bytes=0;self.per_node=collections.Counter()
        self.active_edges=set()
    def send(self,src,dst,wire,now):
        e=tuple(sorted((src,dst)));assert e in self.available
        self.sent+=1;self.bytes+=len(wire)+83 # v0.3 snapshot+AEAD+IPv4/UDP estimated overhead
        self.per_node[src]+=len(wire)+83;self.active_edges.add(e)
        # Hard upload cap per 50ms slot: deliberately harsh finite budget model, no queue.
        # Report offered bytes, including packets dropped at this modeled sender bottleneck.
        if self.upload_kib:
            key=(src,int(now/.05+1e-7))
            self.slot_usage[key]+=len(wire)+83
            if self.slot_usage[key]>self.upload_kib*1024*.05:
                self.dropped+=1;self.budget_drops+=1;return
        slot=round(now*1000)
        rng=random.Random((self.seed*1000003+slot*1009+src*53+dst*211)&0xffffffff)
        blackout=(self.isolate and 9 in (src,dst) and 2.5<=now<3.3) or (self.edge_failure and now>=2 and e in {(0,1),(2,3),(4,5),(6,7),(8,9)})
        edge_burst=self.burst and ((now+e[0]*.11+e[1]*.07)%2)<.3
        if blackout or edge_burst or rng.random()<self.loss:
            self.dropped+=1;return
        self.seq+=1
        delay=rng.uniform(.012,.082)
        heapq.heappush(self.inflight,(now+delay,self.seq,src,dst,wire))
    def receive(self,nodes,now):
        while self.inflight and self.inflight[0][0]<=now:
            at,_,src,dst,wire=heapq.heappop(self.inflight)
            nodes[dst].receive(src,wire,now)

def neighbors(edges,i):
    return sorted(b if a==i else a for a,b in edges if i in (a,b))

class Policy:
    def __init__(self,n,base,available,mode):
        self.base=[set(neighbors(base,i)) for i in range(n)]
        self.available=[set(neighbors(available,i)) for i in range(n)]
        self.mode=mode;self.extra=[{} for _ in range(n)]
        self.activated=0
        self.forward={}
        # Deterministic shortest-hop tree plus a candidate backup parent per origin/dest.
        # All nodes can compute the same table from the same agreed graph, no runtime leader.
        for origin in range(n):
            distance={origin:0};queue=collections.deque([origin])
            while queue:
                u=queue.popleft()
                for v in self.base[u]:
                    if v not in distance:distance[v]=distance[u]+1;queue.append(v)
            for dest in range(n):
                if origin==dest:continue
                parents=sorted(self.base[dest],key=lambda u:(distance.get(u,100), (u+origin)%n))
                for rank,src in enumerate(parents):
                    self.forward.setdefault((src,dest),{})[origin]=min(rank,2)
    def routes(self,node,t):
        i=node.id;base=self.base[i]
        if self.mode not in ("adaptive","weave","budget","budget2"):return [(p,False,False) for p in sorted(base)]
        current=self.extra[i]
        for peer,until in list(current.items()):
            if until<t:del current[peer]
        lag=[(node.wall_target-node.high[p],p) for p in self.available[i] if p not in base]
        need=set()
        for delay,p in sorted(lag,reverse=True)[:(1 if self.mode in ("weave","budget2") else 2)]:
            if delay>=(4 if self.mode in ("weave","budget2") else 3):
                if p not in current:self.activated+=1
                current[p]=t+.2;need.add(p)
        # Reciprocal short response, never recursively refresh a lease from ordinary traffic.
        for peer,last in node.direct_requests.items():
            if peer in self.available[i] and peer not in base and t-last<.18:
                if peer not in current:self.activated+=1
                current[peer]=max(current.get(peer,0),last+.18)
        extras=sorted(current,key=lambda p:(p not in need,node.high[p],p))[:4]
        return [(p,False,False) for p in sorted(base)]+[(p,True,p in need) for p in extras]

def run(mode="adaptive",frames=120,seed=1,loss=.1,burst=False,isolate=False,slow=False,restricted=False,prediction=8,predictor="hold",partial=False,edge_failure=False,upload_kib=0):
    n=10;keys=[Ed25519PrivateKey.generate() for _ in range(n)]
    match=seed.to_bytes(16,"big")
    roster=tuple(pub(k) for k in keys)
    nodes=[SwarmNode(i,match,k,roster,prediction=prediction,predictor=predictor) for i,k in enumerate(keys)]
    available=complete_graph(n)
    if restricted:
        # Only a connected 4-neighbor physical graph exists; unavailable pairs are never sent to.
        available=circulant(n)
    if partial:
        rng=random.Random(seed)
        available=circulant(n)|{e for e in complete_graph(n)-circulant(n) if rng.random()<.4}
    if mode in ("mesh","hybrid"):base=available
    elif partial:base=plan_graph(n,{e:25+(e[0]*13+e[1]*7)%40 for e in available})
    elif restricted:base=available
    else:base=circulant(n)
    policy=Policy(n,base,available,mode)
    repair_graph=circulant(n)&available
    if mode=="hybrid" and not connected(n,repair_graph):repair_graph=plan_graph(n,{e:1 for e in available})
    net=Network(n,available,seed,loss,burst,isolate,edge_failure,upload_kib)
    tick=.05e0;step=.005;packet_period=.05;total=frames*tick
    next_send=0.;now=0.;max_lag=0;stall_ticks=0;samples=0
    next_sample=0.;sample_count=0;confirmed_lags=[]
    complete=False;bound=total+8
    for k in range(math.ceil(bound/step)+1):
        now=round(k*step,6);target=min(frames,int(now/tick+1e-6)+1)
        net.receive(nodes,now)
        for node in nodes:
            node.wall_target=target
            delay=.25 if slow and node.id==9 else 0
            while node.next_frame<=frames and now+1e-8>=(node.next_frame-1)*tick+delay:
                node.submit(command_for(node.id,node.next_frame,seed),now)
            node.advance(target)
        if now+1e-8>=next_sample and sample_count<frames:
            for node in nodes:
                lag=target-node.state.frame
                max_lag=max(max_lag,lag);stall_ticks+=int(lag>0);samples+=1
                confirmed_lags.append(target-node.confirmed)
            next_sample+=tick;sample_count+=1
        if all(node.confirmed==frames and node.state.frame==frames for node in nodes):
            complete=True;break
        if now+1e-8>=next_send:
            for node in nodes:
                routes=policy.routes(node,now)
                limit=MAX_PAYLOAD
                if mode=="budget" and upload_kib:
                    limit=min(MAX_PAYLOAD,max(HDR.size+INV.size*n, int(upload_kib*1024*packet_period/len(routes))-83))
                remaining=int(upload_kib*1024*packet_period) if mode=="budget2" and upload_kib else None
                base_count=sum(not r[1] for r in routes)
                if remaining is not None:
                    # Give the stable group graph first claim on each 50 ms budget;
                    # spend only actual headroom on direct repair shortcuts.
                    base_routes=[r for r in routes if not r[1]]
                    shift=int(now/packet_period)%len(base_routes)
                    routes=base_routes[shift:]+base_routes[:shift]+[r for r in routes if r[1]]
                for dst,shortcut,request in routes:
                    roles=policy.forward.get((node.id,dst),{}) if mode in ("weave","tree","budget2") and not shortcut else None
                    direct_only=mode=="mesh" or shortcut
                    if mode=="hybrid":
                        direct_only=tuple(sorted((node.id,dst))) not in repair_graph
                        if not direct_only:roles={origin:(0 if origin==node.id else 1) for origin in range(n)}
                    if remaining is not None:
                        # Base routes may borrow unused share from previous sends.
                        if shortcut and remaining<83+HDR.size+INV.size+RECORD_SIZE:continue
                        limit=min(MAX_PAYLOAD,remaining-83 if shortcut else remaining//max(1,base_count)-83)
                        if limit<HDR.size+INV.size*(1 if direct_only else n):continue
                        if not shortcut:base_count-=1
                    pkt=node.packet(dst,now,own_only=direct_only,urgent=request,roles=roles,max_payload=limit)
                    net.send(node.id,dst,pkt,now)
                    if remaining is not None:remaining-=len(pkt)+83
            next_send+=packet_period
    delays=[];fanout=[];missing=0
    for origin in range(n):
        for frame in range(1,frames+1):
            vals=[]
            for node in nodes:
                if node.id==origin:continue
                at=node.arrivals.get((origin,frame))
                if at is None:missing+=1;continue
                l=at-(frame-1)*tick;delays.append(l);vals.append(l)
            if len(vals)==n-1:fanout.append(max(vals))
    denominator=n*(n-1)*frames
    hash_set={node.confirmed_hash() for node in nodes}
    result=dict(mode=mode,seed=seed,loss=loss,burst=burst,isolate=isolate,slow=slow,restricted=restricted,partial=partial,edge_failure=edge_failure,upload_kib=upload_kib,budget_drops=net.budget_drops,prediction=prediction,predictor=predictor,frames=frames,
        completed=complete and len(hash_set)==1,confirmed_min=min(node.confirmed for node in nodes),hashes=len(hash_set),
        expected_deliveries=denominator,received=len(delays),missing=missing,deadline_150=round(sum(d<=.1500001 for d in delays)/denominator,5),
        deadline_250=round(sum(d<=.2500001 for d in delays)/denominator,5),
        p95_ms=pct(delays,.95),p99_ms=pct(delays,.99),fanout_p95_ms=pct(fanout,.95),complete_fanout=len(fanout),
        packets=net.sent,wire_bytes_est=net.bytes,max_client_bytes=max(net.per_node.values(),default=0),
        base_links=len(base),used_links=len(net.active_edges),extra_activations=policy.activated,loss_actual=round(net.dropped/max(1,net.sent),4),
        render_stall_ratio=round(stall_ticks/max(1,samples),5),max_render_lag_frames=max_lag,
        max_rollback=max(node.max_rollback for node in nodes),rollback_events=sum(node.stats["rollbacks"] for node in nodes),
        resimulated_frames=sum(node.stats["resimulated_frames"] for node in nodes),elapsed_virtual=round(now,3),external_resources=0)
    return result

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--mode",choices=["mesh","sparse","adaptive","weave","tree","hybrid","budget","budget2"],default="adaptive")
    parser.add_argument("--frames",type=int,default=120);parser.add_argument("--seed",type=int,default=1)
    parser.add_argument("--loss",type=float,default=.1);parser.add_argument("--burst",action="store_true")
    parser.add_argument("--isolate",action="store_true");parser.add_argument("--slow",action="store_true")
    parser.add_argument("--restricted",action="store_true");parser.add_argument("--prediction",type=int,default=8)
    parser.add_argument("--predictor",choices=["neutral","hold"],default="hold");parser.add_argument("--partial",action="store_true")
    parser.add_argument("--edge-failure",action="store_true");parser.add_argument("--upload-kib",type=int,default=0)
    print(json.dumps(run(**vars(parser.parse_args())),sort_keys=True))
