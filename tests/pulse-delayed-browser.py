"""Real Chromium processes, injected delayed ICE candidate visibility.
This is an SDK timing regression test, not a simulated ISP or WAN benchmark."""
import os, subprocess, time, urllib.request, json
from playwright.sync_api import sync_playwright

PORT=8793
URL=f"http://127.0.0.1:{PORT}/examples/connectivity/index.html"
server=subprocess.Popen(["node","server/serve.js"],env={**os.environ,"HOST":"127.0.0.1","PORT":str(PORT)},stdout=subprocess.PIPE,stderr=subprocess.PIPE)
# Keep the actual RTCPeerConnection, UDP sockets, DTLS and SCTP. Decorate only
# the SDK-facing candidate event and SDP visibility; delays exceed v2's
# injected gather deadline. This is an admissible "late candidate" schedule.
JS="""(delay)=>{window.delayedFactory=(config)=>{
 let pc=new RTCPeerConnection(config),reveal=Infinity,handlers=new Map();
 return new Proxy(pc,{get(target,key){
  if(key==="setLocalDescription")return async (...args)=>{reveal=performance.now()+delay;return target.setLocalDescription(...args)};
  if(key==="localDescription"){let d=target.localDescription;if(d&&performance.now()<reveal){return {type:d.type,sdp:d.sdp.split(/\\r?\\n/).filter(l=>!l.startsWith("a=candidate:")&&l!=="a=end-of-candidates").join("\\r\\n")}}return d;}
  if(key==="iceGatheringState"&&performance.now()<reveal&&target.iceGatheringState==="complete")return "gathering";
  if(key==="addEventListener")return (name,fn,...rest)=>{if(!["icecandidate","icegatheringstatechange"].includes(name))return target.addEventListener(name,fn,...rest);const cb=e=>setTimeout(()=>fn(e),Math.max(0,reveal-performance.now()));handlers.set(fn,cb);target.addEventListener(name,cb,...rest)};
  if(key==="removeEventListener")return (name,fn,...rest)=>target.removeEventListener(name,handlers.get(fn)||fn,...rest);
  let v=Reflect.get(target,key,target);return typeof v==="function"?v.bind(target):v;
 }});
};}"""
START="""async ({code,protocol,delayed,socket})=>{
 const m=await import('/src/index.js');const connect=protocol===2?m.connectAdaptiveRoom:m.connectPulseRoom;
 const opts={signalingUrl:location.origin,setupTimeout:18000,setupTransport:socket?"socket":"http",profiles:[{iceServers:[],rtcFactory:delayed?window.delayedFactory:null,gatherTimeout:1000,connectionTimeout:10000}]};
 window.pending=connect(code,opts).then(r=>{window.room=r;return {ready:r.ready,report:r.connectionDiagnostics}}).catch(e=>({ready:false,report:e.diagnostics}));
 return true;
}"""
try:
 for _ in range(100):
  try: urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health",timeout=.5);break
  except Exception:time.sleep(.1)
 else:raise RuntimeError("server startup failed")
 with sync_playwright() as p:
  browsers=[p.chromium.launch(headless=True,executable_path=os.environ.get("CHROMIUM_PATH"),args=["--no-sandbox"]) for _ in range(2)]
  pages=[b.new_page() for b in browsers]
  cases=[(2,True,False),(3,True,True),(3,False,True)]
  for protocol,delayed,expected in cases:
   for page in pages:
    page.goto(URL);page.evaluate(JS,2200)
   code=pages[0].evaluate("""async protocol=>{const m=await import('/src/index.js');return (protocol===2?m.createAdaptiveInvite:m.createPulseInvite)(2,{attempts:1})}""",protocol)
   for page in pages:page.evaluate(START,{"code":code,"protocol":protocol,"delayed":delayed,"socket":os.environ.get("PULSE_SOCKET")=="1"})
   results=[page.evaluate("window.pending") for page in pages]
   assert all(r["ready"]==expected for r in results),json.dumps(results)
   if expected:
    if os.environ.get("PULSE_SOCKET")=="1":assert all(r["report"]["socketUpgrades"]==1 and r["report"]["setupHttpRequests"]==0 for r in results),results
    assert all(r["report"]["attempts"][0]["proofCount"]==1 for r in results)
    if delayed:assert sum(r["report"]["attempts"][0]["rxCandidates"] for r in results)>0,results
    stats=[page.evaluate("window.room.stats()") for page in pages]
    assert all(not next(iter(x["pairs"].values()))["relayed"] for x in stats)
    # Test an application message after room commit, not just proof.
    pages[1].evaluate("""()=>{window.got=new Promise(resolve=>room.on("message",({data})=>resolve(data)))}""")
    assert pages[0].evaluate("""()=>room.send(room.connectedPeers[0],"pulse-after-signal",{channel:"reliable"})""")
    assert pages[1].evaluate("window.got")=="pulse-after-signal"
   print(json.dumps({"protocol":protocol,"delayedCandidateMs":2200 if delayed else 0,"success":expected,"requests":[r["report"]["setupRequests"] for r in results],"rxCandidates":[r["report"]["attempts"][0].get("rxCandidates") for r in results],"elapsedMs":[r["report"]["elapsedMs"] for r in results]}))
   for page in pages:page.evaluate("window.room?.close()")
  for b in browsers:b.close()
finally:
 server.terminate();server.wait(timeout=10)
