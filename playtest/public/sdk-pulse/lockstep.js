import {Emitter} from "./util.js";
function canonical(x){if(x===null||typeof x!=="object")return JSON.stringify(x);if(Array.isArray(x))return "["+x.map(canonical).join(",")+"]";return "{"+Object.keys(x).sort().map(k=>JSON.stringify(k)+":"+canonical(x[k])).join(",")+"}";}
function defaultHash(state){let h=2166136261;for(const c of canonical(state)){h^=c.charCodeAt(0);h=Math.imul(h,16777619);}return (h>>>0).toString(16).padStart(8,"0");}
const MAX_AHEAD=240,HISTORY=256;
export class Lockstep extends Emitter{
 #room;#players;#reduce;#validate;#hash;#hashEvery;#maxRollback;#inputs=new Map();#pending=new Map();#hashes=new Map();#remoteHashes=new Map();#off;#closed=false;#state;#view;#predicted=new Map();#next=1;#confirmed=0;#viewFrame=0;#conflicts=0;#mismatches=0;#hashMatches=0;#rollbacks=0;#neutral;#readyPeers=new Set();#lastReady=-Infinity;#initialHash;#gameId;
 constructor(room,{initialState,reduce,validateInput=(x)=>Number.isInteger(x)&&x>=0&&x<=255,neutralInput=0,maxRollback=8,hashEvery=30,hash=defaultHash,gameId="default"}){
  super();if(typeof reduce!=="function"||!Number.isInteger(maxRollback)||maxRollback<0||maxRollback>30||!Number.isInteger(hashEvery)||hashEvery<1||hashEvery>240||!validateInput(neutralInput)||!Number.isInteger(neutralInput))throw Error("invalid lockstep configuration");
  this.#room=room;this.#players=[...room.roster].sort();if(!this.#players.includes(room.id)||new Set(this.#players).size!==this.#players.length)throw Error("invalid roster");
  if(typeof gameId!=="string"||gameId.length<1||gameId.length>64)throw Error("invalid gameId");this.#gameId=gameId;this.#readyPeers.add(room.id);
  this.#state=structuredClone(initialState);this.#view=structuredClone(initialState);this.#reduce=reduce;this.#validate=validateInput;this.#hash=hash;this.#hashEvery=hashEvery;this.#maxRollback=maxRollback;this.#neutral=neutralInput;
  for(const p of this.#players){this.#inputs.set(p,new Map());this.#remoteHashes.set(p,new Map());if(p!==room.id)this.#pending.set(p,new Map());}
  this.#initialHash=String(this.#hash(this.#state));if(this.#initialHash.length>128)throw Error("invalid initial hash");
  this.#off=room.on("message",({from,data})=>this.#receive(from,data));this.#hello();
 }
 get ready(){return this.#readyPeers.size===this.#players.length;}
 #wire(body){return JSON.stringify({zd:"lockstep1",gameId:this.#gameId,...body});}
 #hello(){if(this.ready||this.#closed||this.failed||performance.now()-this.#lastReady<250)return;this.#lastReady=performance.now();for(const peer of this.#players)if(peer!==this.#room.id&&!this.#readyPeers.has(peer))this.#room.send(peer,this.#wire({type:"ready",hash:this.#initialHash}),{channel:"reliable"});}
 get confirmedFrame(){return this.#confirmed;}get viewFrame(){return this.#viewFrame;}get state(){return structuredClone(this.#state);}get view(){return structuredClone(this.#view);}
 get stats(){return {ready:this.ready,confirmedFrame:this.#confirmed,viewFrame:this.#viewFrame,submitted:this.#next-1,conflicts:this.#conflicts,hashMismatches:this.#mismatches,hashMatches:this.#hashMatches,rollbacks:this.#rollbacks,stalled:this.#next>this.#confirmed+this.#maxRollback+1};}
 get failed(){return this.#conflicts>0||this.#mismatches>0;}
 #okInput(v){return Number.isInteger(v)&&v>=-32768&&v<=32767&&this.#validate(v);}
 submit(input){
  if(this.#closed||this.failed)throw Error("lockstep stopped");if(!this.#okInput(input))throw Error("invalid game input");
  this.#hello();if(!this.ready)return false;
  if(this.#next>this.#confirmed+Math.max(1,this.#maxRollback+1)||this.#next>this.#confirmed+MAX_AHEAD)return false;
  const f=this.#next++;this.#inputs.get(this.#room.id).set(f,input);
  for(const [peer,q] of this.#pending){if(q.size>=MAX_AHEAD){this.#fail("conflict",{from:peer,frame:f,reason:"outbound queue limit"});return false;}q.set("i"+f,{type:"input",inputs:[[f,input]]});}
  const history=[];const own=this.#inputs.get(this.#room.id);for(let t=Math.max(1,f-7);t<=f;t++)if(own.has(t))history.push([t,own.get(t)]);
  this.#room.broadcast(this.#wire({type:"input",inputs:history}),{channel:"fast"});
  this.flush();this.advance();return true;
 }
 #fail(kind,info){if(kind==="conflict")this.#conflicts++;else this.#mismatches++;this.emit("desync",{kind,...info});}
 #receive(from,data){
  if(this.#closed||this.failed||typeof data!=="string"||!this.#inputs.has(from)||from===this.#room.id||data.length>16384)return;
  let m;try{m=JSON.parse(data)}catch{return;}if(m.zd!=="lockstep1"||m.gameId!==this.#gameId)return;
  if(m.type==="ready"||m.type==="readyAck"){
   if(m.hash!==this.#initialHash){this.#fail("hash",{from,frame:0});return;}
   const before=this.ready;this.#readyPeers.add(from);
   if(m.type==="ready")this.#room.send(from,this.#wire({type:"readyAck",hash:this.#initialHash}),{channel:"reliable"});
   if(!before&&this.ready)this.emit("ready");return;
  }
  if(m.type==="input"){
   if(!Array.isArray(m.inputs)||m.inputs.length<1||m.inputs.length>8)return;const list=this.#inputs.get(from),seen=new Set();
   for(const item of m.inputs){if(!Array.isArray(item)||item.length!==2||!Number.isSafeInteger(item[0])||item[0]<1||item[0]>this.#confirmed+MAX_AHEAD||!this.#okInput(item[1])||seen.has(item[0]))return;seen.add(item[0]);}
   for(const [f,v] of m.inputs){if(list.has(f)&&list.get(f)!==v){this.#fail("conflict",{from,frame:f});return;}if(f>this.#confirmed&&!list.has(f)){list.set(f,v);const predicted=this.#predicted.get(f)?.get(from);if(predicted!==undefined&&predicted!==v)this.#rollbacks++;}}
   this.advance();
  }else if(m.type==="hash"){
   if(!Number.isSafeInteger(m.frame)||m.frame<1||m.frame%this.#hashEvery!==0||m.frame>this.#confirmed+MAX_AHEAD||m.frame<this.#confirmed-HISTORY||typeof m.hash!=="string"||m.hash.length>128)return;
   const r=this.#remoteHashes.get(from);if(r.has(m.frame)&&r.get(m.frame)!==m.hash){this.#fail("conflict",{from,frame:m.frame});return;}
   r.set(m.frame,m.hash);this.#check(from,m.frame);
  }
 }
 #check(peer,frame){const own=this.#hashes.get(frame),remote=this.#remoteHashes.get(peer);if(own!==undefined&&remote.has(frame)){const h=remote.get(frame);remote.delete(frame);if(h!==own)this.#fail("hash",{from:peer,frame});else this.#hashMatches++;}}
 flush(){if(this.#closed||this.failed)return;for(const [peer,q] of this.#pending){let count=0;for(const [key,msg] of q){if(!this.#room.send(peer,this.#wire(msg),{channel:"reliable"}))break;q.delete(key);if(++count>=16)break;}}}
 advance(){
  if(this.#closed||this.failed)return;
  this.#hello();
  while(this.#players.every(p=>this.#inputs.get(p).has(this.#confirmed+1))){
   const frame=++this.#confirmed;const inputs=this.#players.map(p=>this.#inputs.get(p).get(frame));
   this.#state=this.#reduce(structuredClone(this.#state),inputs,frame);
   if(frame%this.#hashEvery===0){const h=String(this.#hash(this.#state));if(h.length>128)throw Error("hash too large");this.#hashes.set(frame,h);for(const [peer,q] of this.#pending){if(q.size>=MAX_AHEAD){this.#fail("conflict",{from:peer,frame,reason:"outbound queue limit"});break;}q.set("h"+frame,{type:"hash",frame,hash:h});this.#check(peer,frame);}}
   for(const m of [...this.#inputs.values(),...this.#remoteHashes.values(),this.#hashes])for(const f of m.keys())if(f<frame-HISTORY)m.delete(f);
   this.#predicted.delete(frame);if(this.failed)break;
  }
  this.#view=structuredClone(this.#state);this.#viewFrame=this.#confirmed;this.#predicted.clear();
  for(let f=this.#confirmed+1;f<=Math.min(this.#next-1,this.#confirmed+this.#maxRollback);f++){
   const guesses=new Map();const vals=this.#players.map(p=>{const m=this.#inputs.get(p);if(m.has(f))return m.get(f);guesses.set(p,this.#neutral);return this.#neutral;});
   this.#predicted.set(f,guesses);this.#view=this.#reduce(this.#view,vals,f);this.#viewFrame=f;
  }
  this.flush();this.emit("state",this.stats);
 }
 poll(){this.advance();}
 close(){if(this.#closed)return;this.#closed=true;this.#off();this.#pending.clear();this.#inputs.clear();this.#predicted.clear();this.clear();}
}
