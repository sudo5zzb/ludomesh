import {PeerLink} from "./peer.js";
import {Emitter,b64,bytes,id,validId,code,parse,unb64,hmac,encrypt,decrypt,timeout} from "./util.js";
const P="ZDR1.";
export function createRoomInvite(capacity=2){if(!Number.isInteger(capacity)||capacity<2||capacity>16)throw Error("capacity must be 2–16");return code(P,{room:id(),secret:b64(bytes(32)),capacity});}
function parseRoom(invite){const d=parse(P,invite,512);const secret=unb64(d.secret,32);if(!validId(d.room)||secret.length!==32||!Number.isInteger(d.capacity)||d.capacity<2||d.capacity>16)throw Error("invalid room");return {...d,secret};}
function checkedUrl(url){const u=new URL(url);if(u.username||u.password||u.search||u.hash||!(u.protocol==="https:"||(u.protocol==="http:"&&["localhost","127.0.0.1","[::1]"].includes(u.hostname))))throw Error("signaling requires HTTPS except local development");return u.toString().replace(/\/$/,"");}
const signalAAD=(r,from,to,stage)=>"ZD/room/1/"+r+"/"+from+"/"+to+"/"+stage;
class Signaling{
 constructor(base,room,peerId,memberToken,auth,deadline,signal){this.base=base;this.room=room;this.peerId=peerId;this.memberToken=memberToken;this.auth=auth;this.deadline=deadline;this.signal=signal;this.requests=0;}
 async leave(){const ac=new AbortController();const timer=setTimeout(()=>ac.abort(),1500);try{await fetch(this.base+"/v1/rooms/"+this.room+"/leave",{method:"POST",headers:{"content-type":"application/json",authorization:"Bearer "+this.auth},body:JSON.stringify({peerId:this.peerId,memberToken:this.memberToken}),signal:ac.signal,credentials:"omit",redirect:"error"});}catch{}finally{clearTimeout(timer);}}
 async stage(stage,body){
  let failures=0;while(Date.now()<this.deadline&&!this.signal?.aborted){
   this.requests++;const ac=new AbortController();const abort=()=>ac.abort();this.signal?.addEventListener("abort",abort,{once:true});const timer=setTimeout(abort,Math.min(30000,this.deadline-Date.now()));
   try{
    const res=await fetch(this.base+"/v1/rooms/"+this.room+"/"+stage,{method:"POST",headers:{"content-type":"application/json",authorization:"Bearer "+this.auth},body:JSON.stringify({peerId:this.peerId,memberToken:this.memberToken,...body}),signal:ac.signal,cache:"no-store",credentials:"omit",redirect:"error",referrerPolicy:"no-referrer"});
    const data=await res.json();if(res.status===202){failures=0;continue;}if(!res.ok){const e=Error("signaling "+res.status+": "+(data.error||"request failed"));e.permanent=res.status!==429&&res.status<500;throw e;}return data;
   }catch(e){if(this.signal?.aborted||e.permanent||++failures>3||Date.now()>=this.deadline)throw e;await new Promise(r=>setTimeout(r,100*2**(failures-1)));}finally{clearTimeout(timer);this.signal?.removeEventListener("abort",abort);}
  }
  throw Error("room setup timeout or aborted");
 }
}
export class Room extends Emitter{
 #links=new Map();#secret;#closed=false;#room;#repair=new Map();#seen=new Map();#autoTimers=new Map();#generation=new Map();#repairEnabled;
 constructor(room,secret,peerId,roster,{repairEnabled=true}={}){super();this.#repairEnabled=repairEnabled;this.#room=room;this.#secret=secret;this.id=peerId;this.roster=Object.freeze([...roster]);this.signalingRequests=0;}
 get connectedPeers(){return [...this.#links].filter(([,p])=>p.connected).map(([i])=>i);}
 _activateRepair(){this.#repairEnabled=true;}
 get ready(){return !this.#closed&&this.connectedPeers.length===this.roster.length-1;}
 link(peerId){return this.#links.get(peerId);}
 _add(peerId,link){if(this.#closed||this.#links.has(peerId))throw Error("invalid link");this.#links.set(peerId,link);this.#generation.set(peerId,0);
  link.on("message",(data,channel)=>this.emit("message",{from:peerId,data,channel}));
  link.on("state",state=>{this.emit("peerState",{peerId,state});if(state==="connected"){clearTimeout(this.#autoTimers.get(peerId));this.#autoTimers.delete(peerId);}else if(this.#repairEnabled&&["disconnected","failed"].includes(state)&&!this.#autoTimers.has(peerId)){
    const timer=setTimeout(()=>{this.#autoTimers.delete(peerId);if(!link.connected&&this.connectedPeers.some(x=>x!==peerId))this.restartPeer(peerId).catch(error=>this.emit("repairError",{peerId,error}));},1500);this.#autoTimers.set(peerId,timer);}});
  link.on("control",data=>{this.#control(peerId,data).catch(error=>this.emit("repairError",{peerId,error}));});
 }
 // Only the setup controller may replace an uncommitted edge. Once
 // gameplay begins the normal authenticated in-band repair path is used.
 _dropBeforeCommit(peerId){if(this.#repairEnabled||this.#closed)throw Error("committed room edge cannot be replaced");const link=this.#links.get(peerId);if(!link)return;this.#links.delete(peerId);this.#generation.delete(peerId);link.close();}
 send(peerId,data,options){const l=this.#links.get(peerId);if(!l)throw Error("unknown peer");return l.send(data,options);}
 broadcast(data,options){const result={};for(const [id,l] of this.#links)result[id]=l.send(data,options);return result;}
 async stats(){const pairs={};for(const [i,l] of this.#links)pairs[i]=await l.stats();return {id:this.id,ready:this.ready,connectedPeers:this.connectedPeers,signalingRequests:this.signalingRequests,pairs};}
 async #route(to,kind,payload){
  const messageId=id();const envelope={v:1,id:messageId,from:this.id,to,kind,hop:0,sealed:await encrypt(this.#secret,signalAAD(this.#room,this.id,to,"repair/"+kind+"/"+messageId),payload)};
  const wire=JSON.stringify(envelope);let sent=false;
  // Prefer another participant for setup-only repair, so no developer server or broken pair needed.
  for(const [peer,l] of this.#links)if(peer!==to&&l.connected)sent=l.send(wire,{channel:"control"})||sent;
  if(!sent)sent=!!this.#links.get(to)?.send(wire,{channel:"control"});
  if(!sent)throw Error("no direct or participant repair path; exchange new invite manually");
 }
 #remember(k){const now=Date.now();for(const [id,t] of this.#seen)if(t<now-120000)this.#seen.delete(id);if(this.#seen.has(k))return false;this.#seen.set(k,now);if(this.#seen.size>1024)this.#seen.delete(this.#seen.keys().next().value);return true;}
 async #control(peerId,wire){
  if(this.#closed||typeof wire!=="string")return;let m;try{m=JSON.parse(wire)}catch{return;}
  if(m.v!==1||!validId(m.id)||!this.roster.includes(m.from)||!this.roster.includes(m.to)||m.from===m.to||!["offer","answer","request"].includes(m.kind)||![0,1].includes(m.hop)||typeof m.sealed!=="string")return;
  if(m.hop===0&&m.from!==peerId)return;
  if(m.to!==this.id){if(m.hop!==0||!this.#remember("relay/"+m.id))return;this.#links.get(m.to)?.send(JSON.stringify({...m,hop:1}),{channel:"control"});return;}
  if(!this.#remember("dest/"+m.id))return;
  const payload=await decrypt(this.#secret,signalAAD(this.#room,m.from,m.to,"repair/"+m.kind+"/"+m.id),m.sealed);
  const link=this.#links.get(m.from);if(!link)return;
  if(m.kind==="request"&&link.initiator){if(this.#repair.has(m.from))return;this.restartPeer(m.from).catch(error=>this.emit("repairError",{peerId:m.from,error}));return;}
  if(m.kind==="offer"&&!link.initiator){
    const gen=payload.gen;if(!Number.isInteger(gen)||gen<=this.#generation.get(m.from)||gen>this.#generation.get(m.from)+8)return;
    const answer=await link.answer(payload.description);this.#generation.set(m.from,gen);await this.#route(m.from,"answer",{gen,description:answer});this.emit("repaired",{peerId:m.from,generation:gen});return;
  }
  if(m.kind==="answer"&&link.initiator){const pending=this.#repair.get(m.from);if(!pending||pending.gen!==payload.gen)return;await link.accept(payload.description);this.#generation.set(m.from,pending.gen);pending.resolve();this.emit("repaired",{peerId:m.from,generation:pending.gen});}
 }
 async restartPeer(peerId){
  if(this.#closed)throw Error("room closed");const link=this.#links.get(peerId);if(!link)throw Error("unknown peer");
  if(!link.initiator){await this.#route(peerId,"request",{});return {requested:true};}
  if(this.#repair.has(peerId))throw Error("repair already in progress");
  if(!this.connectedPeers.some(x=>x!==peerId)&&!link.connected)throw Error("no participant repair path");
  const gen=this.#generation.get(peerId)+1;this.#generation.set(peerId,gen);
  let resolve,reject;const done=new Promise((a,b)=>{resolve=a;reject=b});done.catch(()=>{});this.#repair.set(peerId,{gen,resolve,reject});
  try{const description=await link.offer({restart:true});await this.#route(peerId,"offer",{gen,description});await timeout(done,15000,"repair response timeout");return {generation:gen};}
  catch(e){await link.rollback().catch(()=>{});throw e;}
  finally{this.#repair.delete(peerId);}
 }
 close(){if(this.#closed)return;this.#closed=true;for(const t of this.#autoTimers.values())clearTimeout(t);for(const p of this.#repair.values())p.reject(Error("room closed"));for(const l of this.#links.values())l.close();this.#links.clear();this.#repair.clear();this.#autoTimers.clear();this.clear();}
}
export async function connectRoom(invite,{signalingUrl=globalThis.location?.origin,iceServers=[],setupTimeout=120000,signal,gatherTimeout=10000,connectionTimeout=20000,rtcFactory=null}={}){
 if(!Number.isFinite(setupTimeout)||setupTimeout<1000||setupTimeout>180000)throw Error("setup timeout must be 1–180 seconds");
 const d=parseRoom(invite);const base=checkedUrl(signalingUrl);const peerId=id(),token=b64(bytes(32));const auth=await hmac(d.secret,"ZD/signal-auth/"+d.room);const request=new Signaling(base,d.room,peerId,token,auth,Date.now()+setupTimeout,signal);
 let room;const abortRoom=()=>room?.close();signal?.addEventListener("abort",abortRoom,{once:true});
 try{
  const {roster}=await request.stage("join",{capacity:d.capacity});
  if(!Array.isArray(roster)||roster.length!==d.capacity||!roster.includes(peerId)||new Set(roster).size!==roster.length||roster.some((x,i)=>!validId(x)||(i>0&&roster[i-1]>=x)))throw Error("invalid signaling roster");
  if(signal?.aborted)throw Error("room setup aborted");room=new Room(d.room,d.secret,peerId,roster);
  for(const remote of roster)if(remote!==peerId)room._add(remote,new PeerLink({initiator:peerId<remote,iceServers,gatherTimeout,connectionTimeout,rtcFactory}));
  const offerMessages=await Promise.all(roster.filter(x=>peerId<x).map(async to=>({to,sealed:await encrypt(d.secret,signalAAD(d.room,peerId,to,"offer"),await room.link(to).offer())})));
  const offers=(await request.stage("offer",{messages:offerMessages})).messages;const lower=roster.filter(x=>x<peerId);
  const check=(messages,expect)=>{if(!Array.isArray(messages)||messages.length!==expect.length||messages.some((m,i)=>m.from!==expect[i]))throw Error("invalid signaling messages");};check(offers,lower);
  const answerMessages=await Promise.all(offers.map(async m=>({to:m.from,sealed:await encrypt(d.secret,signalAAD(d.room,peerId,m.from,"answer"),await room.link(m.from).answer(await decrypt(d.secret,signalAAD(d.room,m.from,peerId,"offer"),m.sealed)))})));
  const answers=(await request.stage("answer",{messages:answerMessages})).messages;check(answers,roster.filter(x=>peerId<x));
  await Promise.all(answers.map(async m=>room.link(m.from).accept(await decrypt(d.secret,signalAAD(d.room,m.from,peerId,"answer"),m.sealed))));
  await Promise.all(roster.filter(x=>x!==peerId).map(x=>room.link(x).waitConnected()));
  room.signalingRequests=request.requests;return room;
 }catch(e){room?.close();await request.leave();throw e;}finally{signal?.removeEventListener("abort",abortRoom);}
}
