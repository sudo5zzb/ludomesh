import os, subprocess, time, urllib.request
from playwright.sync_api import sync_playwright
port=8791
server=subprocess.Popen(["node","server/serve.js"],env={**os.environ,"HOST":"127.0.0.1","PORT":str(port)},stdout=subprocess.PIPE,stderr=subprocess.PIPE)
base=f"http://127.0.0.1:{port}/examples/connectivity/index.html"
try:
 for _ in range(100):
  try:
   urllib.request.urlopen(f"http://127.0.0.1:{port}/health",timeout=.5);break
  except Exception:time.sleep(.1)
 else:raise Exception("server did not start")
 with sync_playwright() as p:
  browsers=[p.chromium.launch(headless=True,args=["--no-sandbox"]) for _ in range(2)]
  pages=[b.new_page() for b in browsers]
  errors=[]
  for page in pages:
   page.on("pageerror",lambda e:errors.append(str(e)))
   page.goto(base)
   page.locator("#cf").uncheck()
   page.locator("#google").uncheck()
   page.locator("#attempts").select_option("1")
  a,b=pages
  a.locator("#create").click()
  invite=a.locator("#invite").input_value()
  assert invite.startswith("ZDR2.")
  b.locator("#invite").fill(invite)
  b.locator("#join").click()
  for page in pages:
   page.get_by_text("所有直连路径已验证",exact=False).wait_for(timeout=60000)
   page.locator("#links").wait_for(timeout=10000)
   for _ in range(20):
    if page.locator("#rtt").inner_text()!="—" and page.locator("#links").inner_text()=="1/1":break
    page.wait_for_timeout(500)
   assert page.locator("#links").inner_text()=="1/1"
   assert 4 <= int(page.locator("#requests").inner_text()) <= 8
   assert page.locator("#rtt").inner_text()!="—"
  assert not errors,errors
  print("Two separate Chromium processes: v2 bounded setup requests, direct data probes passed")
  for browser in browsers:browser.close()
finally:
 server.terminate();server.wait(timeout=10)
