"""Real independent process demonstration, using v0.5 per-match encrypted UDP transport.
Only preconfigured numeric loopback endpoints; the launcher never relays game messages.
"""
import os,json,time,sys,socket,tempfile,subprocess,argparse,random,heapq,struct
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from .constellation_live import Direct,raw_private,raw_public,HDR,MAGIC
from .field_net import FieldPeer,oracle,pub
from .hotspot_sim import plans_for

class FaultDirect(Direct):
    """Optional fault injection before real UDP send; counts attempted wire bytes."""
    def __init__(self,*args,loss=0,jitter=False):
        super().__init__(*args);self.loss=loss;self.jitter=jitter
        self.rng=random.Random(17001+self.i);self.delayed=[];self.dropped=0;self.wire_sent=0;self.seq=0
    def emit(self,src,dst,wire,now):
        if src!=self.i or dst==src or len(wire)>1000:return False
        slot=int(now/.05)
        if self.slot!=slot:self.slot=slot;self.used=0
        sz=len(wire)+HDR.size+16+28
        if self.used+sz>128*1024*.05:self.blocked+=1;return False
        self.counters[dst]+=1;n=self.counters[dst]
        hdr=HDR.pack(MAGIC,src,dst,n)
        encrypted=hdr+self.cipher(dst,True).encrypt(b"\0"*4+struct.pack("!Q",n),wire,hdr)
        self.sent+=1;self.used+=sz;self.bytes+=sz
        if self.rng.random()<self.loss:self.dropped+=1;return True
        self.seq+=1
        heapq.heappush(self.delayed,(now+(self.rng.uniform(.012,.082) if self.jitter else 0),self.seq,dst,encrypted))
        return True
    def receive(self,replica,now):
        while self.delayed and self.delayed[0][0]<=now:
            _,_,dst,wire=heapq.heappop(self.delayed)
            try:self.sock.sendto(wire,self.addresses[dst]);self.wire_sent+=1
            except OSError:self.dropped+=1
        super().receive(replica,now)

def worker(path):
    c=json.loads(Path(path).read_text());i=c["seat"];match=bytes.fromhex(c["match"])
    roster=[bytes.fromhex(x) for x in c["roster"]]
    ed=Ed25519PrivateKey.from_private_bytes(bytes.fromhex(c["private"]))
    x=X25519PrivateKey.from_private_bytes(bytes.fromhex(c["xpriv"]))
    d=FaultDirect(i,match,x,[bytes.fromhex(x) for x in c["xpubs"]],c["ports"],loss=c["loss"],jitter=c["jitter"])
    node=FieldPeer(i,ed,match,roster,c["mode"])
    plans={e:next(p for p in plans_for(len(roster),hot,e) if i in p.members) for e,hot in enumerate(c["trace"],1)}
    start=c["start"];next_send=0.;last_epoch=0;done_at=None;total=len(c["trace"])
    try:
        while time.time()<start+total*c["period"]+30:
            now=time.time()-start
            if now<0:time.sleep(.005);continue
            due=min(total,int(now/c["period"]+1e-7)+1)
            while last_epoch<due:
                last_epoch+=1;node.start(plans[last_epoch],now,c["seed"])
            d.receive(node,now)
            if now>=next_send:
                node.tick(now,d.emit);next_send+=.05
                if next_send<now-.1:next_send=now+.01
            if node.applied==total and not node.conflicts:
                if done_at is None:done_at=time.monotonic()
                if time.monotonic()-done_at>=4:break
            time.sleep(.004)
        print(json.dumps(dict(seat=i,applied=node.applied,hp=node.hp,results={e:list(v) for e,v in node.results.items()},pair_roots=node.pair_roots,hp_trace=node.hp_trace,prediction_changes=sum(x!=0 for x in node.corrections.values()),view_hp=node.view_hp,view_pending=len(node.view_trace),view_replays=node.replays,conflicts=node.conflicts,
            physical_udp_sockets=1,udp_attempts=d.sent,udp_packets=d.wire_sent,injected_or_socket_drops=d.dropped,wire_attempt_bytes=d.bytes,external_resources=0,commit_ms={e:round((t-(e-1)*c["period"])*1000,1) for e,t in node.applied_at.items()}),sort_keys=True),flush=True)
        return 0 if node.applied==total and not node.conflicts and node.view_hp==node.hp and not node.view_trace else 1
    finally:d.sock.close()

def launch(n=64,trace=(8,16,32,64,32,16,8),mode="stripe",period=.25,loss=0,jitter=False):
    match=os.urandom(16);keys=[Ed25519PrivateKey.generate() for _ in range(n)];xkeys=[X25519PrivateKey.generate() for _ in range(n)]
    roster=[pub(k).hex() for k in keys];xpubs=[raw_public(k).hex() for k in xkeys]
    sockets=[];ports=[];procs=[];results=[]
    try:
        for i in range(n):
            sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);sock.bind(("127.0.0.1",0));ports.append(sock.getsockname()[1]);sockets.append(sock)
        with tempfile.TemporaryDirectory(prefix="zd7-live-") as temp:
            start=time.time()+max(5,n/12)
            for i in range(n):
                cfg=dict(seat=i,match=match.hex(),private=raw_private(keys[i]),xpriv=raw_private(xkeys[i]),roster=roster,xpubs=xpubs,ports=ports,trace=list(trace),mode=mode,period=period,start=start,seed=11,loss=loss,jitter=jitter)
                p=Path(temp)/f"peer-{i}.json";p.write_text(json.dumps(cfg));p.chmod(0o600)
            for sock in sockets:sock.close()
            for i in range(n):
                procs.append(subprocess.Popen([sys.executable,"-m","zeroduel.field_live","--worker",str(Path(temp)/f"peer-{i}.json")],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
            for p in procs:
                out,err=p.communicate(timeout=max(60,n/12+45))
                if p.returncode:raise RuntimeError(out[-1000:]+err[-1000:])
                results.append(json.loads(out.strip().splitlines()[-1]))
            expected=oracle(n,trace,11)
            for (e,i),(pair,rr,hp) in expected.items():
                assert results[i]["results"][str(e)]==list(pair)
                assert results[i]["pair_roots"][str(e)]==rr
                assert results[i]["hp_trace"][str(e)]==hp
            for r in results:print(json.dumps(r,sort_keys=True))
            print(json.dumps(dict(players=n,trace=trace,mode=mode,all_effects_match_reference=True,all_intermediate_hp_match_reference=True,all_full_vector_roots_match_reference=True,all_final_views_reconciled=True,
                external_resources=0,physical_udp_sockets=n,total_packets=sum(r["udp_packets"] for r in results),attempts=sum(r["udp_attempts"] for r in results),injected_or_socket_drops=sum(r["injected_or_socket_drops"] for r in results),loss=loss,jitter=jitter),sort_keys=True))
            return 0
    finally:
        for sock in sockets:sock.close()
        for p in procs:
            if p.poll() is None:p.kill();p.wait()
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--worker");p.add_argument("--n",type=int,default=64);p.add_argument("--trace",default="8,16,32,64,32,16,8")
    p.add_argument("--mode",choices=["raw","stripe","adaptive"],default="adaptive")
    p.add_argument("--loss",type=float,default=0);p.add_argument("--jitter",action="store_true")
    a=p.parse_args();sys.exit(worker(a.worker) if a.worker else launch(a.n,tuple(map(int,a.trace.split(","))),a.mode,loss=a.loss,jitter=a.jitter))
