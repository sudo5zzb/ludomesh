"""Actual Chromium WebRTC end-to-end. Requires an enumerable local interface.
Do not silently fall back to a mocked transport on failure.
"""
import os,subprocess,json,time
from playwright.sync_api import sync_playwright
def wait_until(page, expression, timeout=30):
 deadline=time.monotonic()+timeout
 while time.monotonic()<deadline:
  if page.evaluate(expression):return
  time.sleep(.05)
 raise TimeoutError("browser assertion timed out: "+expression)
p=subprocess.Popen(["node","server/serve.js"],env={**os.environ,"PORT":"18787"},stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
try:
 print(p.stdout.readline().strip(),flush=True)
 with sync_playwright() as pw:
  kwargs={"headless":True,"args":["--no-sandbox","--disable-dev-shm-usage","--disable-features=WebRtcHideLocalIpsWithMdns","--allow-loopback-in-peer-connection"]}
  if os.getenv("CHROMIUM_PATH"):kwargs["executable_path"]=os.environ["CHROMIUM_PATH"]
  browsers=[pw.chromium.launch(**kwargs) for _ in range(2)]
  a,c=[b.new_page() for b in browsers]
  for page in (a,c):page.goto("http://127.0.0.1:18787/")
  invite=a.evaluate("async()=>{const z=await import('/src/index.js');window.h=await z.createPeerInvite();return h.invite}")
  answer=c.evaluate("async i=>{const z=await import('/src/index.js');window.j=await z.joinPeerInvite(i);window.received=[];j.link.on('message',(d,ch)=>received.push([d,ch]));return j.answer}",invite)
  a.evaluate("async ans=>{await h.accept(ans);await h.link.waitConnected()}",answer)
  c.evaluate("async()=>await j.link.waitConnected()")
  assert a.evaluate("h.link.send('hello')");wait_until(c,"() => received.length===1")
  assert c.evaluate("received[0][0]")== "hello"
  print(json.dumps({"manual_two_browser_processes":"passed","stats":a.evaluate("h.link.stats()")}),flush=True)
  a.evaluate("h.link.close()");c.evaluate("j.link.close()")
  pages=[a,c]+[browsers[i%2].new_page() for i in range(2)]
  for page in pages[2:]:page.goto("http://127.0.0.1:18787/")
  roomInvite=a.evaluate("async()=>{let z=await import('/src/index.js');return z.createRoomInvite(4)}")
  for page in pages:page.evaluate("i=>{window.setup=(async()=>{const z=await import('/src/index.js');window.room=await z.connectRoom(i);return true})().catch(e=>{window.setupError=e.message;return false;})}",roomInvite)
  for page in pages:wait_until(page,"() => Boolean(window.room?.ready||window.setupError)",120);assert page.evaluate("!window.setupError"),page.evaluate("window.setupError")
  assert all(page.evaluate("room.signalingRequests===3") for page in pages)
  for page in pages:page.evaluate("async()=>{const z=await import('/src/index.js');window.g=new z.Lockstep(room,{initialState:{v:0},reduce:(s,a)=>({v:s.v+a.reduce((x,y)=>x+y,0)}),hashEvery:10});}")
  # Shut down the optional signaling process before simulated gameplay.
  p.terminate();p.wait()
  for i,page in enumerate(pages):page.evaluate("i=>{let f=0;window.run=setInterval(()=>{g.poll();if(f<100&&g.submit((i+f)%6))f++;if(g.confirmedFrame===100)clearInterval(run);},30)}",i)
  for page in pages:wait_until(page,"() => g.confirmedFrame===100",15)
  results=[page.evaluate("({state:g.state,stats:g.stats})") for page in pages]
  assert all(x["stats"]["hashMismatches"]==0 and x["stats"]["conflicts"]==0 for x in results)
  assert len(set(json.dumps(x["state"]) for x in results))==1
  print(json.dumps({"four_browser_context_room":"passed","server_stopped_before_game":True,"results":results}),flush=True)
  for b in browsers:b.close()
finally:
 if p.poll() is None:p.terminate();p.wait()
