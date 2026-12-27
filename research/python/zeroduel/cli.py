"""Two-device direct play; optional rendezvous during connection setup only."""
import argparse, json, queue, sys, threading, time
from .peer import Peer
from .invite import Room, Endpoint, encode_card, decode_card
from .gateway import GatewayLease
from .discovery import local_candidates, default_gateways
from .lockstep import Lockstep
from .stun import gather
from .rendezvous import Race, invite as rendezvous_invite, parse_invite

def main():
    ap=argparse.ArgumentParser(description="ZeroDuel direct-only P2P demo")
    ap.add_argument("role",choices=["host","join"])
    ap.add_argument("--invite",help="private host invite code")
    ap.add_argument("--rendezvous",action="append",default=[],help="optional numeric matchmaking service (repeatable, staggered, handshake only)")
    ap.add_argument("--wait-seconds",type=int,default=300,help="maximum optional matchmaking wait")
    ap.add_argument("--stun",action="append",default=[],help="opt-in public or private STUN host:port (repeatable; no relay)")
    ap.add_argument("--public-stun",action="store_true",help="opt in to Cloudflare public STUN; does not exchange room codes")
    ap.add_argument("--experimental-lanes",action="store_true",help="opt-in separate send/receive route research")
    ap.add_argument("--lane-rotation",type=float,default=15,help="experimental direct-path rotation interval in seconds")
    ap.add_argument("--nat64-prefix",help="explicit network-provided PREF64; IPv4 to IPv6 synthesis")
    ap.add_argument("--port",type=int,default=0,help="local UDP listening port")
    ap.add_argument("--family",choices=["4","6","dual"],default="dual")
    ap.add_argument("--advertise",action="append",default=[],help="numeric local/public IP:port or [IPv6]:port (repeatable)")
    ap.add_argument("--peer",action="append",default=[],help="remote numeric candidate (repeatable)")
    ap.add_argument("--auto-map",action="store_true",help="opt-in first-hop gateway mapping")
    ap.add_argument("--map-gateway",help="optional own first-hop router IP (PCP / NAT-PMP)")
    ap.add_argument("--map-protocol",choices=["auto","pcp","pmp"],default="auto")
    ap.add_argument("--bind4",default="0.0.0.0")
    ap.add_argument("--bind6",default="::")
    args=ap.parse_args()
    if args.role=="join":
        if not args.invite:ap.error("join requires --invite")
        if args.invite.startswith("ZD2."):
            if not args.rendezvous:ap.error("ZD2 invite requires --rendezvous")
            room,role,candidates=parse_invite(args.invite),0,[]
        else:room,role,candidates=decode_card(args.invite)
        if role!=0:ap.error("host invite required")
        role=1
    else:room=Room.create();role=0;candidates=[]
    families=(4,6) if args.family=="dual" else (int(args.family),)
    peer=Peer(room,role,args.port,families,binds={4:args.bind4,6:args.bind6},nat64_prefix=args.nat64_prefix,experimental_lanes=args.experimental_lanes,lane_rotation=max(1,min(60,args.lane_rotation)))
    lease=None
    try:
        peer.add_candidates(candidates+[Endpoint.parse(x) for x in args.peer])
        if args.rendezvous:peer.rendezvous=Race(peer,[Endpoint.parse(x) for x in args.rendezvous],wait_seconds=max(10,min(900,args.wait_seconds)))
        advertised=[Endpoint.parse(x) for x in args.advertise]
        if not advertised:advertised=local_candidates(peer.port,peer.sockets)
        gateway=args.map_gateway
        if args.auto_map and not gateway:
            gateways=default_gateways();gateway=gateways[0] if gateways else None
            if gateway is None:print("No IPv4 default gateway detected",flush=True)
        if gateway:
            try:
                lease=GatewayLease(gateway,peer.port,args.map_protocol)
                mapped=lease.acquire();advertised.insert(0,mapped)
                print("GATEWAY MAP",mapped,flush=True);lease.maintain()
            except (OSError,ValueError) as e:print("MAP UNAVAILABLE:",e,flush=True)
        stun_services=args.stun+ (["stun.cloudflare.com:3478"] if args.public_stun else [])
        stun_sent=0
        if stun_services:
            probe=gather(peer,stun_services);stun_sent=probe.sent
            advertised=probe.candidates+advertised
            print("STUN CANDIDATES", ", ".join(str(x) for x in probe.candidates), "requests",probe.sent,flush=True)
        if not advertised:
            advertised=[Endpoint("127.0.0.1" if v==4 else "::1",peer.port) for v in peer.sockets]
            print("默认邀请地址仅用于本机测试。跨设备请 --advertise 或 --map-gateway。",flush=True)
        print(f"LOCAL UDP PORT {peer.port}",flush=True)
        advertised=list(dict.fromkeys(advertised))[:8]
        print("CANDIDATES",", ".join(str(e) for e in advertised),flush=True)
        if role==0 and peer.rendezvous:
            print("INVITE",rendezvous_invite(room),flush=True)
            print("OFFLINE INVITE",encode_card(room,advertised,role),flush=True)
        else:print("INVITE" if role==0 else "ANSWER",encode_card(room,advertised,role),flush=True)
        print("Commands: w/a/s/d move | f fire | /peer <answer code or IP:port> | /stats | /refresh | q quit",flush=True)
        lines=queue.Queue()
        def reader():
            for line in sys.stdin:lines.put(line.strip())
        threading.Thread(target=reader,daemon=True).start()
        game=Lockstep(peer);commands=queue.Queue(maxsize=64)
        last_render=0.;next_tick=None;stop=False;last_hash=0
        def display():
            g=game.arena
            grid=[["." for _ in range(12)] for _ in range(7)]
            grid[g.ay][g.ax]="A";grid[g.by][g.bx]="B" if (g.ax,g.ay)!=(g.bx,g.by) else "*"
            print(f"YOU {'A' if role==0 else 'B'} | A {g.ahp} HP B {g.bhp} HP | tick={g.tick} | state={peer.state} RTT≈{peer.srtt*1000:.0f}ms\n"+"\n".join("".join(r) for r in grid),flush=True)
        while not stop:
            for ev in peer.tick():
                game.handle(ev)
                if ev.kind not in ("reliable","snapshot","input"):print(ev.kind.upper(),ev.data,flush=True)
            game.advance()
            if game.hash_matches>last_hash:
                last_hash=game.hash_matches;print("HASH MATCH",last_hash,flush=True)
            if game.hash_mismatches or game.conflicts:
                print("DESYNC: state/input conflict; stop and inspect",flush=True);break
            while not lines.empty():
                line=lines.get()
                try:
                    if line=="q":stop=True;break
                    elif line=="/stats":print(json.dumps({**peer.stats,"stun_requests":stun_sent,"rendezvous_requests":peer.rendezvous.sent if peer.rendezvous else 0,"tick":game.arena.tick,"hash_matches":game.hash_matches,"ledger":game.ledger.digest.hex(),"directional_rotations":peer.lanes.rotations if peer.lanes else 0,"directional_tx":str(peer.lanes.tx) if peer.lanes and peer.lanes.tx else None}),flush=True)
                    elif line=="/refresh" and peer.state!="connected":
                        # Explicit refresh only, no game-phase third-party requests.
                        if stun_services:
                            updated=gather(peer,stun_services);stun_sent+=updated.sent
                            advertised=list(dict.fromkeys(updated.candidates+advertised))[:8]
                        print("INVITE" if role==0 else "ANSWER",encode_card(room,advertised,role),flush=True)
                    elif line.startswith("/peer "):
                        card=line[6:].strip()
                        if card.startswith("ZD1."):
                            _,r,eps=decode_card(card,room)
                            if r==role:raise ValueError("peer role mismatch")
                            peer.add_candidates(eps)
                        else:peer.add_candidates([Endpoint.parse(card)])
                    elif line in ("w","a","s","d","f"):
                        commands.put_nowait({"w":1,"s":2,"a":3,"d":4,"f":5}[line])
                    elif line:print("unknown command",flush=True)
                except (ValueError,BufferError,KeyError,queue.Full) as e:print("COMMAND:",e,flush=True)
            now=time.monotonic()
            if peer.state=="connected":
                if next_tick is None:next_tick=now
                if now>=next_tick:
                    cmd=commands.get_nowait() if not commands.empty() else 0
                    try:game.submit(cmd)
                    except BufferError:pass
                    next_tick=max(next_tick+1/30,now)
            elif peer.state=="failed":break
            if now-last_render>1.5:
                display();last_render=now
            time.sleep(.005)
    except KeyboardInterrupt:pass
    finally:
        if lease:lease.close()
        peer.close()

if __name__=="__main__":main()
