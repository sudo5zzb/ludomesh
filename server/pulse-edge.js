// Cloudflare DO setup-only mailboxes, optionally one ephemeral websocket.
import {PulseCoordinator,PULSE_ROUTE} from "../src/pulse-coordinator.js";
import {ROOM_TOKEN} from "../src/adaptive-coordinator.js";
import {PULSE_SOCKET_ROUTE,bindPulseSocket} from "./pulse-wire.js";
const json=(status,obj)=>Response.json(obj,{status,headers:{"cache-control":"no-store","x-content-type-options":"nosniff"}});
const MAX=500000,WAIT=12000;
async function read(req){if(Number(req.headers.get("content-length")||0)>MAX||!req.body)return null;const r=req.body.getReader(),parts=[];let n=0;try{for(;;){const {done,value}=await r.read();if(done)break;n+=value.length;if(n>MAX){await r.cancel();return null}parts.push(value)}}finally{r.releaseLock()}const all=new Uint8Array(n);let o=0;for(const p of parts){all.set(p,o);o+=p.length}try{return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(all))}catch{return null}}
export class PulseSignalObject{
 constructor(ctx){this.ctx=ctx;this.waiters=new Set();this.socketClosers=new Set();this.core=new PulseCoordinator();ctx.blockConcurrencyWhile(async()=>{const saved=await ctx.storage.get("pulse-v3");if(saved)this.core=new PulseCoordinator({state:saved})})}
 wake(){for(const f of [...this.waiters])f()}
 wait(ms,signal){return new Promise(resolve=>{let timer;const f=()=>{clearTimeout(timer);this.waiters.delete(f);signal?.removeEventListener("abort",f);resolve()};this.waiters.add(f);signal?.addEventListener("abort",f,{once:true});timer=setTimeout(f,ms);if(signal?.aborted)f()})}
 async alarm(){this.core=new PulseCoordinator();this.wake();for(const close of [...this.socketClosers])close();await this.ctx.storage.deleteAll()}
 async dispatch(stage,auth,body,signal){
  try{const fresh=!this.core.state,core=this.core;let value=core.apply(stage,auth,body);
   await this.ctx.storage.put("pulse-v3",structuredClone(core.state));if(fresh)await this.ctx.storage.setAlarm(core.state.expires);this.wake();if(value===null)value=core.result(stage,body);
   if(value===null){if(this.waiters.size>=48)return {status:429,data:{error:"pending limit"}};const end=Math.min(Date.now()+WAIT,core.state.expires);
    while(value===null&&!signal?.aborted&&Date.now()<end&&this.core===core){await this.wait(Math.max(1,end-Date.now()),signal);if(this.core!==core)return {status:410,data:{error:"expired"}};value=core.result(stage,body)}}
   return {status:value===null?202:200,data:value??{pending:true}}
  }catch(e){return {status:e.status||500,data:{error:e.status?e.message:"internal signaling error"}}}
 }
 async fetch(req){
  const url=new URL(req.url),socket=PULSE_SOCKET_ROUTE.exec(url.pathname);
  if(socket){
   if(req.headers.get("upgrade")?.toLowerCase()!=="websocket")return json(426,{error:"websocket required"});
   if(this.socketClosers.size>=24)return json(429,{error:"socket limit"});
   const pair=new WebSocketPair(),client=pair[0],server=pair[1];server.accept();
   let close;close=bindPulseSocket(server,(stage,auth,body,signal)=>this.dispatch(stage,auth,body,signal),()=>this.socketClosers.delete(close));this.socketClosers.add(close);
   return new Response(null,{status:101,webSocket:client});
  }
  const m=PULSE_ROUTE.exec(url.pathname);if(!m||req.method!=="POST")return json(404,{error:"unknown route"});const auth=req.headers.get("authorization")?.replace(/^Bearer /,"");if(!ROOM_TOKEN.test(auth||""))return json(401,{error:"invalid room credential"});const body=await read(req);if(!body)return json(400,{error:"invalid request"});
  const r=await this.dispatch(m[2],auth,body,req.signal);return json(r.status,r.data)
 }
}
export function routePulseEdge(req,env){const u=new URL(req.url),m=PULSE_ROUTE.exec(u.pathname),socket=PULSE_SOCKET_ROUTE.exec(u.pathname);if(!m&&!socket)return null;
 const origin=req.headers.get("origin");if(origin&&origin!==u.origin)return json(403,{error:"origin not allowed"});
 if(socket){if(req.headers.get("upgrade")?.toLowerCase()!=="websocket")return json(426,{error:"websocket required"});return env.PULSE_ROOMS.get(env.PULSE_ROOMS.idFromName(socket[1])).fetch(req)}
 if(req.method!=="POST")return json(405,{error:"POST only"});if(!ROOM_TOKEN.test(req.headers.get("authorization")?.replace(/^Bearer /,"")||""))return json(401,{error:"invalid room credential"});return env.PULSE_ROOMS.get(env.PULSE_ROOMS.idFromName(m[1])).fetch(req)}
