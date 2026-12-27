import os,subprocess,time
from playwright.sync_api import sync_playwright
port=18787
p=subprocess.Popen(["node","server/serve.js"],env={**os.environ,"PORT":str(port)},stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
try:
 print(p.stdout.readline().strip(),flush=True)
 with sync_playwright() as pw:
  b=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH","/tmp/chromium"),headless=True,args=["--no-sandbox","--disable-dev-shm-usage"])
  a=b.new_page();c=b.new_page()
  for page in (a,c):page.goto(f"http://127.0.0.1:{port}/")
  invite=a.evaluate("""async()=>{const z=await import('/src/index.js');window.h=await z.createPeerInvite();return h.invite}""")
  print("invite len",len(invite),flush=True)
  answer=c.evaluate("""async invite=>{const z=await import('/src/index.js');window.j=await z.joinPeerInvite(invite);window.received=[];j.link.on('message',(d,ch)=>received.push([d,ch]));return j.answer}""",invite)
  a.evaluate("async ans=>{await h.accept(ans);await h.link.waitConnected()}",answer)
  c.evaluate("async()=>await j.link.waitConnected()")
  assert a.evaluate("h.link.send('hello')");c.wait_for_function("received.length===1")
  print(c.evaluate("received"),a.evaluate("h.link.stats()"),flush=True)
  b.close()
finally:p.terminate();p.wait()
