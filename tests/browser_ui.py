import os,subprocess,json
from playwright.sync_api import sync_playwright
p=subprocess.Popen(["node","server/serve.js"],env={**os.environ,"PORT":"18787"},stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
try:
 print(p.stdout.readline().strip())
 with sync_playwright() as pw:
  args=["--no-sandbox","--disable-dev-shm-usage"]
  b=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH","/tmp/chromium"),headless=True,args=args)
  page=b.new_page(viewport={"width":1100,"height":900});errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
  page.goto("http://127.0.0.1:18787/");page.click("#create");page.wait_for_function("document.querySelector('#invite').value.startsWith('ZDR1.')")
  assert not page.is_checked("#stun");assert page.title()=="LudoMesh · 星群竞技场"
  page.fill("#invite","not-a-room");page.click("#join");page.wait_for_function("document.querySelector('#status').textContent.includes('invalid')")
  page.click("#create");page.fill("#invite","ZDR1.（私密邀请码示意）");page.screenshot(path="BROWSER_UI.png",full_page=True)
  assert not errors,errors
  print(json.dumps({"browser":b.version,"ui":"passed","invite_generation":True,"invalid_invite_error":True,"stun_default_off":True,"console_errors":errors},ensure_ascii=False))
  b.close()
finally:p.terminate();p.wait()
