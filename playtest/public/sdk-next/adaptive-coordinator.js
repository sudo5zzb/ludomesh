// Pure, synchronous room protocol shared by Node and edge adapters.
// No game messages, media, TURN or forwarding of application packets.
export const ROOM_ID=/^[A-Za-z0-9_-]{22}$/,ROOM_TOKEN=/^[A-Za-z0-9_-]{43}$/;
const SEALED=/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;
export const ADAPTIVE_ROUTE=/^\/v2\/rooms\/([A-Za-z0-9_-]{22})\/(join|offer|answer|verify|leave)$/;
const match=(a,b)=>{if(typeof a!=="string"||typeof b!=="string"||a.length!==b.length)return false;let c=0;for(let i=0;i<a.length;i++)c|=a.charCodeAt(i)^b.charCodeAt(i);return c===0};
export class CoordinationError extends Error{constructor(status,message){super(message);this.status=status}}
const fail=(s,m)=>{throw new CoordinationError(s,m)};
const makeAttempt=()=>({offer:{},answer:{},votes:{},aborted:false,outcome:null});
const count=o=>Object.keys(o).length;
const initiates=(from,to,a)=>a%2===0?from<to:from>to;
export class AdaptiveCoordinator {
 constructor({ttlMs=180000,maxBytes=1400000,maxRequests=384,state=null}={}){this.ttlMs=ttlMs;this.maxBytes=maxBytes;this.maxRequests=maxRequests;this.state=state}
 apply(stage,auth,b,now=Date.now()){
  if(!ROOM_TOKEN.test(auth||""))fail(401,"invalid room credential");
  if(!b||!ROOM_ID.test(b.peerId||"")||!ROOM_TOKEN.test(b.memberToken||""))fail(400,"invalid member");
  if(!this.state){if(stage!=="join")fail(404,"room not found");if(!Number.isInteger(b.capacity)||b.capacity<2||b.capacity>16||!Number.isInteger(b.attempts)||b.attempts<1||b.attempts>3)fail(400,"invalid room capacity or attempt budget");this.state={auth,expires:now+this.ttlMs,capacity:b.capacity,budget:b.attempts,roster:null,players:{},attempts:[makeAttempt()],current:0,requests:0,bytes:0,cancelled:false,completed:false}}
  const s=this.state;if(s.expires<=now)fail(410,"room expired");if(!match(s.auth,auth))fail(403,"room credential mismatch");if(s.cancelled)fail(410,"room cancelled");
  if(++s.requests>this.maxRequests)fail(429,"room request budget exhausted");
  const own=s.players[b.peerId];
  if(stage==="join"){if(b.capacity!==s.capacity||b.attempts!==s.budget)fail(409,"room configuration mismatch");if(own&&!match(own,b.memberToken))fail(403,"member credential mismatch");if(!own){if(s.roster||s.completed||count(s.players)>=s.capacity)fail(409,"room full");s.players[b.peerId]=b.memberToken}if(!s.roster&&count(s.players)===s.capacity)s.roster=Object.keys(s.players).sort();return this.result(stage,b)}
  if(!own||!match(own,b.memberToken))fail(403,"member credential mismatch");
  if(stage==="leave"){if(!s.roster){delete s.players[b.peerId]}else if(!s.completed)s.cancelled=true;return {left:true}}
  if(!s.roster)fail(409,"roster not sealed");
  if(!Number.isInteger(b.attempt)||b.attempt<0||b.attempt>=s.budget||b.attempt>s.current)fail(409,"invalid attempt");
  const a=s.attempts[b.attempt];if(!a)fail(409,"attempt not active");
  if(stage==="verify"){
   if(typeof b.ok!=="boolean")fail(400,"invalid verify vote");
   if(Object.hasOwn(a.votes,b.peerId)&&a.votes[b.peerId]!==b.ok)fail(409,"vote already submitted");
   if(b.ok&&!a.aborted&&(count(a.offer)!==s.capacity||count(a.answer)!==s.capacity))fail(409,"negotiation incomplete");
   a.votes[b.peerId]=b.ok;if(!b.ok)a.aborted=true;
   if(!a.outcome&&count(a.votes)===s.capacity){const allReady=!a.aborted&&Object.values(a.votes).every(Boolean);a.outcome={allReady,retry:!allReady&&b.attempt+1<s.budget,attempt:b.attempt};if(allReady){s.completed=true}else if(a.outcome.retry){s.current=b.attempt+1;s.attempts.push(makeAttempt())}}
   return this.result(stage,b)
  }
  if(stage!=="offer"&&stage!=="answer")fail(404,"invalid stage");
  if(a.aborted||a.outcome)return this.result(stage,b);
  if(stage==="answer"&&count(a.offer)!==s.capacity)fail(409,"offers not complete");
  const targets=s.roster.filter(x=>x!==b.peerId&&(stage==="offer"?initiates(b.peerId,x,b.attempt):initiates(x,b.peerId,b.attempt)));
  if(!Array.isArray(b.messages)||b.messages.length!==targets.length)fail(400,"incorrect message count");
  const entries=b.messages.map(m=>{if(!m||!ROOM_ID.test(m.to||"")||typeof m.sealed!=="string"||m.sealed.length>48000||!SEALED.test(m.sealed))fail(400,"invalid encrypted signal");return {to:m.to,sealed:m.sealed}}).sort((a,b)=>a.to<b.to?-1:a.to>b.to?1:0);
  if(entries.some((m,i)=>m.to!==targets[i]))fail(400,"incorrect recipients");
  const wire=JSON.stringify(entries),old=a[stage][b.peerId];if(old){if(JSON.stringify(old)!==wire)fail(409,"stage already submitted")}else{if(s.bytes+wire.length>this.maxBytes)fail(413,"room signaling budget exceeded");s.bytes+=wire.length;a[stage][b.peerId]=entries}
  return this.result(stage,b)
 }
 result(stage,b,now=Date.now()){
  const s=this.state;if(!s||s.expires<=now)fail(410,"room expired");if(s.cancelled)fail(410,"room cancelled");
  if(stage==="join")return s.roster?{roster:s.roster,attempts:s.budget}:null;
  if(stage==="leave")return {left:true};
  const a=s.attempts[b.attempt];if(!a)fail(409,"attempt not active");
  if(stage==="verify")return a.outcome;
  if(a.aborted)return {aborted:true};
  if(count(a[stage])!==s.capacity)return null;
  const messages=[];for(const [from,list] of Object.entries(a[stage]))for(const m of list)if(m.to===b.peerId)messages.push({from,sealed:m.sealed});
  return {messages:messages.sort((x,y)=>x.from<y.from?-1:x.from>y.from?1:0)}
 }
}
