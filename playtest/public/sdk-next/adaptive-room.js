import {PeerLink} from "./peer.js";
import {Room} from "./room.js";
import {bytes,b64,id,parse,code,unb64,validId,hmac,encrypt,decrypt,timeout} from "./util.js";
const PREFIX="ZDR2.";
export function createAdaptiveInvite(capacity=2,{attempts=2}={}){
 if(!Number.isInteger(capacity)||capacity<2||capacity>16||!Number.isInteger(attempts)||attempts<1||attempts>3)throw Error("capacity 2–16; attempts 1–3");
 return code(PREFIX,{room:id(),secret:b64(bytes(32)),capacity,attempts});
}
function inviteData(value){const d=parse(PREFIX,value,512),secret=unb64(d.secret,32);
 if(!validId(d.room)||secret.length!==32||!Number.isInteger(d.capacity)||d.capacity<2||d.capacity>16||!Number.isInteger(d.attempts)||d.attempts<1||d.attempts>3)throw Error("invalid adaptive room invitation");
 return {...d,secret}
}
function baseUrl(input){const u=new URL(input);if(u.username||u.password||u.search||u.hash||!(u.protocol==="https:"||(u.protocol==="http:"&&["localhost","127.0.0.1","[::1]"].includes(u.hostname))))throw Error("signaling requires HTTPS");return u.toString().replace(/\/$/,"")}
const wireAAD=(room,i,stage,from,to)=>"LM/adaptive/2/"+room+"/"+i+"/"+stage+"/"+from+"/"+to;
const initiates=(from,to,a)=>a%2===0?from<to:from>to;
const token=()=>b64(bytes(32));
class RetryError extends Error{constructor(stage){super("attempt aborted by participant");this.stage=stage}}
export class DirectConnectionError extends Error{constructor(message,diagnostics){super(message);this.name="DirectConnectionError";this.diagnostics=diagnostics}}
class SignalClient{
 constructor(base,d,owner,auth,deadline,signal,emit){Object.assign(this,{base,d,owner,auth,deadline,signal,emit,member:token(),requests:0,cleanupRequests:0})}
 async call(stage,body={},cleanup=false){
  let failures=0;while((Date.now()<this.deadline&&!this.signal?.aborted)||cleanup){
   const ac=new AbortController(),abort=()=>ac.abort();if(!cleanup)this.signal?.addEventListener("abort",abort,{once:true});
   const delay=cleanup?1800:Math.min(30000,this.deadline-Date.now()),timer=setTimeout(abort,Math.max(1,delay));
   if(cleanup)this.cleanupRequests++;else this.requests++;
   this.emit({event:"signal-request",stage,attempt:body.attempt??null,request:this.requests,cleanup});
   try{
    const r=await fetch(this.base+"/v2/rooms/"+this.d.room+"/"+stage,{method:"POST",headers:{"content-type":"application/json",authorization:"Bearer "+this.auth},body:JSON.stringify({peerId:this.owner,memberToken:this.member,...body}),signal:ac.signal,cache:"no-store",credentials:"omit",redirect:"error",referrerPolicy:"no-referrer"});
    const data=await r.json();this.emit({event:"signal-response",stage,attempt:body.attempt??null,status:r.status});
    if(r.status===202&&!cleanup){failures=0;continue}
    if(!r.ok){const e=Error("signaling HTTP "+r.status);e.permanent=r.status!==429&&r.status<500;throw e}
    return data;
   }catch(e){if(cleanup||this.signal?.aborted||e.permanent||++failures>2||Date.now()>=this.deadline)throw e;await new Promise(r=>setTimeout(r,Math.min(800,100*2**failures)))}
   finally{clearTimeout(timer);if(!cleanup)this.signal?.removeEventListener("abort",abort)}
  }
  throw Error("setup deadline or cancellation");
 }
}
const bounds=(v,lo,hi,fallback)=>Number.isFinite(v)?Math.max(lo,Math.min(hi,v)):fallback;
export async function connectAdaptiveRoom(invite,{signalingUrl=globalThis.location?.origin,profiles=[{}],setupTimeout=180000,signal,onDiagnostic=()=>{},rtcFactory=null,iceServers=[]}={}){
 const d=inviteData(invite),base=baseUrl(signalingUrl),owner=id();if(!Array.isArray(profiles)||profiles.length<1||profiles.length>3)throw Error("profiles must contain 1–3 attempts");
 if(!Number.isFinite(setupTimeout)||setupTimeout<1000||setupTimeout>180000)throw Error("invalid setup timeout");
 const events=[],rounds=[];let roster=null,room=null,success=false,stage="join";
 const emit=(e)=>{const data={ms:Math.round(performance.now()-started),...e};if(events.length<256)events.push(data);try{onDiagnostic(data)}catch{}};
 const started=performance.now(),deadline=Date.now()+setupTimeout,auth=await hmac(d.secret,"LM/adaptive-auth/2/"+d.room);
 const client=new SignalClient(base,d,owner,auth,deadline,signal,emit);
 const report=()=>({protocol:2,capacity:d.capacity,attemptBudget:d.attempts,setupRequests:client.requests,cleanupRequests:client.cleanupRequests,elapsedMs:Math.round(performance.now()-started),success,events:structuredClone(events),attempts:structuredClone(rounds)});
 const abortRoom=()=>room?.close();signal?.addEventListener("abort",abortRoom,{once:true});
 try{
  const joined=await client.call("join",{capacity:d.capacity,attempts:d.attempts});roster=joined.roster;
  if(!Array.isArray(roster)||roster.length!==d.capacity||joined.attempts!==d.attempts||!roster.includes(owner)||new Set(roster).size!==roster.length||roster.some((x,i)=>!validId(x)||(i>0&&roster[i-1]>=x)))throw Error("invalid roster");
  emit({event:"roster-sealed",size:roster.length,seat:roster.indexOf(owner)+1});
  for(let a=0;a<d.attempts;a++){
   if(signal?.aborted)throw Error("setup cancelled");const p=profiles[Math.min(a,profiles.length-1)]||{};
   const config={iceServers:p.iceServers??iceServers,gatherTimeout:bounds(p.gatherTimeout,1000,30000,10000),connectionTimeout:bounds(p.connectionTimeout,1000,60000,a?25000:15000),rtcFactory:p.rtcFactory??rtcFactory};
   room=new Room(d.room,d.secret,owner,roster,{repairEnabled:false});const startRound=performance.now(),remotes=roster.filter(x=>x!==owner);
   const outgoing=remotes.filter(x=>initiates(owner,x,a)),incoming=remotes.filter(x=>initiates(x,owner,a));
   let ok=false,reason=null;emit({event:"attempt-start",attempt:a,roleRotation:a%2,stunEntries:config.iceServers.length});
   try{
    stage="create";for(const peer of remotes){const link=new PeerLink({...config,initiator:initiates(owner,peer,a)});room._add(peer,link)}
    stage="offer";const offers=await Promise.all(outgoing.map(async to=>({to,sealed:await encrypt(d.secret,wireAAD(d.room,a,"offer",owner,to),await room.link(to).offer())})));
    const gotOffers=await client.call("offer",{attempt:a,messages:offers});if(gotOffers.aborted)throw new RetryError(stage);
    const check=(msg,expected)=>{if(!Array.isArray(msg)||msg.length!==expected.length||msg.some((m,i)=>m.from!==expected[i]))throw Error("invalid signal routing")};check(gotOffers.messages,incoming);
    stage="answer";const answers=await Promise.all(gotOffers.messages.map(async m=>({to:m.from,sealed:await encrypt(d.secret,wireAAD(d.room,a,"answer",owner,m.from),await room.link(m.from).answer(await decrypt(d.secret,wireAAD(d.room,a,"offer",m.from,owner),m.sealed)))})));
    const gotAnswers=await client.call("answer",{attempt:a,messages:answers});if(gotAnswers.aborted)throw new RetryError(stage);check(gotAnswers.messages,outgoing);
    await Promise.all(gotAnswers.messages.map(async m=>room.link(m.from).accept(await decrypt(d.secret,wireAAD(d.room,a,"answer",m.from,owner),m.sealed))));
    stage="ice";await Promise.all(remotes.map(x=>room.link(x).waitConnected(Math.max(1000,Math.min(config.connectionTimeout,deadline-Date.now())))));
    ok=room.ready;
   }catch(e){reason=e instanceof RetryError?"PARTICIPANT_ABORT":signal?.aborted?"CANCELLED":stage==="ice"?"DIRECT_ICE_FAILED":stage==="create"?"PEER_CREATE_FAILED":"NEGOTIATION_FAILED";emit({event:"attempt-local-failure",attempt:a,stage,reason})}
   const pairs=(await Promise.all(remotes.map(async peer=>{const link=room.link(peer);if(!link)return null;const seat=roster.indexOf(peer)+1;try{const diag=await timeout(link.diagnostics(),1500,"diagnostics deadline");return {seat,...diag}}catch{return {seat,classification:"DIAGNOSTICS_UNAVAILABLE"}}}))).filter(Boolean);
   const summary={attempt:a,ok,reason,stage,elapsedMs:Math.round(performance.now()-startRound),pairs};rounds.push(summary);emit({event:"attempt-diagnostics",...summary});
   if(signal?.aborted)throw Error("setup cancelled");
   stage="verify";const verified=await client.call("verify",{attempt:a,ok});
   if(typeof verified.allReady!=="boolean"||typeof verified.retry!=="boolean"||verified.attempt!==a)throw Error("invalid verify barrier");
   if(verified.allReady&&ok&&room.ready){success=true;room._activateRepair();room.signalingRequests=client.requests;Object.defineProperty(room,"connectionDiagnostics",{value:report(),enumerable:true});emit({event:"connected",attempt:a,setupRequests:client.requests});return room}
   room.close();room=null;if(!verified.retry)throw Error("direct connection attempt budget exhausted");
   emit({event:"attempt-retry",attempt:a+1});
  }
  throw Error("direct connection not established");
 }catch(e){room?.close();try{await client.call("leave",{},true)}catch{}emit({event:"failed",stage,reason:signal?.aborted?"CANCELLED":"DIRECT_SETUP_FAILED"});throw new DirectConnectionError("LudoMesh could not establish all required direct paths",report())}
 finally{signal?.removeEventListener("abort",abortRoom)}
}
