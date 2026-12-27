#!/usr/bin/env node
import http from "node:http";
import {readFile} from "node:fs/promises";
import {fileURLToPath} from "node:url";
import {createSignaling} from "./signaling.js";
import {createAdaptiveSignaling} from "./adaptive-signaling.js";
import {createPulseSignaling} from "./pulse-signaling.js";
const root=fileURLToPath(new URL("..",import.meta.url));
const port=Number(process.env.PORT||8787),host=process.env.HOST||"127.0.0.1";
const signal=createSignaling({allowedOrigins:(process.env.ALLOWED_ORIGINS||"").split(",").filter(Boolean)});
const adaptive=createAdaptiveSignaling({allowedOrigins:(process.env.ALLOWED_ORIGINS||"").split(",").filter(Boolean)});
const pulse=createPulseSignaling({allowedOrigins:(process.env.ALLOWED_ORIGINS||"").split(",").filter(Boolean)});
const ext={"html":"text/html; charset=utf-8","js":"text/javascript; charset=utf-8","css":"text/css; charset=utf-8"};
const server=http.createServer(async(req,res)=>{
 try{
  if(await pulse.api(req,res)||await adaptive.api(req,res)||await signal.api(req,res))return;
  const path=new URL(req.url,"http://localhost").pathname;
  if(req.method!=="GET"){res.writeHead(405);res.end();return;}
  if(path==="/health"){res.writeHead(200,{"content-type":"application/json","cache-control":"no-store"});res.end(JSON.stringify({ok:true}));return;}
  const file=path==="/"?"examples/arena/index.html":path.slice(1);
  if(!/^(src|examples\/(?:arena|connectivity|pulse))\/[a-zA-Z0-9_.-]+\.(html|js|css)$/.test(file)){res.writeHead(404);res.end("Not found");return;}
  const data=await readFile(root+file);
  res.writeHead(200,{"content-type":ext[file.split(".").pop()],"cache-control":"no-store","x-content-type-options":"nosniff","referrer-policy":"no-referrer","content-security-policy":"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self' https: http://localhost:* http://127.0.0.1:* ws://localhost:* ws://127.0.0.1:*; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"});res.end(data);
 }catch(e){if(!res.headersSent)res.writeHead(404);res.end("Not found");}
});
pulse.attachSocket(server);
server.requestTimeout=30000;server.headersTimeout=10000;server.maxHeadersCount=40;server.maxConnections=512;
server.listen(port,host,()=>console.log("LudoMesh local dev server",server.address()));
function stop(){pulse.close();adaptive.close();signal.close();server.close();server.closeAllConnections();}process.on("SIGTERM",stop);process.on("SIGINT",stop);
