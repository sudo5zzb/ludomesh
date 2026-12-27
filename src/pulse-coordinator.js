// LudoMesh Pulse v3: bounded, encrypted, asynchronous setup mailboxes.
// Signaling messages only. Never forwards application packets.
import {ROOM_ID,ROOM_TOKEN,CoordinationError} from "./adaptive-coordinator.js";
export const PULSE_ROUTE=/^\/v3\/rooms\/([A-Za-z0-9_-]{22})\/(join|push|pull|leave)$/;
const SEALED=/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;
const fail=(s,m)=>{throw new CoordinationError(s,m)};
const eq=(a,b)=>{if(typeof a!=="string"||typeof b!=="string"||a.length!==b.length)return false;let n=0;for(let i=0;i<a.length;i++)n|=a.charCodeAt(i)^b.charCodeAt(i);return n===0};
const count=o=>Object.keys(o).length;
function round(roster){return {inbox:Object.fromEntries(roster.map(id=>[id,[]])),batches:{},votes:{},aborted:false,outcome:null,mailBytes:0}}
export class PulseCoordinator{
 constructor({ttlMs=180000,maxBytes=1100000,maxRequests=2048,maxInbox=1024,state=null}={}){Object.assign(this,{ttlMs,maxBytes,maxRequests,maxInbox,state})}
 apply(stage,auth,b,now=Date.now()){
  if(!ROOM_TOKEN.test(auth||""))fail(401,"invalid room credential");
  if(!b||!ROOM_ID.test(b.peerId||"")||!ROOM_TOKEN.test(b.memberToken||""))fail(400,"invalid member");
  if(!this.state){if(stage!=="join")fail(404,"room not found");if(!Number.isInteger(b.capacity)||b.capacity<2||b.capacity>16||!Number.isInteger(b.attempts)||b.attempts<1||b.attempts>3)fail(400,"invalid capacity or budget");this.state={auth,expires:now+this.ttlMs,capacity:b.capacity,budget:b.attempts,roster:null,players:{},rounds:[],current:0,requests:0,bytes:0,cancelled:false,completed:false}}
  const s=this.state;if(s.expires<=now)fail(410,"room expired");if(!eq(s.auth,auth))fail(403,"room credential mismatch");if(s.cancelled)fail(410,"room cancelled");
  if(++s.requests>this.maxRequests)fail(429,"room request budget exhausted");
  const own=s.players[b.peerId];
  if(stage==="join"){
   if(b.capacity!==s.capacity||b.attempts!==s.budget)fail(409,"room configuration mismatch");
   if(own&&!eq(own,b.memberToken))fail(403,"member credential mismatch");
   if(!own){if(s.roster||s.completed||count(s.players)>=s.capacity)fail(409,"room full");s.players[b.peerId]=b.memberToken}
   if(!s.roster&&count(s.players)===s.capacity){s.roster=Object.keys(s.players).sort();s.rounds.push(round(s.roster))}
   return this.result(stage,b,now)
  }
  if(!own||!eq(own,b.memberToken))fail(403,"member credential mismatch");
  if(stage==="leave"){if(!s.roster)delete s.players[b.peerId];else if(!s.completed)s.cancelled=true;return {left:true}}
  if(!s.roster)fail(409,"roster not sealed");
  if(!Number.isInteger(b.attempt)||b.attempt<0||b.attempt>s.current||!s.rounds[b.attempt])fail(409,"round not active");
  const a=s.rounds[b.attempt];
  if(stage==="pull"){
   if(!Number.isInteger(b.cursor)||b.cursor<0||(!a.outcome&&b.cursor>a.inbox[b.peerId].length)||typeof b.waitOutcome!=="boolean")fail(400,"invalid cursor");
   if(b.waitOutcome&&!Object.hasOwn(a.votes,b.peerId))fail(409,"vote required");return this.result(stage,b,now)
  }
  if(stage!=="push")fail(404,"invalid stage");
  if(!Number.isInteger(b.batch)||b.batch<1||b.batch>512||!Array.isArray(b.messages)||b.messages.length>128||![null,true,false].includes(b.vote))fail(400,"invalid batch");
  const items=b.messages.map(m=>{if(!m||!s.roster.includes(m.to)||m.to===b.peerId||!Number.isInteger(m.seq)||m.seq<1||m.seq>128||typeof m.sealed!=="string"||m.sealed.length>48000||!SEALED.test(m.sealed))fail(400,"invalid encrypted message");return {to:m.to,seq:m.seq,sealed:m.sealed}});
  // A vote carries only locally proven peer IDs, never addresses. Earlier
  // v3 test clients can omit the list; a positive vote means every peer.
  const proved=b.vote===null?[]:b.proved??(b.vote?s.roster.filter(id=>id!==b.peerId):[]);
  if(!Array.isArray(proved)||proved.length>s.capacity-1||new Set(proved).size!==proved.length||proved.some(id=>id===b.peerId||!s.roster.includes(id))||b.vote!==null&&b.vote!==(proved.length===s.capacity-1)||b.vote===null&&b.proved?.length)fail(400,"invalid proof vote");
  const wire=JSON.stringify([items,b.vote,[...proved].sort()]);
  const prev=a.batches[b.peerId];if(prev&&b.batch===prev.batch){if(prev.wire!==wire)fail(409,"batch replay mismatch");return {ack:b.batch}}
  if(b.batch!==(prev?.batch||0)+1)fail(409,"batch out of order");
  if(a.outcome)fail(409,"round already finished");
  if(Object.hasOwn(a.votes,b.peerId))fail(409,"already voted");
  // Atomically validate the entire batch before appending any entry. The latest
  // replay body is bounded and counted along with retained mailbox bytes.
  const caps={};for(const m of items)caps[m.to]=(caps[m.to]||0)+1;
  if(Object.entries(caps).some(([to,n])=>a.inbox[to].length+n>this.maxInbox))fail(413,"mailbox limit");
  const outgoing=items.map(m=>({to:m.to,entry:{from:b.peerId,seq:m.seq,sealed:m.sealed}}));
  const mail=outgoing.reduce((n,m)=>n+JSON.stringify(m.entry).length+1,0);
  const cost=wire.length-(prev?.wire.length||0)+mail+(prev?0:256);
  if(s.bytes+cost>this.maxBytes)fail(413,"room signaling byte budget exhausted");
  s.bytes+=cost;a.mailBytes+=mail;for(const m of outgoing)a.inbox[m.to].push(m.entry);
  a.batches[b.peerId]={batch:b.batch,wire};
  if(b.vote!==null){
   a.votes[b.peerId]=[...proved].sort();
   // Two-ended agreement per edge. A single failed edge does not cancel
   // unrelated successful handshakes. Only mutually proved links survive.
   if(count(a.votes)===s.capacity){
    const kept={};for(const id of s.roster)kept[id]=a.votes[id].filter(to=>a.votes[to].includes(id));
    const ready=s.roster.every(id=>kept[id].length===s.capacity-1);
    a.aborted=!ready;a.outcome={allReady:ready,retry:!ready&&b.attempt+1<s.budget,attempt:b.attempt,kept};
    s.bytes-=a.mailBytes;a.mailBytes=0;for(const k of s.roster)a.inbox[k]=[];
    if(ready)s.completed=true;else if(a.outcome.retry){s.current=b.attempt+1;s.rounds.push(round(s.roster))}}
  }
  return {ack:b.batch}
 }
 result(stage,b,now=Date.now()){
  const s=this.state;if(!s||now>=s.expires)fail(410,"room expired");if(s.cancelled)fail(410,"room cancelled");
  if(stage==="join")return s.roster?{roster:s.roster,attempts:s.budget}:null;
  if(stage==="leave")return {left:true};
  const a=s.rounds[b.attempt];if(!a)fail(409,"invalid round");
  if(stage==="push")return {ack:b.batch};
  if(stage!=="pull")fail(404,"invalid stage");
  if(a.outcome)return {cursor:b.cursor,messages:[],aborted:a.aborted,outcome:{allReady:a.outcome.allReady,retry:a.outcome.retry,attempt:a.outcome.attempt,keep:a.outcome.kept[b.peerId]}};
  if(b.waitOutcome)return null;
  if(a.aborted)return {cursor:b.cursor,messages:[],aborted:true,outcome:null};
  const inbox=a.inbox[b.peerId],messages=[];let responseBytes=0;for(const m of inbox.slice(b.cursor,b.cursor+64)){const n=m.sealed.length+128;if(responseBytes+n>400000)break;responseBytes+=n;messages.push(m)}
  return messages.length?{cursor:b.cursor+messages.length,messages,aborted:false,outcome:null}:null
 }
}
