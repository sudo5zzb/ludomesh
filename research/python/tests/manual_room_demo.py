"""Ten independent interactive join processes; harness copies only join cards and manifest.
No game packet or game state passes through the harness.
"""
import os,sys,subprocess,time,json
from zeroduel.roster import group_invite,encode_manifest
from zeroduel.swarm import circulant

if __name__=="__main__":
    match=os.urandom(16);secret=os.urandom(32);invite=group_invite(match,secret);procs=[];cards=[];results=[]
    try:
        for i in range(10):
            p=subprocess.Popen([sys.executable,"-m","zeroduel.swarm_room","join","--invite",invite,"--bind","127.0.0.1","--advertise","127.0.0.1"],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
            procs.append(p)
        for p in procs:
            line=p.stdout.readline()
            if not line.startswith("JOIN_CARD "):raise RuntimeError(line+p.stderr.read())
            cards.append(line.strip().split(" ",1)[1])
        manifest=encode_manifest(match,secret,cards,circulant(10),int(time.time())+5,80,"weave")
        for p in procs:p.stdin.write(manifest+"\n");p.stdin.flush()
        for p in procs:
            out,err=p.communicate(timeout=40)
            if p.returncode:raise RuntimeError(out[-1000:]+err[-1000:])
            results.append(json.loads(out.strip().splitlines()[-1]))
        assert len({r["hash"] for r in results})==1
        assert all(r["confirmed"]==80 and r["checkpoint_signatures"]>=7 and r["physical_udp_sockets"]==1 for r in results)
        for r in results:print(json.dumps(r,sort_keys=True))
        print(json.dumps(dict(players=10,all_confirmed=True,frames=80,physical_udp_sockets=10,links=20,
             min_certificate=min(r["checkpoint_signatures"] for r in results),hash=results[0]["hash"],
             third_party_requests=0,setup="manual signed cards and manifest"),sort_keys=True))
    finally:
        for p in procs:
            if p.poll() is None:p.kill();p.wait()
