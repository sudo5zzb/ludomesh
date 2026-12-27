import os,queue,socket,subprocess,sys,threading,time,unittest,json
from zeroduel.invite import Endpoint
from zeroduel.stun import mapped_response

class TestCLI(unittest.TestCase):
    def duel(self, assisted=False, stun=False, fallback=False):
        # Two autonomous processes, direct real UDP, no hub or external protocol.
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
            s.bind(("127.0.0.1",0));port=s.getsockname()[1]
        procs=[]
        server=None;primary=None;reflector=None;reflect_thread=None;stop_reflect=threading.Event()
        def start(args):
            proc=subprocess.Popen([sys.executable,"-u","-m","zeroduel.cli",*args],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
            q=queue.Queue();logs=[]
            def reader():
                for line in proc.stdout:logs.append(line.rstrip());q.put(line.rstrip())
            th=threading.Thread(target=reader,daemon=True);th.start()
            procs.append((proc,th,logs));return proc,q,logs
        def wait(q,prefix,timeout=10):
            end=time.monotonic()+timeout
            while time.monotonic()<end:
                try:line=q.get(timeout=max(.01,end-time.monotonic()))
                except queue.Empty:break
                if line.startswith(prefix):return line
            self.fail("did not observe "+prefix+"; logs="+str([x[2][-10:] for x in procs]))
        try:
            extra=[]
            if stun:
                reflector=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);reflector.bind(("127.0.0.1",0));reflector.settimeout(.1)
                def reflect():
                    while not stop_reflect.is_set():
                        try:wire,addr=reflector.recvfrom(1024)
                        except (OSError,TimeoutError):continue
                        reflector.sendto(mapped_response(wire,Endpoint.from_addr(addr)),addr)
                reflect_thread=threading.Thread(target=reflect);reflect_thread.start()
                extra=["--stun",str(Endpoint.from_addr(reflector.getsockname()))]
            if assisted:
                with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                    sock.bind(("127.0.0.1",0));rv=sock.getsockname()[1]
                server=subprocess.Popen([sys.executable,"-u","-m","zeroduel.rendezvous","--listen",f"127.0.0.1:{rv}"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
                self.assertTrue(server.stdout.readline().startswith("RENDEZVOUS"))
                extra=["--rendezvous",f"127.0.0.1:{rv}"]
                if fallback:
                    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                        sock.bind(("127.0.0.1",0));first=sock.getsockname()[1]
                    primary=subprocess.Popen([sys.executable,"-u","-m","zeroduel.rendezvous","--listen",f"127.0.0.1:{first}"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
                    self.assertTrue(primary.stdout.readline().startswith("RENDEZVOUS"))
                    extra=["--rendezvous",f"127.0.0.1:{first}"]+extra
            a,qa,loga=start(["host","--family","4","--bind4","127.0.0.1","--port",str(port),"--advertise",f"127.0.0.1:{port}",*extra])
            invite=wait(qa,"INVITE ").split(" ",1)[1]
            if primary:
                time.sleep(.15);primary.terminate();primary.wait(timeout=3)
            b,qb,logb=start(["join","--family","4","--bind4","127.0.0.1","--invite",invite,*extra])
            if stun:
                answer=wait(qb,"ANSWER ").split(" ",1)[1]
                stop_reflect.set();reflect_thread.join(1);reflector.close()
                a.stdin.write("/peer "+answer+"\n");a.stdin.flush()
            wait(qa,"CONNECTED");wait(qb,"CONNECTED")
            counters=[]
            if server:
                server.terminate();server.wait(timeout=3)
                for proc,q in ((a,qa),(b,qb)):
                    proc.stdin.write("/stats\n");proc.stdin.flush()
                    stats=json.loads(wait(q,"{"))
                    counters.append(stats["rendezvous_requests"])
                    if fallback:self.assertGreaterEqual(stats["rendezvous_requests"],2)
                    else:self.assertEqual(stats["rendezvous_requests"],2)
            a.stdin.write("d\nd\nd\nf\n");a.stdin.flush()
            b.stdin.write("a\na\na\nf\n");b.stdin.flush()
            self.assertTrue(wait(qa,"HASH MATCH"));self.assertTrue(wait(qb,"HASH MATCH"))
            if assisted:
                for i,(proc,q) in enumerate(((a,qa),(b,qb))):
                    proc.stdin.write("/stats\n");proc.stdin.flush()
                    self.assertEqual(json.loads(wait(q,"{"))["rendezvous_requests"],counters[i])
                print("RENDEZVOUS DUEL: service stopped; state hash matches; requests/client",counters,flush=True)
            elif stun:
                for proc,q in ((a,qa),(b,qb)):
                    proc.stdin.write("/stats\n");proc.stdin.flush()
                    stats=json.loads(wait(q,"{"))
                    self.assertEqual(stats["stun_requests"],1);self.assertEqual(stats["rendezvous_requests"],0)
                print("STUN-ONLY CLI DUEL: reflector stopped; 1 request/client, state hash matches",flush=True)
            else:print("TWO-PROCESS DUEL real IPv4 UDP, both independently matched deterministic state hash",flush=True)
        finally:
            stop_reflect.set()
            if reflect_thread:reflect_thread.join(1)
            if reflector:reflector.close()
            if primary:
                if primary.poll() is None:primary.kill();primary.wait()
                primary.stdout.close()
            if server:
                if server.poll() is None:server.kill();server.wait()
                server.stdout.close()
            for proc,th,logs in procs:
                if proc.poll() is None:
                    try:proc.stdin.write("q\n");proc.stdin.flush();proc.wait(timeout=2)
                    except (BrokenPipeError,subprocess.TimeoutExpired):proc.kill();proc.wait()
                proc.stdin.close();proc.stdout.close();th.join(1)
    def test_two_process_duel(self):self.duel()
    def test_rendezvous_shut_down_duel(self):self.duel(assisted=True)
    def test_stun_only_duel(self):self.duel(stun=True)
    def test_fallback_rendezvous_duel(self):self.duel(assisted=True,fallback=True)
if __name__=="__main__":unittest.main()
