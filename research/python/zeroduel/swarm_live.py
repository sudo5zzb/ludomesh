"""Real UDP ten-process demonstration; launch creates private loopback test roster.
Launch process allocates configs and reads summaries only, never relays game packets.
"""
import argparse,json,hmac,os,socket,subprocess,sys,tempfile,time
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,NoEncryption
from .swarm import SwarmNode,complete_graph,circulant,pub
from .swarm_sim import command_for,neighbors,Policy
from .peer import Peer
from .invite import Room,Endpoint
from .quorum import Vote,Checkpoints,MAGIC
from .mux import SharedSocket
from .roster import Card,roster_digest,pair_room,crypto_pub

def worker(config,preopened=None):
    c=json.loads(Path(config).read_text()) if not isinstance(config,dict) else config
    i=c["player"];n=len(c["cards"]);frames=c["frames"]
    match=bytes.fromhex(c["match"]);secret=bytes.fromhex(c["secret"])
    key=Ed25519PrivateKey.from_private_bytes(bytes.fromhex(c["private"]))
    cards=[Card.decode(match,x) for x in c["cards"]]
    roster=tuple(card.signing_key for card in cards)
    rd=roster_digest(match,cards)
    x_private=X25519PrivateKey.from_private_bytes(bytes.fromhex(c["x_private"]))
    if rd.hex()!=c["roster_digest"] or pub(key)!=cards[i].signing_key or crypto_pub(x_private)!=cards[i].exchange_key:raise ValueError("roster confirmation")
    node=SwarmNode(i,match,key,roster,prediction=8)
    checks=Checkpoints(match,roster);votes=[]
    edges={tuple(e) for e in c["edges"]}
    policy=Policy(n,edges,edges,c.get("mode","sparse"))
    peers={}
    mux=preopened or SharedSocket("127.0.0.1",cards[i].endpoints[0].port)
    for j in neighbors(edges,i):
        room=pair_room(secret,match,rd,i,j,x_private,cards[j].exchange_key)
        p=Peer(room,int(i>j),sockets={4:mux.create_channel(room.room_id)},experimental_lanes=c.get("experimental_lanes",False))
        p.add_candidates(cards[j].endpoints)
        peers[j]=p
    period=.05;start_at=c["start_at"];next_send=0.;finished_at=None;signed=False
    forwarded=set()
    try:
        until=start_at+frames*period+20
        while time.time()<until:
            now=time.time()-start_at
            target=min(frames,max(0,int(now/period+1e-6)+1)) if now>=0 else 0
            mux.pump()
            for j,p in peers.items():
                for e in p.tick():
                    if e.kind=="snapshot":node.receive(j,e.data,now)
                    elif e.kind=="reliable" and e.data.startswith(MAGIC):
                        try:v=Vote.parse(e.data)
                        except ValueError:continue
                        if checks.accept(v):votes.append(v)
            if now>=0:
                node.wall_target=target
                while node.next_frame<=target:node.submit(command_for(i,node.next_frame,123),now)
                node.advance(target)
                if now>=next_send:
                    for j,p in peers.items():
                        if p.state=="connected":
                            roles=policy.forward.get((i,j),{}) if c.get("mode")=="weave" else None
                            p.send_snapshot(node.packet(j,now,own_only=c.get("mode")=="mesh",roles=roles))
                    next_send+=period
                    if next_send<now-.1:next_send=now+.01
                if node.confirmed==frames and node.state.frame==frames and not signed:
                    v=Vote.create(key,match,i,0,frames,bytes.fromhex(node.confirmed_hash()))
                    assert checks.accept(v);votes.append(v);signed=True
                for v in votes:
                    for j,p in peers.items():
                        marker=(v.player,j)
                        if marker not in forwarded and p.state=="connected":
                            try:p.send_reliable(v.wire());forwarded.add(marker)
                            except BufferError:pass
                if signed and checks.certified(0,frames,bytes.fromhex(node.confirmed_hash())):
                    if finished_at is None:finished_at=time.monotonic()
                    if time.monotonic()-finished_at>=1.5:break
            time.sleep(.003)
        digest=node.confirmed_hash()
        cert=checks.count(0,frames,bytes.fromhex(digest)) if digest else 0
        print(json.dumps(dict(player=i,confirmed=node.confirmed,rendered=node.state.frame,hash=digest,checkpoint_signatures=cert,
            required=checks.threshold,link_count=len(peers),udp_packets=sum(p.stats["sent"] for p in peers.values()),
            application_bytes=node.wire_bytes,rollbacks=node.stats["rollbacks"],conflicts=len(checks.conflicts)+int(node.conflict),
            third_party_requests=0,physical_udp_sockets=1,connected_links=sum(p.state=="connected" for p in peers.values())),sort_keys=True),flush=True)
        return 0 if node.confirmed==frames and cert>=checks.threshold and not node.conflict else 1
    finally:
        for p in peers.values():p.close()
        mux.close()

