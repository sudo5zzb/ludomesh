// Pulse: asynchronous, incremental ICE + direct bidirectional proof before
// committing the room. The coordinator sees only bounded encrypted setup mail.
import {PeerLink} from "./peer.js";
import {Room} from "./room.js";
import {PulseSetupSocket} from "./pulse-socket.js";
import {candidateShape,summarizeSdp} from "./ice-diagnostics.js";
import {b64,bytes,code,parse,unb64,id,validId,hmac,encrypt,decrypt,timeout} from "./util.js";
const PREFIX="ZDR3.",sleep=ms=>new Promise(r=>setTimeout(r,ms));
const bounds=(x,lo,hi,def)=>Number.isFinite(x)?Math.min(hi,Math.max(lo,x)):def;
export function createPulseInvite(capacity=2,{attempts=2}={}){if(!Number.isInteger(capacity)||capacity<2||capacity>16||!Number.isInteger(attempts)||attempts<1||attempts>3)throw Error("capacity 2–16; attempts 1–3");return code(PREFIX,{room:id(),secret:b64(bytes(32)),capacity,attempts})}
function parseInvite(invite){const d=parse(PREFIX,invite,512),secret=unb64(d.secret,32);if(!validId(d.room)||secret.length!==32||!Number.isInteger(d.capacity)||d.capacity<2||d.capacity>16||!Number.isInteger(d.attempts)||d.attempts<1||d.attempts>3)throw Error("invalid pulse invitation");return {...d,secret}}
function baseUrl(input){const u=new URL(input);if(u.username||u.password||u.search||u.hash||!(u.protocol==="https:"||(u.protocol==="http:"&&["localhost","127.0.0.1","[::1]"].includes(u.hostname))))throw Error("signaling requires HTTPS except localhost");return u.toString().replace(/\/$/,"")}
const aad=(room,a,from,to,seq)=>"LM/pulse/3/"+room+"/"+a+"/"+from+"/"+to+"/"+seq;
const initiates=(a,b,r)=>r%2===0?a<b:a>b;
function directDesc(d,type){if(d?.type!==type||typeof d.sdp!=="string"||d.sdp.length>32768||Object.keys(summarizeSdp(d.sdp)).some(k=>k.startsWith("relay/")))throw Error("invalid direct-only description");return {type,sdp:d.sdp}}
const candidateKey=x=>String(x||"").replace(/^a=/,"").trim();
class Client{
 constructor(base,d,owner,auth,signal,deadline,emit,transport){Object.assign(this,{base,d,owner,auth,signal,deadline,emit,member:b64(bytes(32)),requests:0,cleanupRequests:0,sentBytes:0,receivedBytes:0,httpRequests:0});if(transport==="socket"&&globalThis.WebSocket){const u=new URL(base+"/v3/rooms/"+d.room+"/socket");u.protocol=u.protocol==="https:"?"wss:":"ws:";this.socket=new PulseSetupSocket(u.toString(),auth)}}
 close(){this.socket?.close()}
 async call(stage,body={},cleanup=false){
  const wire=JSON.stringify({peerId:this.owner,memberToken:this.member,...body});let fail=0;
  while(cleanup||Date.now()<this.deadline&&!this.signal?.aborted){
   const ac=new AbortController(),abort=()=>ac.abort(),timer=setTimeout(abort,cleanup?1500:Math.max(1,Math.min(20000,this.deadline-Date.now())));
   if(!cleanup){this.signal?.addEventListener("abort",abort,{once:true});if(this.signal?.aborted)abort()}
   cleanup?this.cleanupRequests++:this.requests++;this.sentBytes+=wire.length;this.emit({event:"signal-request",stage,attempt:body.attempt??null,request:this.requests,cleanup});
   try{
    let status,data;
    if(this.socket&&!this.socket.disabled){
     try{const r=await this.socket.call(stage,JSON.parse(wire),ac.signal);status=r.status;data=r.data;this.receivedBytes+=JSON.stringify(data).length}
     catch(e){this.socket.close();this.emit({event:"setup-transport-fallback",reason:"SOCKET_FAILED"});throw e}
    }else{this.httpRequests++;
     const res=await fetch(this.base+"/v3/rooms/"+this.d.room+"/"+stage,{method:"POST",headers:{"content-type":"application/json",authorization:"Bearer "+this.auth},body:wire,credentials:"omit",redirect:"error",cache:"no-store",referrerPolicy:"no-referrer",signal:ac.signal});
     const raw=await res.text();if(raw.length>500000)throw Error("signal response too large");this.receivedBytes+=raw.length;data=JSON.parse(raw);status=res.status;
    }
    this.emit({event:"signal-response",stage,attempt:body.attempt??null,status});
    if(status===202)return null;
    if(status<200||status>=300){const e=Error("signaling status "+status);e.permanent=status!==429&&status<500;e.status=status;throw e}
    return data;
   }catch(e){if(cleanup||e.permanent||this.signal?.aborted||++fail>=3||Date.now()>=this.deadline)throw e;await sleep(100*fail)}
   finally{clearTimeout(timer);if(!cleanup)this.signal?.removeEventListener("abort",abort)}
  }throw Error("setup deadline");
 }
}
export class PulseConnectionError extends Error{constructor(d){super("LudoMesh could not prove every required direct path");this.name="PulseConnectionError";this.diagnostics=d}}
/**
 * A peer can begin connectivity checks independently of unrelated pairs.
 * Candidate events are delivered in sender order; the description is always
 * first. There is an explicit end marker, but success does not wait for it.
 * All gameplay remains on the DTLS/SCTP channels after proof and commit.
 */
