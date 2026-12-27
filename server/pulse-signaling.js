import http from "node:http";
import {createRequire} from "node:module";
import {PulseCoordinator,PULSE_ROUTE} from "../src/pulse-coordinator.js";
import {ROOM_TOKEN} from "../src/adaptive-coordinator.js";
import {PULSE_SOCKET_ROUTE,bindPulseSocket} from "./pulse-wire.js";
const require=createRequire(import.meta.url);
const json=(res,status,value,origin)=>{if(res.writableEnded||res.destroyed)return;const headers={"content-type":"application/json; charset=utf-8","cache-control":"no-store","x-content-type-options":"nosniff"};if(origin){headers["access-control-allow-origin"]=origin;headers.vary="Origin"}res.writeHead(status,headers);res.end(JSON.stringify(value))};
async function readBody(req,max=500000){const chunks=[];let bytes=0;for await(const x of req){bytes+=x.length;if(bytes>max){const e=Error("body too large");e.status=413;throw e}chunks.push(x)}try{return JSON.parse(Buffer.concat(chunks).toString("utf8"))}catch{const e=Error("invalid JSON");e.status=400;throw e}}
const err=(status,message)=>{throw Object.assign(Error(message),{status})};
const pause=(r,signal,ms)=>new Promise(resolve=>{let timer;const done=()=>{clearTimeout(timer);r.waiters.delete(done);signal?.removeEventListener("abort",done);resolve()};r.waiters.add(done);signal?.addEventListener("abort",done,{once:true});timer=setTimeout(done,ms);if(signal?.aborted)done()});
const wake=r=>{for(const f of [...r.waiters])f()};
export function createPulseSignaling({ttlMs=180000,waitMs=12000,maxRooms=64,maxPending=256,rateLimit=512,allowedOrigins=[]}={}){
 const rooms=new Map(),ips=new Map(),sockets=new Set();let pending=0,requests=0,httpRequests=0,upgrades=0,socketFrames=0,wss=null;
 function cleanup(){const now=Date.now();for(const [key,r] of rooms)if(r.core.state?.expires<=now){rooms.delete(key);wake(r)}for(const [ip,value] of ips)if(value.until<=now)ips.delete(ip)}
 const timer=setInterval(cleanup,1000);timer.unref();
 function allowOrigin(req){const origin=req.headers.origin;return !origin||origin==="http://"+req.headers.host||origin==="https://"+req.headers.host||allowedOrigins.includes(origin)}
 function rate(ip){cleanup();let r=ips.get(ip);if(!r){if(ips.size>=4096)err(429,"rate table full");r={until:Date.now()+10000,count:0};ips.set(ip,r)}if(++r.count>rateLimit)err(429,"rate limit")}
 async function dispatch(roomId,stage,auth,body,signal,ip){
  requests++;rate(ip);if(!ROOM_TOKEN.test(auth||""))err(401,"invalid room credential");
  let r=rooms.get(roomId);if(!r){if(stage!=="join")err(404,"room not found");if(rooms.size>=maxRooms)err(503,"room limit");r={core:new PulseCoordinator({ttlMs}),waiters:new Set()}}
  let value=r.core.apply(stage,auth,body);if(!rooms.has(roomId))rooms.set(roomId,r);wake(r);
  if(value===null){if(pending>=maxPending)err(429,"pending limit");pending++;
   try{const end=Math.min(Date.now()+waitMs,r.core.state.expires);while(value===null&&!signal?.aborted&&Date.now()<end){await pause(r,signal,Math.max(1,end-Date.now()));value=r.core.result(stage,body)}}finally{pending--}}
  if(rooms.get(roomId)!==r)err(410,"room expired");return {status:value===null?202:200,data:value??{pending:true}}
 }
 async function api(req,res){const m=PULSE_ROUTE.exec(new URL(req.url,"http://localhost").pathname);if(!m)return false;httpRequests++;const allow=allowOrigin(req)?req.headers.origin:null;const ac=new AbortController();res.once("close",()=>ac.abort());
  try{if(!allowOrigin(req))err(403,"origin not allowed");
   if(req.method==="OPTIONS"){res.writeHead(204,{"access-control-allow-origin":allow||"*","access-control-allow-methods":"POST, OPTIONS","access-control-allow-headers":"Content-Type, Authorization","access-control-max-age":"600","vary":"Origin"});res.end();return true}
   if(req.method!=="POST")err(405,"method not allowed");
   const reply=await dispatch(m[1],m[2],req.headers.authorization?.replace(/^Bearer /,""),await readBody(req),ac.signal,req.socket.remoteAddress||"unknown");json(res,reply.status,reply.data,allow)
  }catch(e){json(res,e.status||500,{error:e.status?e.message:"internal signaling error"},allow)}return true
 }
 function attachSocket(server){
  try{const {WebSocketServer}=require("ws");wss=new WebSocketServer({noServer:true,maxPayload:500000,perMessageDeflate:false})}catch{return false}
  server.on("upgrade",(req,net,head)=>{
   const m=PULSE_SOCKET_ROUTE.exec(new URL(req.url,"http://localhost").pathname);if(!m){net.destroy();return}
   const ip=req.socket.remoteAddress||"unknown";
   try{if(!allowOrigin(req))err(403,"origin not allowed");if(sockets.size>=maxRooms*16)err(429,"socket limit");rate(ip);
    wss.handleUpgrade(req,net,head,socket=>{upgrades++;sockets.add(socket);bindPulseSocket(socket,(stage,auth,body,signal)=>{socketFrames++;return dispatch(m[1],stage,auth,body,signal,ip)},()=>sockets.delete(socket))})
   }catch{net.write("HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n");net.destroy()}
  });return true
 }
 return {api,attachSocket,stats:()=>({rooms:rooms.size,requests,httpRequests,upgrades,socketFrames,activeSockets:sockets.size,pending,bytes:[...rooms.values()].reduce((sum,r)=>sum+(r.core.state?.bytes||0),0)}),close(){clearInterval(timer);for(const s of sockets)try{s.close(1000)}catch{};sockets.clear();wss?.close();for(const r of rooms.values())wake(r);rooms.clear()}}
}
export function createPulseSignalingServer(options={}){const s=createPulseSignaling(options);const server=http.createServer(async(req,res)=>{try{if(!await s.api(req,res))json(res,404,{error:"not found"})}catch{json(res,500,{error:"internal error"})}});s.attachSocket(server);server.requestTimeout=30000;server.headersTimeout=10000;server.maxConnections=512;server.on("close",()=>s.close());return {server,stats:s.stats}}
