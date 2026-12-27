import {createAdaptiveSignaling} from "./adaptive-signaling.js";
import http from "node:http";
import {timingSafeEqual} from "node:crypto";
const ID=/^[A-Za-z0-9_-]{22}$/, TOKEN=/^[A-Za-z0-9_-]{43}$/;
const equal=(a,b)=>typeof a==="string"&&typeof b==="string"&&a.length===b.length&&timingSafeEqual(Buffer.from(a),Buffer.from(b));
class HTTPError extends Error{constructor(status,msg){super(msg);this.status=status;}}
const fail=(status,msg)=>{throw new HTTPError(status,msg)};
function json(res,status,data){if(res.destroyed||res.writableEnded)return;res.writeHead(status,{"content-type":"application/json; charset=utf-8","cache-control":"no-store","x-content-type-options":"nosniff"});res.end(JSON.stringify(data));}
async function body(req,max=500000){const chunks=[];let size=0;for await(const x of req){size+=x.length;if(size>max)fail(413,"request too large");chunks.push(x);}try{return JSON.parse(Buffer.concat(chunks).toString("utf8"));}catch{fail(400,"invalid JSON");}}
function pause(room,res,ms){return new Promise(resolve=>{let timer;const done=()=>{clearTimeout(timer);room.waiters.delete(done);res.off("close",done);resolve();};room.waiters.add(done);res.once("close",done);timer=setTimeout(done,ms);});}
function wake(room){for(const f of [...room.waiters])f();}
export function createSignaling({ttlMs=180000,waitMs=20000,maxRooms=64,maxPending=256,maxMembers=16,maxRoomBytes=3145728,maxTotalBytes=33554432,allowedOrigins=[],rateLimit=160}={}){
 const rooms=new Map(),ipRate=new Map();let pending=0,requests=0,expired=0;
 const stopRoom=r=>{wake(r);};const cleanup=()=>{let now=Date.now();for(const [k,r] of rooms)if(r.expires<=now){rooms.delete(k);expired++;stopRoom(r);}for(const [ip,x] of ipRate)if(x.until<=now)ipRate.delete(ip);};
 const interval=setInterval(cleanup,1000);interval.unref();
 async function api(req,res){
  let url;try{url=new URL(req.url,"http://localhost");}catch{json(res,400,{error:"invalid URL"});return true;}const match=/^\/v1\/rooms\/([A-Za-z0-9_-]{22})\/(join|offer|answer|leave)$/.exec(url.pathname);if(!match)return false;
  requests++;
  try{
   const origin=req.headers.origin;const selfHost=req.headers.host;const ownOrigin=origin===("http://"+selfHost)||origin===("https://"+selfHost);
   if(origin&&!ownOrigin&&!allowedOrigins.includes(origin))fail(403,"origin not allowed");
   if(origin){res.setHeader("access-control-allow-origin",origin);res.setHeader("vary","Origin");}
   if(req.method==="OPTIONS"){res.writeHead(204,{"access-control-allow-methods":"POST, OPTIONS","access-control-allow-headers":"Content-Type, Authorization","access-control-max-age":"600"});res.end();return true;}
   if(req.method!=="POST")fail(405,"method not allowed");
   cleanup();const remote=req.socket.remoteAddress||"unknown",now=Date.now();let rate=ipRate.get(remote);
   if(!rate){if(ipRate.size>=4096)fail(429,"rate table full");rate={count:0,until:now+10000};ipRate.set(remote,rate);}if(++rate.count>rateLimit)fail(429,"rate limit");
   const [_,roomId,stage]=match;const auth=req.headers.authorization?.replace(/^Bearer /,"");
   if(!TOKEN.test(auth||""))fail(401,"invalid room credential");
   const b=await body(req);if(!b||!ID.test(b.peerId||"")||!TOKEN.test(b.memberToken||""))fail(400,"invalid member");
   let r=rooms.get(roomId);
   if(!r){if(stage!=="join")fail(404,"room expired");if(!Number.isInteger(b.capacity)||b.capacity<2||b.capacity>maxMembers)fail(400,"invalid capacity");if(rooms.size>=maxRooms)fail(503,"room limit");r={auth,capacity:b.capacity,players:new Map(),sealed:null,offer:new Map(),answer:new Map(),waiters:new Set(),expires:now+ttlMs,bytes:0};rooms.set(roomId,r);}
   if(!equal(r.auth,auth))fail(403,"room credential mismatch");
   const own=r.players.get(b.peerId);
   if(stage==="join"){
    if(b.capacity!==r.capacity)fail(409,"capacity mismatch");
    if(own&&!equal(own,b.memberToken))fail(403,"member token mismatch");
    if(!own){if(r.sealed||r.players.size>=r.capacity)fail(409,"room full");r.players.set(b.peerId,b.memberToken);}
    if(!r.sealed&&r.players.size===r.capacity){r.sealed=[...r.players.keys()].sort();wake(r);}
   }else{
    if(!own||!equal(own,b.memberToken))fail(403,"member token mismatch");
    if(stage==="leave"){if(!r.sealed)r.players.delete(b.peerId);wake(r);json(res,200,{left:!r.sealed});return true;}
    if(!r.sealed)fail(409,"roster not sealed");if(stage==="answer"&&r.offer.size!==r.capacity)fail(409,"offers not complete");
    const list=stage==="offer"?r.offer:r.answer;const targets=r.sealed.filter(x=>stage==="offer"?x>b.peerId:x<b.peerId);
    if(!Array.isArray(b.messages)||b.messages.length!==targets.length)fail(400,"incorrect message count");
    const normalized=b.messages.map(m=>{if(!m||typeof m.to!=="string"||typeof m.sealed!=="string"||m.sealed.length>48000||!/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(m.sealed))fail(400,"invalid signal");return {to:m.to,sealed:m.sealed}}).sort((a,b)=>a.to<b.to?-1:a.to>b.to?1:0);
    if(normalized.some((m,i)=>m.to!==targets[i]))fail(400,"incorrect recipients");
    const data=JSON.stringify(normalized);
    if(list.has(b.peerId)&&JSON.stringify(list.get(b.peerId))!==data)fail(409,"stage already submitted");
    if(!list.has(b.peerId)){if(r.bytes+Buffer.byteLength(data)>maxRoomBytes)fail(413,"room data limit");if([...rooms.values()].reduce((a,x)=>a+x.bytes,0)+Buffer.byteLength(data)>maxTotalBytes)fail(503,"signaling memory budget");r.bytes+=Buffer.byteLength(data);list.set(b.peerId,normalized);wake(r);}
   }
   const done=()=>stage==="join"?!!r.sealed:r[stage].size===r.capacity;
   const deadline=Math.min(Date.now()+waitMs,r.expires);
   if(!done()){
    if(pending>=maxPending)fail(503,"pending request limit");pending++;
    try{while(!res.destroyed&&!done()&&Date.now()<deadline&&rooms.get(roomId)===r)await pause(r,res,Math.max(1,deadline-Date.now()));}finally{pending--;}
   }
   if(rooms.get(roomId)!==r||Date.now()>=r.expires)fail(410,"room expired");
   if(!done()){json(res,202,{pending:true});return true;}
   if(stage==="join")json(res,200,{roster:r.sealed});
   else{
    const messages=[];for(const [from,all] of r[stage])for(const m of all)if(m.to===b.peerId)messages.push({from,sealed:m.sealed});
    messages.sort((a,b)=>a.from<b.from?-1:a.from>b.from?1:0);
    json(res,200,{messages});
   }
  }catch(err){json(res,err.status||500,{error:err.status?err.message:"internal signaling error"});}
  return true;
 }
 return {api,stats:()=>({rooms:rooms.size,pending,requests,expired,storedBytes:[...rooms.values()].reduce((a,r)=>a+r.bytes,0)}),close:()=>{clearInterval(interval);for(const r of rooms.values())stopRoom(r);rooms.clear();}};
}
export function createSignalingServer(options={}){const s=createSignaling(options),adaptive=createAdaptiveSignaling(options);const server=http.createServer(async(req,res)=>{try{if(!await adaptive.api(req,res)&&!await s.api(req,res))json(res,404,{error:"not found"});}catch{json(res,500,{error:"internal error"});}});server.requestTimeout=30000;server.headersTimeout=10000;server.maxHeadersCount=40;server.maxConnections=512;server.on("close",()=>{s.close();adaptive.close()});return {server,stats:s.stats,adaptiveStats:adaptive.stats};}
