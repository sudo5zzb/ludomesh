"""Run with PYTHONPATH pinned to either release; same packet rules and deadlines.
Measures authenticated bilateral input within 30 virtual seconds of B joining.
No physical network, artificial network has zero latency but stateful mapping/filtering.
"""
import collections, json, os
from zeroduel.invite import Endpoint,Room
from zeroduel.peer import Peer
from zeroduel.rendezvous import Pairing,Client,decode,REQUEST

try:from zeroduel.rendezvous import Race
except ImportError:Race=None

class Clock:
    def __init__(self):self.t=100.
    def __call__(self):return self.t
class Network:
    def __init__(self,clock,services):
        self.clock=clock;self.nodes={e:Pairing() for e in services};self.alive=set(services)
        self.external={};self.requests=collections.Counter();self.lose_one=False
    def deliver(self,src,dst,packet):
        if dst in self.nodes:
            self.requests[dst]+=1
            if dst not in self.alive:return
            if self.lose_one and decode(packet)[0]==REQUEST:self.lose_one=False;return
            for to,response in self.nodes[dst].receive(packet,src,self.clock()):
                self.deliver(dst,to,response)
        elif dst in self.external:
            sock,allowed=self.external[dst]
            if sock.filter=="EIF" or src in allowed or (sock.filter=="ADF" and any(e.ip==src.ip for e in allowed)):sock.queue.append((packet,src.socket_addr))

class NAT:
    def __init__(self,net,ip,local,mode):
        self.net=net;self.ip=ip;self.local=local;self.mode,self.filter=mode
        self.maps={};self.queue=collections.deque()
    def getsockname(self):return self.local,50000
    def sendto(self,packet,addr):
        dst=Endpoint.from_addr(addr)
        key=None if self.mode=="EIM" else (dst.ip if self.mode=="ADM" else dst)
        if key not in self.maps:
            ep=Endpoint(self.ip,40000+7*len(self.maps))
            self.maps[key]=(ep,set());self.net.external[ep]=(self,self.maps[key][1])
        ep,allowed=self.maps[key];allowed.add(dst);self.net.deliver(ep,dst,packet)
    def recvfrom(self,n):
        if not self.queue:raise BlockingIOError
        data,src=self.queue.popleft();return data[:n],src
    def close(self):pass
    def rebind(self,ip):
        for ep,_ in self.maps.values():self.net.external.pop(ep,None)
        self.ip=ip;self.maps.clear()

def run(name,delay=0,lose=False,change=False,primary_fail=False,mode_a=("EIM","APDF"),mode_b=("EIM","APDF")):
    clock=Clock();s1=Endpoint("192.0.2.1",33333);s2=Endpoint("192.0.2.2",33333)
    endpoints=[s1,s2] if primary_fail else [s1]
    net=Network(clock,endpoints);net.lose_one=lose
    room=Room.create()
    options={"experimental_lanes":True} if os.getenv("ZERO_DUEL_LANES")=="1" else {}
    a=Peer(room,0,sockets={4:NAT(net,"198.51.100.2","10.0.0.2",mode_a)},clock=clock,**options)
    b=Peer(room,1,sockets={4:NAT(net,"203.0.113.2","10.0.1.2",mode_b)},clock=clock,**options)
    def create(p):return Race(p,endpoints) if Race else Client(p,s1)
    a.rendezvous=create(a)
    for step in range(int(delay*100)):
        if step==int(delay*50):
            if change:a.sockets[4].rebind("198.51.100.22")
            if primary_fail:net.alive.discard(s1)
        a.tick();clock.t+=.01
    if primary_fail and not delay:net.alive.discard(s1)
    b.rendezvous=create(b)
    joined=clock.t;pre=sum(net.requests.values());sent=False;got=[False,False]
    for _ in range(3000):
        aa=a.tick();bb=b.tick()
        if not sent and a.state==b.state=="connected":
            a.send_input(1,b"A");b.send_input(1,b"B");sent=True
        got[0]|=any(e.kind=="input" and e.data==(1,b"B") for e in aa)
        got[1]|=any(e.kind=="input" and e.data==(1,b"A") for e in bb)
        if all(got):break
        clock.t+=.01
    total=sum(net.requests.values());after=None
    if all(got):
        net.alive.clear()
        for _ in range(300):a.tick();b.tick();clock.t+=.01
        after=sum(net.requests.values())-total
    return dict(case=name,success=all(got),first_bilateral_input_s=round(clock.t-joined-(3 if all(got) else 0),3) if all(got) else None,
                before_join_requests=pre,total_requests=total,game_extra_requests=after)

if __name__=="__main__":
    cases=[run("clean"),run("wait30",delay=30),run("wait120",delay=120),run("wait30_loss",delay=30,lose=True),
           run("wait30_rebind_loss",delay=30,lose=True,change=True),
           run("wait30_node_lost",delay=30,primary_fail=True),
           run("strict_APDM",mode_a=("APDM","APDF"),mode_b=("APDM","APDF"))]
    for x in cases:print(json.dumps(x,sort_keys=True))
    modes=[("EIM","EIF"),("EIM","APDF"),("APDM","EIF"),("APDM","APDF")]
    if os.getenv("FULL_NAT_MATRIX")=="1":modes=[(m,f) for m in ("EIM","ADM","APDM") for f in ("EIF","ADF","APDF")]
    for a in modes:
        for b in modes:print(json.dumps(run("/".join(a)+" vs "+"/".join(b),mode_a=a,mode_b=b),sort_keys=True))
