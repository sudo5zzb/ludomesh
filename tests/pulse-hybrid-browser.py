"""Actual Chromium and Node/Werift interoperation, same hosted environment.
No claim about consumer WAN or NAT coverage."""
import os, subprocess, time, urllib.request, json
from playwright.sync_api import sync_playwright
PORT=8794;root=f"http://127.0.0.1:{PORT}";server=subprocess.Popen(["node","server/serve.js"],env={**os.environ,"HOST":"127.0.0.1","PORT":str(PORT)},stdout=subprocess.PIPE,stderr=subprocess.PIPE)
native=None
try:
 for _ in range(100):
  try:urllib.request.urlopen(root+"/health",timeout=.5);break
  except Exception:time.sleep(.1)
 else:raise RuntimeError("server startup failed")
 with sync_playwright() as p:
  b=p.chromium.launch(headless=True,executable_path=os.environ.get("CHROMIUM_PATH"),args=["--no-sandbox","--disable-features=WebRtcHideLocalIpsWithMdns"])
  page=b.new_page();page.goto(root+"/examples/pulse/index.html")
  invite=page.evaluate("""async()=>{const m=await import('/src/index.js');return m.createPulseInvite(2,{attempts:1})}""")
  native=subprocess.Popen(["node","tests/pulse-hybrid-peer.mjs",root,invite],stdout=subprocess.PIPE,stderr=subprocess.PIPE,stdin=subprocess.PIPE,text=True)
  info=page.evaluate("""async ({invite,socket})=>{const m=await import('/src/index.js');try{window.room=await m.connectPulseRoom(invite,{signalingUrl:location.origin,setupTransport:socket?"socket":"http",profiles:[{iceServers:[],connectionTimeout:25000}],setupTimeout:50000});return {ready:room.ready,proof:room.connectionDiagnostics.attempts[0].proofCount,upgrades:room.connectionDiagnostics.socketUpgrades,http:room.connectionDiagnostics.setupHttpRequests}}catch(e){return {ready:false,diagnostics:e.diagnostics}}}""",{"invite":invite,"socket":os.environ.get("PULSE_SOCKET")=="1"})
  assert info["ready"],json.dumps(info)
  native_status=json.loads(native.stdout.readline());assert native_status["ready"],native_status
  assert native_status["proof"]==info["proof"]==1
  if os.environ.get("PULSE_SOCKET")=="1":assert native_status["upgrades"]==info["upgrades"]==1 and native_status["http"]==info["http"]==0
  result=page.evaluate("""()=>new Promise((resolve,reject)=>{const t=setTimeout(()=>reject(Error('Native echo timeout')),6000);room.on('message',({data})=>{if(data==='native-response'){clearTimeout(t);resolve(data)}});room.send(room.connectedPeers[0],'browser-challenge',{channel:'reliable'})})""")
  assert result=="native-response";print(json.dumps({"browser":"Chromium","native":"Werift","directProof":True,"applicationEcho":True,"requests":native_status["requests"]}))
  page.evaluate("room.close()");b.close();native.stdin.write("done\n");native.stdin.flush();assert native.wait(timeout=10)==0
finally:
 if native and native.poll() is None:native.terminate();native.wait(timeout=10)
 server.terminate();server.wait(timeout=10)
