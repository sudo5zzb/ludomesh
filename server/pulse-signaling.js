import http from "node:http";
import {PulseCoordinator,PULSE_ROUTE} from "../src/pulse-coordinator.js";
import {ROOM_TOKEN} from "../src/adaptive-coordinator.js";
const json=(res,status,value,origin)=>{if(res.writableEnded||res.destroyed)return;const headers={"content-type":"application/json; charset=utf-8","cache-control":"no-store","x-content-type-options":"nosniff"};if(origin){headers["access-control-allow-origin"]=origin;headers.vary="Origin"}res.writeHead(status,headers);res.end(JSON.stringify(value))};
async function readBody(req,max=500000){const chunks=[];let bytes=0;for await(const x of req){bytes+=x.length;if(bytes>max){const e=Error("body too large");e.status=413;throw e}chunks.push(x)}try{return JSON.parse(Buffer.concat(chunks).toString("utf8"))}catch{const e=Error("invalid JSON");e.status=400;throw e}}
const pause=(r,res,ms)=>new Promise(resolve=>{let timer;const done=()=>{clearTimeout(timer);r.waiters.delete(done);res.off("close",done);resolve()};r.waiters.add(done);res.once("close",done);timer=setTimeout(done,ms)});
const wake=r=>{for(const f of [...r.waiters])f()};
export function createPulseSignaling({ttlMs=180000,waitMs=12000,maxRooms=64,maxPending=256,rateLimit=512,allowedOrigins=[]}={}){
 const rooms=new Map(),ips=new Map();let pending=0,requests=0;
 function cleanup(){const now=Date.now();for(const [key,r] of rooms)if(r.core.state?.expires<=now){rooms.delete(key);wake(r)}for(const [ip,value] of ips)if(value.until<=now)ips.delete(ip)}
 const timer=setInterval(cleanup,1000);timer.unref();
 async function api(req,res){const m=PULSE_ROUTE.exec(new URL(req.url,"http://localhost").pathname);if(!m)return false;requests++;const origin=req.headers.origin,self=origin==="http://"+req.headers.host||origin==="https://"+req.headers.host;
 const allow=origin&&(self||allowedOrigins.includes(origin))?origin:null;try{
 if(origin&&!allow){json(res,403,{error:"origin not allowed"});return true}
 if(req.method==="OPTIONS"){res.writeHead(204,{"access-control-allow-origin":allow||"*","access-control-allow-methods":"POST, OPTIONS","access-control-allow-headers":"Content-Type, Authorization","access-control-max-age":"600","vary":"Origin"});res.end();return true}
 if(req.method!=="POST"){json(res,405,{error:"method not allowed"},allow);return true}
 cleanup();const ip=req.socket.remoteAddress||"unknown";let rate=ips.get(ip);if(!rate){if(ips.size>=4096){json(res,429,{error:"rate table full"},allow);return true}rate={until:Date.now()+10000,count:0};ips.set(ip,rate)}if(++rate.count>rateLimit){json(res,429,{error:"rate limit"},allow);return true}
 const auth=req.headers.authorization?.replace(/^Bearer /,"");if(!ROOM_TOKEN.test(auth||"")){json(res,401,{error:"invalid room credential"},allow);return true}
 const body=await readBody(req),roomId=m[1],stage=m[2];let r=rooms.get(roomId);if(!r){if(stage!=="join"){json(res,404,{error:"room not found"},allow);return true}if(rooms.size>=maxRooms){json(res,503,{error:"room limit"},allow);return true}r={core:new PulseCoordinator({ttlMs}),waiters:new Set()}}
 let value=r.core.apply(stage,auth,body);if(!rooms.has(roomId))rooms.set(roomId,r);wake(r);
 if(value===null){if(pending>=maxPending){json(res,429,{error:"pending request limit"},allow);return true}
 pending++;try{const end=Math.min(Date.now()+waitMs,r.core.state.expires);while(value===null&&!res.destroyed&&Date.now()<end){await pause(r,res,Math.max(1,end-Date.now()));value=r.core.result(stage,body)}}finally{pending--}}
 if(rooms.get(roomId)!==r){json(res,410,{error:"room expired"},allow);return true}
 json(res,value===null?202:200,value??{pending:true},allow)
 }catch(e){json(res,e.status||500,{error:e.status?e.message:"internal signaling error"},allow)}return true}
 return {api,stats:()=>({rooms:rooms.size,requests,pending,bytes:[...rooms.values()].reduce((sum,r)=>sum+(r.core.state?.bytes||0),0)}),close(){clearInterval(timer);for(const r of rooms.values())wake(r);rooms.clear()}}
}
export function createPulseSignalingServer(options={}){const s=createPulseSignaling(options);const server=http.createServer(async(req,res)=>{try{if(!await s.api(req,res))json(res,404,{error:"not found"})}catch{json(res,500,{error:"internal error"})}});server.requestTimeout=30000;server.headersTimeout=10000;server.maxConnections=512;server.on("close",()=>s.close());return {server,stats:s.stats}}
