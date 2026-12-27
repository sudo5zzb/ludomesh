import {PulseSignalObject,routePulseEdge} from "../server/pulse-edge.js";
export {PulseSignalObject};
import {AdaptiveSignalObject,routeAdaptiveEdge} from "../server/adaptive-edge.js";
export {AdaptiveSignalObject};
const ID=/^[A-Za-z0-9_-]{22}$/, TOKEN=/^[A-Za-z0-9_-]{43}$/, SEALED=/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;
const route=/^\/v1\/rooms\/([A-Za-z0-9_-]{22})\/(join|offer|answer|leave)$/;
const MAX=500000,TTL=180000,WAIT=22000;
function error(status,message){const e=new Error(message);e.status=status;throw e}
function json(status,obj){return Response.json(obj,{status,headers:{"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}})}
const equal=(a,b)=>{if(typeof a!=="string"||typeof b!=="string"||a.length!==b.length)return false;let n=0;for(let i=0;i<a.length;i++)n|=a.charCodeAt(i)^b.charCodeAt(i);return n===0};
async function read(req){if(Number(req.headers.get("content-length")||0)>MAX)error(413,"body too large");if(!req.body)error(400,"missing body");let reader=req.body.getReader(),chunks=[],size=0;try{for(;;){const {done,value}=await reader.read();if(done)break;size+=value.length;if(size>MAX){await reader.cancel();error(413,"body too large")}chunks.push(value)}}finally{reader.releaseLock()}const all=new Uint8Array(size);let offset=0;for(const c of chunks){all.set(c,offset);offset+=c.length}try{return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(all))}catch{error(400,"invalid JSON")}}
export class RoomSignal {
 constructor(state){this.state=state;this.r=null;this.waiters=new Set();this.requests=0;state.blockConcurrencyWhile(async()=>{this.r=await state.storage.get("room")||null;if(this.r){for(const stage of ["offer","answer"]){this.r[stage]=Object.create(null);for(const peer of this.r.roster||[]){const val=await state.storage.get(stage+":"+peer);if(val)this.r[stage][peer]=val}}}})}
 wake(){for(const f of [...this.waiters])f()}
 wait(ms=WAIT){return new Promise(resolve=>{let timer;const done=()=>{clearTimeout(timer);this.waiters.delete(done);resolve()};this.waiters.add(done);timer=setTimeout(done,ms)})}
 async save(){const {offer,answer,...meta}=this.r;await this.state.storage.put("room",meta)}
 async alarm(){this.r=null;this.wake();await this.state.storage.deleteAll()}
 async fetch(req){try{
 const m=route.exec(new URL(req.url).pathname);if(!m||req.method!=="POST")error(404,"unknown route");
 const stage=m[2],auth=req.headers.get("authorization")?.replace(/^Bearer /,"");
 if(!TOKEN.test(auth||""))error(401,"invalid room credential");
 const b=await read(req);if(!b||!ID.test(b.peerId||"")||!TOKEN.test(b.memberToken||""))error(400,"invalid member");
 const now=Date.now();if(this.r&&this.r.expires<=now)error(410,"expired; create new invitation");
 if(!this.r){if(stage!=="join")error(404,"room not found");if(!Number.isInteger(b.capacity)||b.capacity<2||b.capacity>16)error(400,"invalid capacity");this.r={auth,capacity:b.capacity,players:{},roster:null,offer:Object.create(null),answer:Object.create(null),expires:now+TTL,bytes:0};await this.state.storage.setAlarm(now+TTL)}
 const r=this.r;if(!equal(auth,r.auth))error(403,"room credential mismatch");if(++this.requests>512)error(429,"room request limit");
 const own=r.players[b.peerId];
 if(stage==="join"){if(b.capacity!==r.capacity)error(409,"capacity mismatch");if(own&&!equal(own,b.memberToken))error(403,"member token mismatch");if(!own){if(r.roster||Object.keys(r.players).length>=r.capacity)error(409,"room full");r.players[b.peerId]=b.memberToken}
 if(!r.roster&&Object.keys(r.players).length===r.capacity)r.roster=Object.keys(r.players).sort();await this.save();this.wake();
 }else{if(!own||!equal(own,b.memberToken))error(403,"member token mismatch");if(stage==="leave"){if(!r.roster){delete r.players[b.peerId];await this.save();this.wake()}return json(200,{left:!r.roster})}
 if(!r.roster)error(409,"roster not sealed");if(stage==="answer"&&Object.keys(r.offer).length!==r.capacity)error(409,"offers not complete");
 const targets=r.roster.filter(x=>stage==="offer"?x>b.peerId:x<b.peerId);
 if(!Array.isArray(b.messages)||b.messages.length!==targets.length)error(400,"incorrect message count");
 const messages=b.messages.map(m=>{if(!m||!ID.test(m.to)||typeof m.sealed!=="string"||m.sealed.length>48000||!SEALED.test(m.sealed))error(400,"invalid signal");return {to:m.to,sealed:m.sealed}}).sort((a,b)=>a.to<b.to?-1:a.to>b.to?1:0);
 if(messages.some((m,i)=>m.to!==targets[i]))error(400,"incorrect recipients");
 const data=JSON.stringify(messages);if(r[stage][b.peerId]){if(JSON.stringify(r[stage][b.peerId])!==data)error(409,"stage already submitted")}else{
 if(r.bytes+data.length>3145728)error(413,"room data limit");r.bytes+=data.length;r[stage][b.peerId]=messages;await this.state.storage.put(stage+":"+b.peerId,messages);await this.save();this.wake()}
 }
 const done=()=>stage==="join"?!!r.roster:Object.keys(r[stage]).length===r.capacity;
 if(!done()){if(this.waiters.size>=48)error(429,"too many pending requests");const end=Date.now()+WAIT;while(!done()&&this.r===r&&Date.now()<end&&Date.now()<r.expires){await this.wait(Math.max(1,Math.min(end-Date.now(),r.expires-Date.now())))}}
 if(this.r!==r||Date.now()>=r.expires)error(410,"room expired");if(!done())return json(202,{pending:true});
 if(stage==="join")return json(200,{roster:r.roster});
 const messages=[];for(const [from,list] of Object.entries(r[stage]))for(const x of list)if(x.to===b.peerId)messages.push({from,sealed:x.sealed});messages.sort((a,b)=>a.from<b.from?-1:a.from>b.from?1:0);return json(200,{messages});
 }catch(e){return json(e.status||500,{error:e.status?e.message:"internal signaling error"})}}
}
export default {async fetch(req,env){const u=new URL(req.url);const v3=routePulseEdge(req,env);if(v3)return v3;const v2=routeAdaptiveEdge(req,env);if(v2)return v2;
 if(u.pathname==="/health")return json(200,{service:"ludomesh-signaling",version:"playtest-3",protocols:[1,2,3],gameRelay:false,capacity:16,ttlSeconds:180});
 const m=route.exec(u.pathname);if(m){
 if(req.method!=="POST")return json(405,{error:"POST only"});
 const origin=req.headers.get("origin");if(origin&&origin!==u.origin)return json(403,{error:"origin not allowed"});
 const room=env.ROOMS.get(env.ROOMS.idFromName(m[1]));return room.fetch(req);
 }
 if(u.pathname.startsWith("/v1/"))return json(404,{error:"unknown route"});
 return env.ASSETS.fetch(req);
}};
