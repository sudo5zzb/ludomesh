"""Actual 8/16 independent executable players; no launcher traffic relay."""
import sys,subprocess,time,json,argparse,os,socket,threading
from zeroduel.stun import mapped_response
from zeroduel.invite import Endpoint
from zeroduel.roster import group_invite
from zeroduel.field_room import manifest
from zeroduel.field_net import oracle
def run(n,stun=False):
    match=os.urandom(16);secret=os.urandom(32);invite=group_invite(match,secret)
    ps=[];cards=[];rows=[];trace=(8,n,8)
    service=None;thread=None;stop=threading.Event();requests=[]
    if stun:
        service=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);service.bind(("127.0.0.1",0));service.settimeout(.1)
        def reflect():
            while not stop.is_set():
                try:w,addr=service.recvfrom(1024)
                except (TimeoutError,OSError):continue
                requests.append(addr);service.sendto(mapped_response(w,Endpoint.from_addr(addr)),addr)
        thread=threading.Thread(target=reflect,daemon=True);thread.start()
        endpoint=str(Endpoint.from_addr(service.getsockname()))
    try:
        for i in range(n):
            ps.append(subprocess.Popen([sys.executable,"-m","zeroduel.field_room","join","--invite",invite,"--bind","127.0.0.1"]+(["--stun",endpoint] if stun else ["--advertise","127.0.0.1"]),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
        for p in ps:
            line=p.stdout.readline().strip()
            if stun:
                assert line=="STUN_REQUESTS 1",line
                line=p.stdout.readline().strip()
            assert line.startswith("JOIN_CARD "),line
            cards.append(line.split(" ",1)[1])
        if stun:
            assert len(requests)==n
            stop.set();thread.join();service.close()
        code=manifest(match,secret,cards,trace,int(time.time())+4,"adaptive")
        for p in ps:p.stdin.write(code+"\n");p.stdin.flush()
        for p in ps:
            out,err=p.communicate(timeout=40)
            if p.returncode:raise RuntimeError(out+err)
            rows.append(json.loads(out.strip().splitlines()[-1]))
        expected=oracle(n,trace,11)
        for (e,i),(_,root,hp) in expected.items():
            assert rows[i]["hp_trace"][str(e)]==hp
            assert rows[i]["pair_roots"][str(e)]==root
        for r in rows:print(json.dumps(r,sort_keys=True))
        print(json.dumps(dict(players=n,epochs=len(trace),all_match_reference=True,external_game_resources=0,actual_udp_packets=sum(x["udp_packets"] for x in rows),setup_stun_requests=len(requests),reflector_stopped_before_game=stun),sort_keys=True))
    finally:
        stop.set()
        if thread:thread.join()
        if service:service.close()
        for p in ps:
            if p.poll() is None:p.kill();p.wait()
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--n",default=16,type=int);p.add_argument("--stun",action="store_true");a=p.parse_args();run(a.n,a.stun)