def launch(frames=80,mode="weave"):
    n=10;edges=complete_graph(n) if mode=="mesh" else circulant(n)
    keys=[Ed25519PrivateKey.generate() for _ in range(n)];xkeys=[X25519PrivateKey.generate() for _ in range(n)]
    secret=os.urandom(32);match=os.urandom(16);reserved=[];ports={}
    for i in range(n):
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.bind(("127.0.0.1",0));reserved.append(s)
        ports[i]=s.getsockname()[1]
    cards=[Card.create(match,keys[i],xkeys[i],[Endpoint("127.0.0.1",ports[i])]) for i in range(n)]
    digest=roster_digest(match,cards).hex()
    procs=[];results=[]
    try:
        with tempfile.TemporaryDirectory(prefix="zd4-loopback-") as temp:
            start_at=time.time()+2.5
            for i,key in enumerate(keys):
                private=key.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()).hex()
                c=dict(player=i,frames=frames,mode=mode,match=match.hex(),secret=secret.hex(),private=private,
                       x_private=xkeys[i].private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()).hex(),cards=[x.encode() for x in cards],roster_digest=digest,edges=[list(e) for e in sorted(edges)],start_at=start_at)
                path=Path(temp)/f"client-{i}.json";path.write_text(json.dumps(c));path.chmod(0o600)
            for s in reserved:s.close()
            for i in range(n):
                proc=subprocess.Popen([sys.executable,"-m","zeroduel.swarm_live","--worker",str(Path(temp)/f"client-{i}.json")],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                procs.append(proc)
            for p in procs:
                out,err=p.communicate(timeout=frames*.05+30)
                if p.returncode!=0:raise RuntimeError(f"worker failed rc={p.returncode}: {out[-1000:]} {err[-1000:]}")
                results.append(json.loads(out.strip().splitlines()[-1]))
            if len({r["hash"] for r in results})!=1:raise RuntimeError("state mismatch")
            for r in results:print(json.dumps(r,sort_keys=True),flush=True)
            print(json.dumps(dict(players=n,frames=frames,edges=len(edges),mode=mode,all_confirmed=True,hash=results[0]["hash"],
                min_certificate=min(r["checkpoint_signatures"] for r in results),total_udp_packets=sum(r["udp_packets"] for r in results),
                total_app_bytes=sum(r["application_bytes"] for r in results),physical_udp_sockets=sum(r["physical_udp_sockets"] for r in results),third_party_requests=0),sort_keys=True),flush=True)
            return 0
    finally:
        for s in reserved:
            try:s.close()
            except OSError:pass
        for p in procs:
            if p.poll() is None:p.kill();p.wait()

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--worker");ap.add_argument("--frames",type=int,default=80)
    ap.add_argument("--mode",choices=["mesh","sparse","weave"],default="weave")
    a=ap.parse_args();sys.exit(worker(a.worker) if a.worker else launch(a.frames,a.mode))
