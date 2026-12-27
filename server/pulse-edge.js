// Edge adapter for Cloudflare SQLite Durable Objects. Bind PULSE_ROOMS
// to PulseSignalObject in a separate namespace. No calls after verify.
// Use a deployment-specific edge rate limiter before this route in production.
import {PulseCoordinator,PULSE_ROUTE} from "../src/pulse-coordinator.js";
import {ROOM_TOKEN} from "../src/adaptive-coordinator.js";
const json=(status,obj)=>Response.json(obj,{status,headers:{"cache-control":"no-store","x-content-type-options":"nosniff"}});
const MAX=500000,WAIT=12000;
async function read(req){if(Number(req.headers.get("content-length")||0)>MAX)return null;if(!req.body)return null;const r=req.body.getReader(),parts=[];let n=0;try{for(;;){const {done,value}=await r.read();if(done)break;n+=value.length;if(n>MAX){await r.cancel();return null}parts.push(value)}}finally{r.releaseLock()}const all=new Uint8Array(n);let o=0;for(const p of parts){all.set(p,o);o+=p.length}try{return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(all))}catch{return null}}
export class PulseSignalObject{
 constructor(ctx){this.ctx=ctx;this.waiters=new Set();this.core=new PulseCoordinator();ctx.blockConcurrencyWhile(async()=>{const saved=await ctx.storage.get("pulse-v3");if(saved)this.core=new PulseCoordinator({state:saved})})}
 wake(){for(const f of [...this.waiters])f()}
 wait(ms){return new Promise(resolve=>{let timer;const f=()=>{clearTimeout(timer);this.waiters.delete(f);resolve()};this.waiters.add(f);timer=setTimeout(f,ms)})}
 async alarm(){this.core=new PulseCoordinator();this.wake();await this.ctx.storage.deleteAll()}
 async fetch(req){const m=PULSE_ROUTE.exec(new URL(req.url).pathname);if(!m||req.method!=="POST")return json(404,{error:"unknown route"});const auth=req.headers.get("authorization")?.replace(/^Bearer /,"");if(!ROOM_TOKEN.test(auth||""))return json(401,{error:"invalid room credential"});const body=await read(req);if(!body)return json(400,{error:"invalid request"});const stage=m[2];try{
  const fresh=!this.core.state,core=this.core;let result=core.apply(stage,auth,body);
  // Store the one bounded state snapshot before replying; the value stays under 1.1 MB of ciphertext plus metadata.
  await this.ctx.storage.put("pulse-v3",structuredClone(core.state));if(fresh)await this.ctx.storage.setAlarm(core.state.expires);this.wake();if(result===null)result=core.result(stage,body);
  if(result===null){if(this.waiters.size>=48)return json(429,{error:"pending limit"});const end=Math.min(Date.now()+WAIT,core.state.expires);while(result===null&&Date.now()<end&&this.core===core){await this.wait(Math.max(1,end-Date.now()));if(this.core!==core)return json(410,{error:"expired"});result=core.result(stage,body)}}
  return json(result===null?202:200,result??{pending:true})
 }catch(e){return json(e.status||500,{error:e.status?e.message:"internal signaling error"})}}
}
export function routePulseEdge(req,env){const u=new URL(req.url),m=PULSE_ROUTE.exec(u.pathname);if(!m)return null;
 if(req.method!=="POST")return json(405,{error:"POST only"});const origin=req.headers.get("origin");if(origin&&origin!==u.origin)return json(403,{error:"origin not allowed"});if(!ROOM_TOKEN.test(req.headers.get("authorization")?.replace(/^Bearer /,"")||""))return json(401,{error:"invalid room credential"});return env.PULSE_ROOMS.get(env.PULSE_ROOMS.idFromName(m[1])).fetch(req)}
