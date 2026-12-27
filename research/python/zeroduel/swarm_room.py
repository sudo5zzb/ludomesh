"""Manual, private 5v5 room workflow; the interactive process retains its UDP socket.
No provider is contacted unless the player explicitly supplies a STUN service.
Network game logic is the deterministic test arena, not a polished MOBA product.
"""
import argparse,os,time,sys,json
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,NoEncryption
from .invite import Endpoint
from .roster import Card,group_invite,parse_group_invite,encode_manifest,decode_manifest,pub,crypto_pub
from .mux import SharedSocket
from .swarm import circulant,complete_graph
from .stun import gather
from .swarm_live import worker
def raw_private(key):return key.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()).hex()
def main():
    p=argparse.ArgumentParser(description="Manual no-matchmaking-server 5v5 research room")
    sub=p.add_subparsers(dest="action",required=True)
    sub.add_parser("new")
    j=sub.add_parser("join")
    j.add_argument("--invite",required=True);j.add_argument("--bind",default="0.0.0.0");j.add_argument("--port",type=int,default=0)
    j.add_argument("--advertise",action="append",default=[],help="numeric reachable IP (automatic own UDP port)")
    j.add_argument("--stun",action="append",default=[],help="explicit opt-in STUN host:port")
    j.add_argument("--experimental-lanes",action="store_true")
    m=sub.add_parser("manifest")
    m.add_argument("--invite",required=True);m.add_argument("--cards",required=True,help="local text file, ten join cards in team-seat order")
    m.add_argument("--mode",choices=["mesh","weave","sparse"],default="mesh")
    m.add_argument("--edges",help="optional JSON list of previously validated direct edges, e.g. [[0,1],...]")
    m.add_argument("--start-in",type=int,default=60);m.add_argument("--frames",type=int,default=300)
    a=p.parse_args()
    if a.action=="new":
        print(group_invite(os.urandom(16),os.urandom(32)));return 0
    match,secret=parse_group_invite(a.invite)
    if a.action=="manifest":
        cards=[line.strip() for line in Path(a.cards).read_text().splitlines() if line.strip()]
        edges=json.loads(Path(a.edges).read_text()) if a.edges else complete_graph(10) if a.mode=="mesh" else circulant(10)
        print(encode_manifest(match,secret,cards,edges,int(time.time())+max(5,a.start_in),a.frames,a.mode));return 0
    ed=Ed25519PrivateKey.generate();x=X25519PrivateKey.generate();mux=SharedSocket(a.bind,a.port)
    try:
        port=mux.sock.getsockname()[1]
        endpoints=[Endpoint(ip,port) for ip in a.advertise]
        if a.stun:
            class Discovery:
                sockets={4:mux.sock}
                clock=staticmethod(time.monotonic)
            probe=gather(Discovery(),a.stun);endpoints=probe.candidates+endpoints
            print("STUN_REQUESTS",probe.sent,flush=True)
        if not endpoints:
            if a.bind=="0.0.0.0":raise ValueError("provide --advertise your own IP or opt in to STUN")
            endpoints=[Endpoint(a.bind,port)]
        card=Card.create(match,ed,x,endpoints)
        print("JOIN_CARD",card.encode(),flush=True)
        print("Paste one private manifest for all 10 players before the agreed start time.",flush=True)
        encoded=input().strip();data=decode_manifest(match,secret,encoded)
        cards=[Card.decode(match,c) for c in data["cards"]]
        matches=[i for i,c in enumerate(cards) if c.signing_key==card.signing_key and c.exchange_key==card.exchange_key and c.body()==card.body()]
        if len(matches)!=1:raise ValueError("local card not assigned exactly once")
        i=matches[0];print("ROSTER_DIGEST",data["roster_digest"],"PLAYER",i,flush=True)
        # Numbers and roster are fixed prior to game. Clock skew calibration is a future task.
        if data["start_at"]<time.time()-2:raise ValueError("start time already passed; make a fresh manifest")
        config=dict(**data,player=i,secret=secret.hex(),match=match.hex(),private=raw_private(ed),x_private=raw_private(x),experimental_lanes=a.experimental_lanes)
        return worker(config,preopened=mux)
    finally:
        mux.close()
if __name__=="__main__":sys.exit(main())
