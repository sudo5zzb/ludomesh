"""Reproduce synthetic NAT pairing matrix and in-process rendezvous storage/load estimate."""
import time, tracemalloc
from zeroduel.invite import Endpoint
from zeroduel.rendezvous import Pairing, REQUEST, REGISTER, encode, decode, WIRE
from test_rendezvous import simulated_pair

def matrix():
    modes=[("EIM","EIF"),("EIM","APDF"),("APDM","EIF"),("APDM","APDF")]
    print("Synthetic network pair matrix, no port scans; real ZeroDuel protocol on virtual sockets.")
    print("A mode | B mode | connected | setup simulated seconds | server requests")
    for a in modes:
        for b in modes:
            clock,net,x,y=simulated_pair(*a,*b)
            ok=x.state==y.state=="connected"
            print("/".join(a),"|","/".join(b),"|",str(ok),"|",round(clock.t-100,3),"|",net.server_requests)
def load_test(n=10000):
    p=Pairing(max_rooms=n);a=Endpoint("192.0.2.2",12345);b=Endpoint("198.51.100.3",12345)
    tracemalloc.start()
    begin=time.perf_counter()
    for i in range(n):
        tag=i.to_bytes(16,"big")
        for role,ep in enumerate((a,b)):
            nonce=(i*2+role).to_bytes(16,"big")
            challenge=p.receive(encode(REQUEST,role,tag,nonce),ep,100.0)[0][1]
            p.receive(encode(REGISTER,role,tag,nonce,decode(challenge)[4]),ep,100.0)
    elapsed=time.perf_counter()-begin
    current,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    assert len(p.rooms)==n and p.stats["received"]==n*4 and p.stats["matches_sent"]==n*2
    print(f"Pairing-only in-process benchmark: {n} matched rooms, {p.stats}, {elapsed:.3f} s with tracemalloc; retained traced {current/1024/1024:.2f} MiB, peak {peak/1024/1024:.2f} MiB. Not RSS, not real network or VPS throughput.")
    print(f"Payload size {WIRE.size} bytes; nominal per match 4 requests + 4 replies: {8*WIRE.size} bytes, IPv4 UDP/IP header estimate {8*(WIRE.size+28)} bytes excl link headers.")

if __name__=="__main__":matrix();load_test()
