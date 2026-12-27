"""Direct full replication comparison for exactly the same input trace.
All players need all signed input records; no participant forwarding or region partition.
Generic all-to-all baseline, not a benchmark of a named game/library.
"""
import argparse,collections,json,struct,math,time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from cryptography.exceptions import InvalidSignature
from .swarm import SignedInput,RECORD_SIZE,pub
from .swarm_sim import command_for,pct
from .constellation_sim import Network
from .constellation import reference,world_root
H=struct.Struct("!4sBIIB")

class FullNode:
    def __init__(self,i,match,k,roster):
        self.id=i;self.match=match;self.key=k;self.n=len(roster)
        self.keys=[Ed25519PublicKey.from_public_bytes(p) for p in roster]
        self.records=[{} for _ in roster];self.high=[0]*self.n
        self.arrivals={};self.acks={};self.sent={};self.frame=0;self.invalid=0
    def submit(self,cmd,now):
        self.frame+=1;f=self.frame
        self.records[self.id][f]=SignedInput.sign(self.key,self.match,self.id,f,cmd)
        self.high[self.id]=f;self.arrivals[self.id,f]=now
    def packet(self,dst,now):
        h=self.high[dst];bits=0
        for f in range(h+1,h+33):
            if f in self.records[dst]:bits|=1<<(f-h-1)
        ack,bitmap=self.acks.get(dst,(0,0))
        missing=[f for f in range(ack+1,self.frame+1) if not (f-ack<=32 and bitmap>>(f-ack-1)&1)]
        recent=missing[-1:] if missing else []
        rows=[]
        for f in recent+missing:
            if f not in rows and (f in recent and now-self.sent.get((dst,f),-10)>=.04 or now-self.sent.get((dst,f),-10)>=.06):
                rows.append(f)
            if len(rows)>=13:break
        for f in rows:self.sent[dst,f]=now
        return H.pack(b"Z5FI",self.id,h,bits,len(rows))+b"".join(self.records[self.id][f].wire() for f in rows)
    def receive(self,src,wire,now):
        if len(wire)<H.size:return
        magic,i,h,bits,count=H.unpack_from(wire)
        if magic!=b"Z5FI" or i!=src or len(wire)!=H.size+count*RECORD_SIZE:return
        old_h,old_bits=self.acks.get(src,(0,0))
        if h>=old_h:self.acks[src]=(h,bits|old_bits if h==old_h else bits)
        for j in range(count):
            row=SignedInput.read(wire,H.size+j*RECORD_SIZE)
            if row.origin!=src or row.frame in self.records[src]:continue
            try:self.keys[src].verify(row.signature,row.message(self.match))
            except (ValueError,InvalidSignature):self.invalid+=1;continue
            self.records[src][row.frame]=row;self.arrivals[src,row.frame]=now
            while self.high[src]+1 in self.records[src]:self.high[src]+=1

def full_run(n=32,frames=32,seed=4,loss=.1,cap=128,correlated=True):
    assert n<=128
    start=time.perf_counter();match=seed.to_bytes(16,"big")
    keys=[Ed25519PrivateKey.generate() for _ in range(n)]
    roster=[pub(k) for k in keys];nodes=[FullNode(i,match,k,roster) for i,k in enumerate(keys)]
    net=Network(n,8,seed,loss,cap,correlated,False)
    tick=.05;step=.01;next_send=0;now=0
    for k in range(int((frames*tick+8)/step)):
        now=round(k*step,6);target=min(frames,int(now/tick+1e-7)+1)
        net.deliver(nodes,now)
        for node in nodes:
            while node.frame<target:node.submit(command_for(node.id,node.frame+1,seed),now)
        if all(min(node.high)==frames for node in nodes):break
        if now+1e-8>=next_send:
            round_id=int(now/tick+1e-7)
            for node in nodes:
                # Rotate fanout priority every tick; offer up to the same aggregate upload cap.
                order=[(node.id+1+round_id+j)%n for j in range(n)]
                for dst in order:
                    if dst!=node.id:net.emit(node.id,dst,node.packet(dst,now),now)
            next_send+=tick
    lat=[];den=n*(n-1)*frames
    for node in nodes:
        lat.extend(at-(f-1)*tick for (i,f),at in node.arrivals.items() if i!=node.id)
    complete=all(min(node.high)==frames for node in nodes)
    valid=all(row.command==command_for(i,f,seed) for node in nodes for i,records in enumerate(node.records) for f,row in records.items())
    roots=world_root([s.root() for s in reference(n,8,frames,8,2,seed)[0]]) if complete and valid else None
    return dict(players=n,frames=frames,mode="full_direct",completed=complete,accepted_commands_match_trace=valid,expected=den,received=len(lat),
       deadline250=round(sum(v<=.2500001 for v in lat)/den,5),p95_ms=pct(lat,.95),wire_bytes=sum(net.per_node.values()),
       max_peer_upload_kib_s=round(max(net.per_node.values())/now/1024,2),cap_kib_s=cap,blocked_attempts=net.blocked,elapsed_virtual=round(now,3),
       committed_min=min(min(x.high) for x in nodes),world_root_if_complete=roots,external_resources=0,wall_runtime_s=round(time.perf_counter()-start,2))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--n",type=int,default=32);p.add_argument("--frames",type=int,default=32)
    args=p.parse_args();print(json.dumps(full_run(args.n,args.frames),sort_keys=True))
