"""Optional real libnice ICE (no TURN or external STUN), local IPv4 sanity benchmark.
Uses installed ABI via ctypes; does not equate localhost with NAT coverage.
"""
import ctypes as C,ctypes.util as U,time,hmac,statistics
from zeroduel.peer import Peer
from zeroduel.invite import Room,Endpoint
P=C.c_void_p;I=C.c_int;UI=C.c_uint;S=C.c_char_p
def load(name):
    path=U.find_library(name)
    if not path:raise RuntimeError(f"missing {name} runtime")
    return C.CDLL(path)
nice=load("nice");glib=load("glib-2.0");obj=load("gobject-2.0")
def fn(lib,name,ret,args):
    f=getattr(lib,name);f.restype=ret;f.argtypes=args;return f
ctx_new=fn(glib,"g_main_context_new",P,[])
iteration=fn(glib,"g_main_context_iteration",I,[P,I])
ctx_free=fn(glib,"g_main_context_unref",None,[P])
free=fn(glib,"g_free",None,[P]);unref=fn(obj,"g_object_unref",None,[P])
set_prop=obj.g_object_set;set_prop.restype=None;set_prop.argtypes=[P,S]
new=fn(nice,"nice_agent_new",P,[P,I])
new_address=fn(nice,"nice_address_new",P,[])
set_address=fn(nice,"nice_address_set_from_string",I,[P,S]);free_address=fn(nice,"nice_address_free",None,[P])
add_address=fn(nice,"nice_agent_add_local_address",I,[P,P])
add_stream=fn(nice,"nice_agent_add_stream",UI,[P,UI])
name_stream=fn(nice,"nice_agent_set_stream_name",I,[P,UI,S])
gather=fn(nice,"nice_agent_gather_candidates",I,[P,UI])
sdp=fn(nice,"nice_agent_generate_local_sdp",P,[P])
remote=fn(nice,"nice_agent_parse_remote_sdp",I,[P,S])
state=fn(nice,"nice_agent_get_component_state",I,[P,UI,UI])
send=fn(nice,"nice_agent_send",I,[P,UI,UI,UI,S])
CB=C.CFUNCTYPE(None,P,UI,UI,UI,P,P)
attach=fn(nice,"nice_agent_attach_recv",I,[P,UI,UI,P,CB,P])
KEY=b"local comparative benchmark key"
def payload(x):return x+hmac.digest(KEY,x,"sha256")
def ice_trial():
    ctx=ctx_new();agents=[];callbacks=[];got=[set(),set()]
    try:
        streams=[]
        for role in (0,1):
            a=new(ctx,0);assert a
            agents.append(a)
            set_prop(a,b"controlling-mode",I(role==0),P(0))
            set_prop(a,b"ice-tcp",I(0),P(0))
            set_prop(a,b"upnp",I(0),P(0))
            ip=new_address();assert set_address(ip,b"127.0.0.1")
            assert add_address(a,ip);free_address(ip)
            st=add_stream(a,1);assert st
            assert name_stream(a,st,b"application")
            def receive(agent,stream,component,n,buf,user,role=role):
                data=C.string_at(buf,n)
                if data==payload(b"A"):got[role].add(b"A")
                elif data==payload(b"B"):got[role].add(b"B")
            cb=CB(receive);callbacks.append(cb);assert attach(a,st,1,ctx,cb,None)
            assert gather(a,st);streams.append(st)
        text=[]
        until=time.monotonic()+2
        while time.monotonic()<until:
            while iteration(ctx,0):pass
            text=[]
            for a in agents:
                value=sdp(a);text.append(C.string_at(value));free(value)
            if all(b"a=candidate:" in x for x in text):break
            time.sleep(.001)
        # All candidates loopback, no TURN or external STUN configured.
        assert all(b"127.0.0.1" in x for x in text),text
        start=time.monotonic()
        assert remote(agents[0],text[1])>0 and remote(agents[1],text[0])>0
        sent=False
        while time.monotonic()-start<3:
            while iteration(ctx,0):pass
            if not sent and all(state(a,s,1) in (4,5) for a,s in zip(agents,streams)):
                for i,(a,s) in enumerate(zip(agents,streams)):
                    data=payload(b"A" if i==0 else b"B");assert send(a,s,1,len(data),data)==len(data)
                sent=True
            if got==[{b"B"},{b"A"}]:return (time.monotonic()-start)*1000,sum(map(len,text))
            time.sleep(.001)
        raise RuntimeError(f"ICE test timed out: states {[state(a,s,1) for a,s in zip(agents,streams)]} {got}")
    finally:
        for a,st,cb in zip(agents,streams,callbacks):
            # unref agent destroys the stream; keep callback alive until cleanup finishes.
            unref(a)
        ctx_free(ctx)
def zd_trial():
    room=Room.create();a=Peer(room,0,families=(4,),binds={4:"127.0.0.1"});b=Peer(room,1,families=(4,),binds={4:"127.0.0.1"})
    try:
        from zeroduel.invite import encode_card
        cards=encode_card(room,[Endpoint("127.0.0.1",a.port)],0),encode_card(room,[Endpoint("127.0.0.1",b.port)],1)
        start=time.monotonic();a.add_candidates([Endpoint("127.0.0.1",b.port)]);b.add_candidates([Endpoint("127.0.0.1",a.port)])
        sent=False;got=[set(),set()]
        while time.monotonic()-start<3:
            ae=a.tick();be=b.tick()
            for es,r in ((ae,0),(be,1)):
                for e in es:
                    if e.kind=="input" and e.data[1] in (payload(b"A"),payload(b"B")):got[r].add(e.data[1][:1])
            if not sent and a.state==b.state=="connected":
                a.send_input(1,payload(b"A"));b.send_input(1,payload(b"B"));sent=True
            if got==[{b"B"},{b"A"}]:return (time.monotonic()-start)*1000,sum(map(len,cards))
            time.sleep(.001)
        raise RuntimeError("direct loopback timed out")
    finally:a.close();b.close()
if __name__=="__main__":
    for label,trial in (("libnice-direct-ICE",ice_trial),("ZeroDuel-v0.3",zd_trial)):
        out=[trial() for _ in range(20)]
        times=sorted(x[0] for x in out)
        print(label,"success",len(out),"/20","P50-ms",round(statistics.median(times),1),"P95-ms",round(times[18],1),"mean-SDP-or-card-bytes",round(statistics.mean(x[1] for x in out),1))
    print("Loopback only; timing starts at remote candidate exchange (local discovery excluded). No ICE TURN or server; HMAC app message in both, ZeroDuel also encrypts and performs X25519.")
