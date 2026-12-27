"""Compare the same direct transport with 1 vs 8 redundant control frames.
Uses deterministic simulated loss, no game-level reliable repair. Run from root.
"""
import statistics
from zeroduel import Peer,Room,Endpoint
from test_transport import Sim

def run(seed,history):
    net=Sim(seed=seed,loss=.25,duplicate=.08)
    aa=("192.0.2.1",1111);bb=("198.51.100.2",2222);r=Room.create()
    a=Peer(r,0,sockets={4:net.socket(aa)},clock=net.clock,input_history=history)
    b=Peer(r,1,sockets={4:net.socket(bb)},clock=net.clock)
    a.add_candidates([Endpoint(*bb)]);b.add_candidates([Endpoint(*aa)])
    submitted={};arrivals={};f=1;next_send=None;end=None
    while net.clock.t<25:
        a.tick()
        for e in b.tick():
            if e.kind=="input":arrivals.setdefault(e.data[0],net.clock.t)
        if a.state==b.state=="connected":
            if next_send is None:next_send=net.clock.t
            if f<=300 and net.clock.t>=next_send:
                a.send_input(f,bytes([f%6]));submitted[f]=net.clock.t;f+=1;next_send+=1/60
                if f==301:end=net.clock.t+1.5
            if end and net.clock.t>=end:break
        net.advance()
    assert len(submitted)==300
    latency=[1000*(t-submitted[f]) for f,t in arrivals.items()]
    return len(arrivals),sorted(latency)[int(.95*len(latency))-1]
if __name__=="__main__":
    for history in (1,8):
        runs=[run(seed,history) for seed in range(11,21)]
        print(f"history={history} delivered={sum(n for n,_ in runs)}/3000 ({sum(n for n,_ in runs)/30:.2f}%) mean-seed-p95={statistics.mean(p for _,p in runs):.1f}ms min-delivered={min(n for n,_ in runs)}/300")
