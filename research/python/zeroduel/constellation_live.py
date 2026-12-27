"""32+ real independent encrypted UDP processes, loopback research harness.
Launcher provides offline roster and reads results, no gameplay state or relay.
"""
import argparse,os,sys,socket,subprocess,tempfile,time,json,hmac,struct,collections
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey,X25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat,PrivateFormat,NoEncryption
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag
from .constellation import Replica,reference,world_root
from .swarm import pub
from .swarm_sim import command_for
from .peer import ReplayWindow

HDR=struct.Struct("!4sIIQ")
MAGIC=b"Z5UE"

class Direct:
    """Per-match ephemeral X25519, direction-separated AEAD, replay counters.
    Lab roster pins public keys and numeric addresses. No NAT discovery in this transport.
    """
    def __init__(self,i,match,xpriv,xpubs,ports,addresses=None,sock=None):
        self.i=i;self.match=match;self.key=xpriv;self.xpubs=xpubs;self.ports=ports
        self.addresses=addresses if addresses is not None else [("127.0.0.1",p) for p in ports]
        self.sock=sock or socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        if sock is None:self.sock.bind(("127.0.0.1",ports[i]))
        self.sock.setblocking(False)
        self.tx={};self.rx={};self.counters=collections.Counter();self.replay={}
        self.bytes=0;self.sent=0;self.invalid=0;self.slot=-1;self.used=0;self.blocked=0
    def cipher(self,peer,outgoing):
        cache=self.tx if outgoing else self.rx
        if peer not in cache:
            shared=self.key.exchange(X25519PublicKey.from_public_bytes(self.xpubs[peer]))
            a,b=(self.i,peer) if outgoing else (peer,self.i)
            cache[peer]=AESGCM(hmac.digest(shared,b"ZD5/live/aead/"+self.match+struct.pack("!II",a,b),"sha256"))
        return cache[peer]
    def emit(self,src,dst,wire,now):
        if src!=self.i or dst==src or len(wire)>1000:return False
        slot=int(now/.05)
        if self.slot!=slot:self.slot=slot;self.used=0
        sz=len(wire)+HDR.size+16+28
        if self.used+sz>128*1024*.05:self.blocked+=1;return False
        self.counters[dst]+=1;n=self.counters[dst]
        hdr=HDR.pack(MAGIC,src,dst,n)
        encrypted=hdr+self.cipher(dst,True).encrypt(b"\x00"*4+struct.pack("!Q",n),wire,hdr)
        try:self.sock.sendto(encrypted,self.addresses[dst])
        except OSError:return False
        self.used+=sz;self.sent+=1;self.bytes+=sz;return True
    def receive(self,replica,now):
        for _ in range(1024):
            try:wire,addr=self.sock.recvfrom(1201)
            except (BlockingIOError,InterruptedError):return
            if len(wire)<HDR.size+16:continue
            magic,source,dest,counter=HDR.unpack_from(wire)
            if magic!=MAGIC or dest!=self.i or source==self.i or not 0<=source<len(self.ports) or addr!=self.addresses[source]:
                self.invalid+=1;continue
            try:data=self.cipher(source,False).decrypt(b"\x00"*4+struct.pack("!Q",counter),wire[HDR.size:],wire[:HDR.size])
            except (InvalidTag,ValueError):self.invalid+=1;continue
            rw=self.replay.setdefault(source,ReplayWindow())
            if rw.accept(counter):replica.receive(source,data,now)

