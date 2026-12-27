"""Manual signed roster for the spatial field protocol, no central game service.
Requires a single known numeric IPv4 endpoint for each player. LAN or genuinely
reachable direct UDP paths; no automatic NAT candidate racing in this mode.
"""
import argparse,hashlib,hmac,json,os,socket,time,sys
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from .invite import Endpoint,b64,unb64
from .roster import Card,group_invite,parse_group_invite
from .field_net import FieldPeer,MAX_EPOCHS
from .hotspot_sim import plans_for
from .constellation_live import Direct
from .stun import gather

MAX_ROOM=256
def manifest(match,secret,encoded_cards,trace,start,mode,period=.25,seed=11):
    cards=[Card.decode(match,c) for c in encoded_cards];n=len(cards)
    if n<8 or n>MAX_ROOM or n%8 or not trace or len(trace)>MAX_EPOCHS:raise ValueError("room size")
    if any(len(c.endpoints)!=1 or c.endpoints[0].version!=4 for c in cards):raise ValueError("one direct IPv4 candidate per player")
    for key in (lambda c:c.signing_key,lambda c:c.exchange_key,lambda c:str(c.endpoints[0])):
        if len({key(c) for c in cards})!=n:raise ValueError("duplicate key or endpoint")
    if type(start) is not int or mode not in ("raw","stripe","adaptive") or period not in (.2,.25,.5,1.) or not isinstance(seed,int) or not 0<=seed<2**31:raise ValueError("room config")
    for e,hot in enumerate(trace,1):plans_for(n,hot,e)
    payload=json.dumps(dict(cards=[c.encode() for c in cards],trace=list(trace),start_at=start,mode=mode,period=period,seed=seed),sort_keys=True,separators=(",",":")).encode()
    if len(payload)>1024*1024:raise ValueError("manifest too large")
    tag=hmac.digest(secret,b"ZD7/room/"+match+payload,"sha256")
    return "ZDF7."+b64(payload+tag)
def decode(match,secret,code):
    if not code.startswith("ZDF7.") or len(code)>1400000:raise ValueError("manifest")
    wire=unb64(code[5:]);raw,tag=wire[:-32],wire[-32:]
    if not hmac.compare_digest(tag,hmac.digest(secret,b"ZD7/room/"+match+raw,"sha256")):raise ValueError("manifest MAC")
    data=json.loads(raw)
    if manifest(match,secret,data["cards"],data["trace"],data["start_at"],data["mode"],data["period"],data["seed"])!=code:raise ValueError("manifest content")
    context=hashlib.sha256(b"ZD7/roster/context/"+match+raw).digest()[:16]
    return data,context

def play(sock,ed,x,card,match,secret,code):
    data,context=decode(match,secret,code)
    cards=[Card.decode(match,c) for c in data["cards"]]
    seats=[i for i,c in enumerate(cards) if c==card]
    if len(seats)!=1:raise ValueError("own card missing")
    i=seats[0];print("ROOM_DIGEST",context.hex(),"SEAT",i,flush=True)
    if data["start_at"]<time.time()-1:raise ValueError("start time passed")
    roster=[c.signing_key for c in cards];addresses=[c.endpoints[0].socket_addr for c in cards]
    d=Direct(i,context,x,[c.exchange_key for c in cards],[e[1] for e in addresses],addresses=addresses,sock=sock)
    node=FieldPeer(i,ed,context,roster,data["mode"])
    trace=data["trace"];period=data["period"];start=data["start_at"]
    plans={e:next(p for p in plans_for(len(cards),hot,e) if i in p.members) for e,hot in enumerate(trace,1)}
    next_send=0.;last=0;done=None
    while time.time()<start+len(trace)*period+30:
        now=time.time()-start
        if now<0:time.sleep(.005);continue
        due=min(len(trace),int(now/period+1e-7)+1)
        while last<due:
            last+=1;node.start(plans[last],now,data["seed"])
        d.receive(node,now)
        if now>=next_send:
            node.tick(now,d.emit);next_send=now+.05
        if node.applied==len(trace) and node.conflicts==0:
            if done is None:done=time.monotonic()
            if time.monotonic()-done>=4:break
        if node.conflicts:break
        time.sleep(.004)
    print(json.dumps(dict(seat=i,applied=node.applied,hp_trace=node.hp_trace,pair_roots=node.pair_roots,
                         conflicts=node.conflicts,view_hp=node.view_hp,external_game_resources=0,
                         udp_packets=d.sent),sort_keys=True),flush=True)
    return 0 if node.applied==len(trace) and not node.conflicts and node.view_hp==node.hp else 1

def main():
    p=argparse.ArgumentParser(description="Manual star-group field room; no game server")
    subs=p.add_subparsers(dest="action",required=True);subs.add_parser("new")
    j=subs.add_parser("join");j.add_argument("--invite",required=True);j.add_argument("--advertise");j.add_argument("--endpoint",help="explicit reachable numeric IPv4:port");j.add_argument("--stun",help="optional STUN host:port, no relay")
    j.add_argument("--bind",default="0.0.0.0");j.add_argument("--port",type=int,default=0)
    m=subs.add_parser("manifest");m.add_argument("--invite",required=True);m.add_argument("--cards",required=True)
    m.add_argument("--trace",required=True);m.add_argument("--start-in",type=int,default=60)
    m.add_argument("--mode",choices=("raw","stripe","adaptive"),default="adaptive")
    a=p.parse_args()
    if a.action=="new":print(group_invite(os.urandom(16),os.urandom(32)),flush=True);return 0
    match,secret=parse_group_invite(a.invite)
    if a.action=="manifest":
        cards=[x.strip() for x in Path(a.cards).read_text().splitlines() if x.strip()]
        print(manifest(match,secret,cards,tuple(map(int,a.trace.split(","))),int(time.time())+max(5,a.start_in),a.mode),flush=True);return 0
    ed=Ed25519PrivateKey.generate();x=X25519PrivateKey.generate()
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.bind((a.bind,a.port));sock.setblocking(False)
        if sum(v is not None for v in (a.advertise,a.endpoint,a.stun))!=1:
            raise ValueError("choose exactly one of --advertise, --endpoint or --stun")
        if a.stun:
            class Discovery:
                sockets={4:sock}
                clock=staticmethod(time.monotonic)
            probe=gather(Discovery(),[a.stun])
            print("STUN_REQUESTS",probe.sent,flush=True)
            ep=next((x for x in probe.candidates if x.version==4),None)
            if ep is None:raise ValueError("no IPv4 mapped endpoint; use direct reachable address")
        elif a.endpoint:ep=Endpoint.parse(a.endpoint)
        else:ep=Endpoint(a.advertise,sock.getsockname()[1])
        if ep.version!=4:raise ValueError("IPv4 only")
        card=Card.create(match,ed,x,[ep])
        print("JOIN_CARD",card.encode(),flush=True)
        return play(sock,ed,x,card,match,secret,input().strip())
if __name__=="__main__":sys.exit(main())
