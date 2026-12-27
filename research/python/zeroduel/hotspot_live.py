"""Real independent process demonstration, using v0.5 per-match encrypted UDP transport.
Only preconfigured numeric loopback endpoints; the launcher never relays game messages.
"""
import os,json,time,sys,socket,tempfile,subprocess,argparse
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from .constellation_live import Direct,raw_private,raw_public
from .hotspot import *
from .hotspot_sim import plans_for

def worker(path):
    c=json.loads(Path(path).read_text());i=c["seat"];match=bytes.fromhex(c["match"])
    roster=[bytes.fromhex(x) for x in c["roster"]]
    ed=Ed25519PrivateKey.from_private_bytes(bytes.fromhex(c["private"]))
    x=X25519PrivateKey.from_private_bytes(bytes.fromhex(c["xpriv"]))
    d=Direct(i,match,x,[bytes.fromhex(x) for x in c["xpubs"]],c["ports"])
    node=Member(i,ed,match,roster,c["mode"])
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
                if time.monotonic()-done_at>=2:break
            time.sleep(.004)
        print(json.dumps(dict(seat=i,applied=node.applied,hp=node.hp,results={e:list(v) for e,v in node.results.items()},awards=node.awards,conflicts=node.conflicts,
            physical_udp_sockets=1,udp_packets=d.sent,wire_bytes=d.bytes,external_resources=0),sort_keys=True),flush=True)
        return 0 if node.applied==total and not node.conflicts else 1
    finally:d.sock.close()

def launch(n=64,trace=(8,16,32,64,32,16,8),mode="adaptive",period=.25):
    match=os.urandom(16);keys=[Ed25519PrivateKey.generate() for _ in range(n)];xkeys=[X25519PrivateKey.generate() for _ in range(n)]
    roster=[pub(k).hex() for k in keys];xpubs=[raw_public(k).hex() for k in xkeys]
    sockets=[];ports=[];procs=[];results=[]
    try:
        for i in range(n):
            sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);sock.bind(("127.0.0.1",0));ports.append(sock.getsockname()[1]);sockets.append(sock)
        with tempfile.TemporaryDirectory(prefix="zd6-live-") as temp:
            start=time.time()+5
            for i in range(n):
                cfg=dict(seat=i,match=match.hex(),private=raw_private(keys[i]),xpriv=raw_private(xkeys[i]),roster=roster,xpubs=xpubs,ports=ports,trace=list(trace),mode=mode,period=period,start=start,seed=11)
                p=Path(temp)/f"peer-{i}.json";p.write_text(json.dumps(cfg));p.chmod(0o600)
            for sock in sockets:sock.close()
            for i in range(n):
                procs.append(subprocess.Popen([sys.executable,"-m","zeroduel.hotspot_live","--worker",str(Path(temp)/f"peer-{i}.json")],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
            for p in procs:
                out,err=p.communicate(timeout=40)
                if p.returncode:raise RuntimeError(out[-1000:]+err[-1000:])
                results.append(json.loads(out.strip().splitlines()[-1]))
            hp=[10000]*n
            for e,hot in enumerate(trace,1):
                for group in plans_for(n,hot,e):
                    cmds={i:Action.create(keys[i],match+group.scope,e,i,11).commands for i in group.members}
                    vector=add_all(Action(e,i,cmds[i],b"").contribution() for i in group.members)
                    for i in group.members:
                        assert results[i]["results"][str(e)]==list(vector)
                        assert results[i]["awards"][str(e)]==reward(vector)
                        hp[i]=apply_effect(hp[i],i,vector,cmds[i])
            assert all(r["hp"]==hp[i] for i,r in enumerate(results))
            for r in results:print(json.dumps(r,sort_keys=True))
            print(json.dumps(dict(players=n,trace=trace,mode=mode,all_effects_match_reference=True,all_hp_match_reference=True,all_objective_awards_match_reference=True,
                external_resources=0,physical_udp_sockets=n,total_packets=sum(r["udp_packets"] for r in results)),sort_keys=True))
            return 0
    finally:
        for sock in sockets:sock.close()
        for p in procs:
            if p.poll() is None:p.kill();p.wait()
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--worker");p.add_argument("--n",type=int,default=64);p.add_argument("--trace",default="8,16,32,64,32,16,8")
    p.add_argument("--mode",choices=["raw","stripe","stripe_cert","tree_fast","adaptive"],default="adaptive")
    a=p.parse_args();sys.exit(worker(a.worker) if a.worker else launch(a.n,tuple(map(int,a.trace.split(","))),a.mode))