def raw_private(k):return k.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()).hex()
def raw_public(k):return k.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
def worker(path):
    c=json.loads(Path(path).read_text());i=c["seat"];match=bytes.fromhex(c["match"])
    rosters=[tuple(bytes.fromhex(k) for k in g) for g in c["rosters"]]
    frames=c["frames"];period=c["period"];cross_delay=c["cross_delay"]
    private=Ed25519PrivateKey.from_private_bytes(bytes.fromhex(c["private"]))
    xpriv=X25519PrivateKey.from_private_bytes(bytes.fromhex(c["xpriv"]))
    d=Direct(i,match,xpriv,[bytes.fromhex(x) for x in c["xpubs"]],c["ports"])
    r=Replica(i,match,private,rosters,period,cross_delay)
    start=c["start"];next_send=0.;done_at=None
    try:
        while time.time()<start+frames*.05+20:
            now=time.time()-start
            if now<0:time.sleep(.005);continue
            target=min(frames,int(now/.05+1e-6)+1)
            d.receive(r,now)
            r.node.wall_target=target
            while r.node.next_frame<=target:r.node.submit(command_for(i,r.node.next_frame,c["seed"]),now)
            r.advance(target,now)
            if now>=next_send:
                r.send(now,d.emit);next_send+=.05
                if next_send<now-.1:next_send=now+.01
            if r.state.frame==frames and (r.zone,frames//period) in r.certs and not r.conflicts:
                if done_at is None:done_at=time.monotonic()
                if time.monotonic()-done_at>=2:break
            time.sleep(.003)
        roots=[x.claim.hash().hex() for (z,e),x in sorted(r.certs.items()) if z==r.zone]
        result=dict(seat=i,zone=r.zone,frame=r.state.frame,root=r.state.root().hex(),certificate_hashes=roots,cert_count=len(roots),
                    conflicts=r.conflicts,udp_packets=d.sent,wire_bytes=d.bytes,budget_blocked=d.blocked,physical_udp_sockets=1,external_resources=0)
        print(json.dumps(result,sort_keys=True),flush=True)
        return 0 if r.state.frame==frames and len(roots)==frames//period and not r.conflicts else 1
    finally:d.sock.close()

def launch(n=32,frames=24,size=8,period=8):
    assert n%size==0 and n//size>=3 and frames%period==0
    match=os.urandom(16);keys=[Ed25519PrivateKey.generate() for _ in range(n)]
    xkeys=[X25519PrivateKey.generate() for _ in range(n)]
    rosters=[[pub(k).hex() for k in keys[i:i+size]] for i in range(0,n,size)]
    xpubs=[raw_public(k).hex() for k in xkeys]
    sockets=[];ports=[];procs=[];results=[]
    try:
        for _ in range(n):
            s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.bind(("127.0.0.1",0));sockets.append(s);ports.append(s.getsockname()[1])
        with tempfile.TemporaryDirectory(prefix="zd5-live-") as temp:
            start=time.time()+5
            for i in range(n):
                cfg=dict(seat=i,match=match.hex(),private=raw_private(keys[i]),xpriv=raw_private(xkeys[i]),xpubs=xpubs,
                    rosters=rosters,ports=ports,frames=frames,period=period,cross_delay=2,start=start,seed=11)
                p=Path(temp)/f"peer-{i}.json";p.write_text(json.dumps(cfg));p.chmod(0o600)
            for s in sockets:s.close()
            for i in range(n):
                procs.append(subprocess.Popen([sys.executable,"-m","zeroduel.constellation_live","--worker",str(Path(temp)/f"peer-{i}.json")],
                    stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
            for p in procs:
                out,err=p.communicate(timeout=frames*.05+30)
                if p.returncode:raise RuntimeError(f"worker failed {p.returncode} "+out[-1000:]+err[-1000:])
                results.append(json.loads(out.strip().splitlines()[-1]))
            states,_=reference(n,size,frames,period,2,11)
            assert all(r["root"]==states[r["zone"]].root().hex() for r in results)
            for z in range(n//size):
                assert len({tuple(r["certificate_hashes"]) for r in results if r["zone"]==z})==1
            for r in results:print(json.dumps(r,sort_keys=True))
            print(json.dumps(dict(players=n,regions=n//size,frames=frames,all_local_states_match_reference=True,all_local_certificates_agree=True,
                hash=world_root([s.root() for s in states]),physical_udp_sockets=n,external_resources=0,packets=sum(r["udp_packets"] for r in results),
                max_peer_wire_bytes=max(r["wire_bytes"] for r in results)),sort_keys=True))
            return 0
    finally:
        for s in sockets:s.close()
        for p in procs:
            if p.poll() is None:p.kill();p.wait()
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--worker");a.add_argument("--n",type=int,default=32);a.add_argument("--frames",type=int,default=24)
    args=a.parse_args();sys.exit(worker(args.worker) if args.worker else launch(args.n,args.frames))