export async function connectPulseRoom(invite,{signalingUrl=globalThis.location?.origin,profiles=[{}],setupTimeout=180000,signal,onDiagnostic=()=>{},rtcFactory=null,iceServers=[],setupTransport="http"}={}){
 const d=parseInvite(invite),base=baseUrl(signalingUrl),owner=id();
 if(!["socket","http"].includes(setupTransport)||!Array.isArray(profiles)||profiles.length<1||profiles.length>3||!Number.isFinite(setupTimeout)||setupTimeout<1000||setupTimeout>180000)throw Error("invalid setup options");
 const started=performance.now(),deadline=Date.now()+setupTimeout,events=[],rounds=[];let room=null,success=false,roster;
 const emit=e=>{const value={ms:Math.round(performance.now()-started),...e};if(events.length<512)events.push(value);try{onDiagnostic(value)}catch{}};
 const client=new Client(base,d,owner,await hmac(d.secret,"LM/pulse-auth/3/"+d.room),signal,deadline,emit,setupTransport);
 const report=()=>({protocol:3,capacity:d.capacity,attemptBudget:d.attempts,setupRequests:client.requests,cleanupRequests:client.cleanupRequests,signalingBodyBytes:client.sentBytes+client.receivedBytes,setupHttpRequests:client.httpRequests,socketUpgrades:client.socket?.upgrades??0,socketFrames:client.socket?.frames??0,elapsedMs:Math.round(performance.now()-started),success,events:structuredClone(events),attempts:structuredClone(rounds)});
 try{
  let joined=null;while(!joined)joined=await client.call("join",{capacity:d.capacity,attempts:d.attempts});
  roster=joined.roster;
  if(joined.attempts!==d.attempts||!Array.isArray(roster)||roster.length!==d.capacity||!roster.includes(owner)||roster.some((x,i)=>!validId(x)||i>0&&roster[i-1]>=x))throw Error("invalid roster");
  emit({event:"roster-sealed",size:roster.length,seat:roster.indexOf(owner)+1});
  room=new Room(d.room,d.secret,owner,roster,{repairEnabled:false});
  let retained=new Set();
  for(let a=0;a<d.attempts;a++){
   const start=performance.now(),p=profiles[Math.min(a,profiles.length-1)],roundEnd=Math.min(deadline-1000,Date.now()+bounds(p.connectionTimeout,1000,60000,a?45000:30000));
   const remotes=roster.filter(x=>x!==owner),peer=new Map(),outbox=[];let batch=0,cursor=0,localVote=null,localProved=[],voted=false,abortSeen=false,outcome=null,fatal=null,stop=false,reason=null,scheduled=0,received=0,proofCount=0,txCandidates=0,rxCandidates=0,lastSample=0;
   emit({event:"attempt-start",attempt:a,roleRotation:a%2,retained:retained.size});
   const enqueue=(to,payload)=>{if(stop||localVote!==null)return;const q=peer.get(to);if(++q.tx>128){fatal=Error("peer envelope limit");return}outbox.push({to,seq:q.tx,payload});if(payload.kind==="candidates")txCandidates+=payload.values.length};
   const verified=q=>!q.failed&&q.proven&&q.ackSent&&q.link?.connected;
   function failPair(q,code,notify=true){
    if(!q||q.failed||stop||localVote!==null)return;
    q.failed=true;q.failure=code;
    if(notify)enqueue(q.to,{kind:"unavailable"});
    emit({event:"pair-unavailable",attempt:a,seat:roster.indexOf(q.to)+1,reason:code});
   }
   function queueCandidate(q,c){
    if(stop||localVote!==null||q.sentEnd||q.failed)return;
    if(c===null){q.ended=true;return}
    const key=candidateKey(c.candidate),shape=candidateShape(key);if(!shape||shape.type==="relay"||q.seen.has(key)||q.candidates.length>=64)return;
    q.seen.add(key);q.candidates.push(c);
   }
   function openLocal(q,desc,type){
    if(q.failed||stop||localVote!==null)return;desc=directDesc(desc,type);q.localOpen=true;const embedded=new Set(desc.sdp.split(/\r?\n/).filter(l=>l.startsWith("a=candidate:")).map(candidateKey));
    q.candidates=q.candidates.filter(c=>!embedded.has(candidateKey(c.candidate)));
    embedded.forEach(k=>q.seen.add(k));q.sentEnd=desc.sdp.includes("a=end-of-candidates");if(q.link.gatheringComplete)q.ended=true;
    enqueue(q.to,{kind:type,description:desc});emit({event:"description-queued",attempt:a,seat:roster.indexOf(q.to)+1,kind:type,early:!q.link.gatheringComplete,candidateTypes:summarizeSdp(desc.sdp)});
   }
   function flushCandidates(){
    for(const q of peer.values())if(!q.failed&&!q.retained&&q.localOpen){
     // Reconcile the actual SDP at gathering completion before end-of-
     // candidates. This captures events delayed/coalesced by mobile browsers.
     if(!q.sentEnd&&(q.ended||q.link.gatheringComplete)){
      for(const c of q.link.localCandidateSnapshot())queueCandidate(q,c);
      q.ended=true;
     }
     if(q.candidates.length||q.ended&&!q.sentEnd){
      const values=q.candidates.splice(0,32),end=q.ended&&!q.candidates.length&&!q.sentEnd;if(end)q.sentEnd=true;
      enqueue(q.to,{kind:"candidates",values,end});
     }
    }
   }
   function proof(q){
    if(q.failed||!q.link?.connected)return;
    if(q.remoteChallenge&&!q.ackSent)q.ackSent=q.link.send(JSON.stringify({v:3,kind:"ack",a,n:q.remoteChallenge}),{channel:"control"});
    if(!q.proven&&Date.now()-q.lastChallenge>=250){q.lastChallenge=Date.now();q.link.send(JSON.stringify({v:3,kind:"challenge",a,n:q.challenge}),{channel:"control"})}
   }
   async function consume(m){
    const q=peer.get(m.from);if(!q||!Number.isInteger(m.seq)||m.seq!==q.rx+1||m.seq>128)throw Error("out of order or foreign peer envelope");
    const x=await decrypt(d.secret,aad(d.room,a,m.from,owner,m.seq),m.sealed);q.rx=m.seq;received++;
    if(x.kind==="unavailable"){failPair(q,"REMOTE_PATH_UNAVAILABLE",false);return}
    if(q.failed||localVote!==null)return;
    if(q.retained)throw Error("unexpected renegotiation of retained link");
    if(x.kind==="offer"&&!q.link.initiator&&!q.remoteOpen){await q.link.answer(directDesc(x.description,"offer"),{trickle:true}).then(desc=>{q.remoteOpen=true;openLocal(q,desc,"answer")});return}
    if(x.kind==="answer"&&q.link.initiator&&!q.remoteOpen){await q.link.accept(directDesc(x.description,"answer"));q.remoteOpen=true;return}
    if(x.kind==="candidates"&&q.remoteOpen&&!q.remoteEnded&&Array.isArray(x.values)&&x.values.length<=32&&typeof x.end==="boolean"){
     for(const c of x.values){await q.link.addDirectCandidate(c);rxCandidates++}
     if(x.end){q.remoteEnded=true;await q.link.addDirectCandidate(null)}
     return;
    }throw Error("invalid peer negotiation sequence");
   }
   // The receive loop handles per-peer messages in order. Independent links
   // are processed concurrently so one slow native setLocalDescription cannot
   // block the browser handshake for every other pair.
   async function readLoop(){
    while(!stop&&!outcome){
     const r=await client.call("pull",{attempt:a,cursor,waitOutcome:voted});
     if(!r)continue;
     if(r.outcome){outcome=r.outcome;return}
     if(r.aborted){abortSeen=true;await sleep(60);continue}
     if(!Array.isArray(r.messages)||r.messages.length>64||r.cursor!==cursor+r.messages.length)throw Error("invalid mailbox cursor");
     cursor=r.cursor;
     if(localVote!==null)continue;
     const groups=new Map();for(const m of r.messages){let list=groups.get(m.from);if(!list)groups.set(m.from,list=[]);list.push(m)}
     await Promise.all([...groups.entries()].map(async([from,list])=>{try{for(const m of list)await consume(m)}catch{failPair(peer.get(from),"NEGOTIATION_FAILED")}}))
    }
   }
   async function sendLoop(){
    while(!stop&&!outcome){
     if(!voted&&(outbox.length||localVote!==null)){
      const payload=[];let rawBytes=0;while(outbox.length&&payload.length<64){const next=outbox[0],n=new TextEncoder().encode(JSON.stringify(next.payload)).length;if(payload.length&&rawBytes+n>220000)break;rawBytes+=n;payload.push(outbox.shift())}
      const messages=await Promise.all(payload.map(async m=>({to:m.to,seq:m.seq,sealed:await encrypt(d.secret,aad(d.room,a,owner,m.to,m.seq),m.payload)})));
      const vote=localVote!==null&&!outbox.length?localVote:null,seq=++batch;
      const r=await client.call("push",{attempt:a,batch:seq,messages,vote,proved:vote!==null?localProved:[]});if(r?.ack!==seq)throw Error("invalid batch acknowledgement");
      scheduled+=messages.length;if(vote!==null)voted=true;
     }else await sleep(40)
    }
   }
   let readers=null,senders=null;
   try{
    for(const to of remotes){
     const reuse=retained.has(to),q={to,link:null,retained:reuse,failed:false,failure:null,tx:0,rx:0,localOpen:reuse,remoteOpen:reuse,remoteEnded:reuse,candidates:[],seen:new Set(),ended:reuse,sentEnd:reuse,challenge:id(),remoteChallenge:null,ackSent:false,proven:false,lastChallenge:0};
     peer.set(to,q);
     try{q.link=reuse?room.link(to):new PeerLink({...p,iceServers:p.iceServers??iceServers,rtcFactory:p.rtcFactory??rtcFactory,initiator:initiates(owner,to,a)});
      if(!q.link)throw Error("retained link missing");if(!reuse)room._add(to,q.link);
     }catch{failPair(q,"PEER_CREATE_FAILED");continue}
     if(!reuse)q.offCandidate=q.link.on("candidate",c=>queueCandidate(q,c));
     q.offProof=q.link.on("control",wire=>{if(typeof wire!=="string"||wire.length>256)return;let m;try{m=JSON.parse(wire)}catch{return}
       if(m.v!==3||m.a!==a||!validId(m.n))return;
       if(m.kind==="challenge"){if(q.remoteChallenge!==m.n){q.remoteChallenge=m.n;q.ackSent=false}proof(q)}
       if(m.kind==="ack"&&m.n===q.challenge)q.proven=true;
     });
    }
    // Starting offers is not a room-wide barrier, and no gather deadline blocks browser SDP.
    for(const q of peer.values())if(!q.retained&&!q.failed&&q.link?.initiator)q.link.offer({trickle:true}).then(desc=>openLocal(q,desc,"offer")).catch(()=>failPair(q,"OFFER_FAILED"));
   }catch(e){fatal=e}
   readers=readLoop().catch(e=>{fatal=e;emit({event:"mailbox-error",direction:"receive",status:e.status??null});stop=true});
   senders=sendLoop().catch(e=>{fatal=e;emit({event:"mailbox-error",direction:"send",status:e.status??null});stop=true});
   let roundError=null;
   try{
    while(!outcome&&!stop&&Date.now()<deadline){
     if(signal?.aborted)throw Error("setup cancelled");
     if(localVote===null){
      flushCandidates();for(const q of peer.values())proof(q);
      if(Date.now()-lastSample>=1000){lastSample=Date.now();for(const q of peer.values())q.link?.sampleIce().catch(()=>{})}
      if(fatal||abortSeen||Date.now()>=roundEnd){
       reason=fatal?"NEGOTIATION_FAILED":abortSeen?"PARTICIPANT_ABORT":"DIRECT_PROOF_TIMEOUT";
       for(const q of peer.values())if(!verified(q))failPair(q,reason);
      }
      localProved=[...peer.values()].filter(verified).map(q=>q.to).sort();proofCount=localProved.length;
      if([...peer.values()].every(q=>q.failed||verified(q))&&peer.size===remotes.length){localVote=proofCount===remotes.length;if(!localVote&&!reason)reason="PARTIAL_DIRECT_PROOF";emit({event:"paths-proven",attempt:a,paths:proofCount,total:remotes.length})}
     }
     await sleep(40);
    }
    if(!outcome||outcome.attempt!==a||typeof outcome.allReady!=="boolean"||typeof outcome.retry!=="boolean"||!Array.isArray(outcome.keep)||new Set(outcome.keep).size!==outcome.keep.length||outcome.keep.some(to=>!localProved.includes(to)||!verified(peer.get(to))))throw Error("invalid or unavailable round outcome");
   }catch(e){roundError=e;reason=signal?.aborted?"CANCELLED":fatal?"SIGNAL_OR_NEGOTIATION_ERROR":"ROUND_OUTCOME_UNAVAILABLE"}finally{
    stop=true;for(const q of peer.values()){q.offCandidate?.();q.offProof?.()}
    // Outstanding requests must finish before another generation starts.
    await Promise.allSettled([readers,senders]);
   }
   const pairs=await Promise.all([...peer.values()].map(async q=>{const seat=roster.indexOf(q.to)+1;
    if(!q.link)return {seat,classification:q.failure||"PEER_CREATE_FAILED",proof:false,retained:q.retained};
    try{const info=await timeout(q.link.diagnostics(),1500);return {seat,...info,proof:verified(q),failure:q.failure,retained:q.retained,exchangedCandidates:{sent:q.tx,received:q.rx}}}catch{return {seat,classification:"DIAGNOSTICS_UNAVAILABLE",proof:false,retained:q.retained}}}));
   const ok=!roundError&&outcome?.allReady&&localVote===true&&room.ready&&proofCount===remotes.length;
   const summary={attempt:a,ok,reason:ok?null:reason||"PROOF_OR_REMOTE_FAILURE",stage:"direct-proof",elapsedMs:Math.round(performance.now()-start),pairs,proofCount,retainedPaths:retained.size,keptPaths:outcome?.keep?.length??0,txCandidates,rxCandidates,envelopesSent:scheduled,envelopesReceived:received};
   rounds.push(summary);emit({event:"attempt-diagnostics",...summary});
   if(ok){success=true;room._activateRepair();room.signalingRequests=client.requests;Object.defineProperty(room,"connectionDiagnostics",{value:report(),enumerable:true});return room}
   if(roundError)throw roundError;if(!outcome.retry)throw Error("direct path proof failed");
   retained=new Set(outcome.keep);
   for(const to of remotes)if(!retained.has(to))room._dropBeforeCommit(to);
   emit({event:"attempt-retry",attempt:a+1,retained:retained.size,missing:remotes.length-retained.size})
  }
  throw Error("no direct paths");
 }catch(e){room?.close();try{await client.call("leave",{},true)}catch{}emit({event:"failed",reason:signal?.aborted?"CANCELLED":"DIRECT_SETUP_FAILED"});throw new PulseConnectionError(report())}finally{client.close()}
}
