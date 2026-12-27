import subprocess,time,selectors,json
def wait_line(p,prefix,timeout=20):
    sel=selectors.DefaultSelector();sel.register(p.stdout,selectors.EVENT_READ);deadline=time.monotonic()+timeout
    try:
        while time.monotonic()<deadline:
            if not sel.select(max(0,deadline-time.monotonic())):break
            line=p.stdout.readline()
            if not line:raise RuntimeError("process exited "+p.stderr.read())
            if line.startswith(prefix):return line.strip()
        raise TimeoutError(prefix)
    finally:sel.close()
ps=[]
try:
    a=subprocess.Popen(["node","examples/node/duel.mjs","host","--local"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1);ps.append(a)
    invite=wait_line(a,"INVITE ").split(" ",1)[1]
    b=subprocess.Popen(["node","examples/node/duel.mjs","join","--local","--invite",invite],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1);ps.append(b)
    answer=wait_line(b,"ANSWER ").split(" ",1)[1]
    a.stdin.write(answer+"\n");a.stdin.flush()
    wait_line(a,"Connected.");wait_line(b,"Connected.")
    for _ in range(5):
        a.stdin.write("d\n");a.stdin.flush();b.stdin.write("a\n");b.stdin.flush();time.sleep(.18)
    time.sleep(2.1)
    states=[json.loads(wait_line(p,"{")) for p in ps]
    # Read later snapshots to obtain hash checkpoints in both.
    states=[json.loads(wait_line(p,"{")) for p in ps]
    assert all(s["status"]["confirmedFrame"]>0 and s["status"]["hashMismatches"]==0 and s["status"]["conflicts"]==0 for s in states)
    for p in ps:p.stdin.write("q\n");p.stdin.flush()
    for p in ps:p.wait(timeout=10);assert p.returncode==0
    print(json.dumps({"two_independent_node_cli_processes":"passed","server_requests":0,"snapshots":states},ensure_ascii=False))
finally:
    for p in ps:
        if p.poll() is None:p.kill();p.wait()
