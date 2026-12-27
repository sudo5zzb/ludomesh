import {newIceTrace,classifyIce,candidateShape} from "./ice-diagnostics.js";
import {Emitter,timeout,checkSize,code,parse,id,b64,bytes,unb64,encrypt,decrypt} from "./util.js";
const LIMITS={reliable:16384,fast:1200,control:48000};
const BUFFERS={reliable:262144,fast:16384,control:131072};
const OPTIONS={reliable:{ordered:true},fast:{ordered:false,maxRetransmits:0},control:{ordered:true}};
function desc(d,type){if(!d||d.type!==type||typeof d.sdp!=="string"||d.sdp.length>32768||!d.sdp.startsWith("v=0"))throw Error("invalid SDP");return {type:d.type,sdp:d.sdp};}
function fp(d){const a=[...d.sdp.matchAll(/^a=fingerprint:([^\r\n]+)/gm)].map(m=>m[1].trim());if(!a.length)throw Error("SDP fingerprint required");return [...new Set(a)].sort().join("|");}
function rtcConfig(iceServers){
 if(!Array.isArray(iceServers)||iceServers.length>4)throw Error("bad ICE config");
 for(const s of iceServers){const urls=Array.isArray(s?.urls)?s.urls:[s?.urls];if(!urls.length||urls.some(x=>typeof x!=="string"||!/^stuns?:/i.test(x)))throw Error("direct-only SDK accepts STUN, not TURN");}
 return {iceServers,iceTransportPolicy:"all",bundlePolicy:"max-bundle"};
}
function waitEvent(target,events,test,ms,signal){
 return new Promise((resolve,reject)=>{let timer;const finish=(err)=>{clearTimeout(timer);for(const name of events)target.removeEventListener(name,check);signal?.removeEventListener("abort",abort);err?reject(err):resolve();};
 const check=()=>{try{if(test())finish();}catch(e){finish(e);}};const abort=()=>finish(Error("operation aborted"));
 for(const name of events)target.addEventListener(name,check);signal?.addEventListener("abort",abort,{once:true});timer=setTimeout(()=>finish(Error("connection or ICE timeout")),ms);if(signal?.aborted)abort();else check();});
}
export class PeerLink extends Emitter{
 #pc;#channels={};#closed=false;#remoteFP=null;#abort=new AbortController();#busy=false;#ready=false;#state="new";#received=0;#sent=0;#dropped=0;#gatherTimedOut=0;#trace;
 constructor({initiator=false,iceServers=[],gatherTimeout=10000,connectionTimeout=20000,rtcFactory=null}={}){
  super();if(!rtcFactory&&!globalThis.RTCPeerConnection)throw Error("WebRTC unavailable; Node users can supply the optional nodeRtcFactory");
  this.initiator=!!initiator;this.gatherTimeout=Math.max(1000,Math.min(30000,gatherTimeout));this.connectionTimeout=Math.max(1000,Math.min(60000,connectionTimeout));
  const config=rtcConfig(iceServers);this.#pc=rtcFactory?rtcFactory(config):new RTCPeerConnection(config);this.#trace=newIceTrace(this.#pc,iceServers);
  this.#pc.addEventListener("connectionstatechange",()=>this.#update());
  // Pulse observes native candidate events before the initial SDP is ready.
  this.#pc.addEventListener("icecandidate",e=>{const c=e?.candidate;
   if(!c){this.emit("candidate",null);return}
   const value={candidate:c.candidate,sdpMid:c.sdpMid??null,sdpMLineIndex:c.sdpMLineIndex??null,usernameFragment:c.usernameFragment??null};
   if(typeof value.candidate==="string"&&value.candidate.length<=2048)this.emit("candidate",value);
  });
  // Do not synthesize an end marker from a state event: callbacks may be
  // coalesced while the tab is suspended. Pulse drains the SDP snapshot when
  // gathering completes, then emits an ordered end marker.
  this.#pc.addEventListener("iceconnectionstatechange",()=>this.#update());
  this.#pc.addEventListener("datachannel",e=>{if(this.initiator){e.channel.close();return;}this.#attach(e.channel);});
  if(this.initiator)for(const [name,opts] of Object.entries(OPTIONS))this.#attach(this.#pc.createDataChannel(name,opts));
 }
 #attach(c){
  const name=c.label;if(!Object.hasOwn(OPTIONS,name)||this.#channels[name]||c.ordered!==OPTIONS[name].ordered||(name==="fast"&&c.maxRetransmits!==0)){c.close();return;}
  this.#channels[name]=c;c.binaryType="arraybuffer";c.bufferedAmountLowThreshold=4096;
  c.addEventListener("open",()=>this.#update());c.addEventListener("close",()=>this.#update());c.addEventListener("error",e=>this.emit("error",e.error||Error("data channel error")));
  c.addEventListener("message",e=>{try{checkSize(e.data,LIMITS[name]);this.#received++;this.emit(name==="control"?"control":"message",e.data,name);}catch{this.#dropped++;}});
 }
 #update(){
  const pc=this.#pc;
  const ready=!this.#closed&&pc.connectionState==="connected"&&Object.keys(OPTIONS).every(x=>this.#channels[x]?.readyState==="open");
  const state=this.#closed?"closed":ready?"connected":pc.connectionState==="connected"?"connecting":pc.connectionState;
  if(ready!==this.#ready){this.#ready=ready;if(ready)this.emit("ready");}
  if(state!==this.#state){this.#state=state;this.emit("state",state);}
 }
 get connected(){return this.#ready;}
 get state(){return this.#state;}
 get signalingState(){return this.#pc.signalingState;}
 async #exclusive(fn){if(this.#closed||this.#busy)throw Error("link closed or negotiation in progress");this.#busy=true;try{return await fn();}finally{this.#busy=false;this.#update();}}
 async #local(type,restart=false,trickle=false){
  const p=this.#pc;const offer=type==="offer"?await p.createOffer({iceRestart:restart}):await p.createAnswer();
  await p.setLocalDescription(offer);
  if(trickle)return desc(p.localDescription,type);
  try{await waitEvent(p,["icegatheringstatechange"],()=>p.iceGatheringState==="complete",this.gatherTimeout,this.#abort.signal);}
  catch(e){this.#gatherTimedOut++;if(this.#closed||!p.localDescription?.sdp?.includes("a=candidate:"))throw Error("ICE gathering timed out without a local candidate; inspect network access or try an explicit STUN server");this.emit("warning","ICE gathering deadline; proceeding with gathered candidates only");}
  return desc(p.localDescription,type);
 }
 async #remote(d,type){d=desc(d,type);const f=fp(d);if(this.#remoteFP&&this.#remoteFP!==f)throw Error("remote DTLS fingerprint changed");await this.#pc.setRemoteDescription(d);this.#remoteFP=f;}
 async offer({restart=false,trickle=false}={}){if(!this.initiator)throw Error("only offerer initiates negotiation");return this.#exclusive(async()=>{if(this.#pc.signalingState!=="stable")throw Error("not stable");return this.#local("offer",restart,trickle);});}
 async answer(offer,{trickle=false}={}){if(this.initiator)throw Error("only answerer accepts offer");return this.#exclusive(async()=>{if(this.#pc.signalingState!=="stable")throw Error("not stable");await this.#remote(offer,"offer");return this.#local("answer",false,trickle);});}
 async accept(answer){if(!this.initiator)throw Error("only offerer accepts answer");return this.#exclusive(()=>this.#remote(answer,"answer"));}
 get gatheringComplete(){return this.#pc.iceGatheringState==="complete";}
 localCandidateSnapshot(){
  const media=[];let section=null;
  for(const line of (this.#pc.localDescription?.sdp||"").split(/\r?\n/)){
   if(line.startsWith("m=")){section={mid:null,index:media.length,candidates:[]};media.push(section)}
   if(!section)continue;
   if(line.startsWith("a=mid:"))section.mid=line.slice(6);
   if(line.startsWith("a=candidate:"))section.candidates.push(line.slice(2));
  }
  return media.flatMap(x=>x.candidates.map(candidate=>({candidate,sdpMid:x.mid,sdpMLineIndex:x.index,usernameFragment:null})));
 }
 async addDirectCandidate(candidate){
  if(this.#closed||!this.#remoteFP)throw Error("remote description required before candidate");
  if(candidate===null){await this.#pc.addIceCandidate(null);return}
  const shape=candidateShape(candidate?.candidate);
  if(!shape||!["host","srflx","prflx"].includes(shape.type)||!["udp","tcp"].includes(shape.protocol)||candidate.candidate.length>2048||!(candidate.sdpMid===null||typeof candidate.sdpMid==="string"&&candidate.sdpMid.length<=128)||!(candidate.sdpMLineIndex===null||Number.isInteger(candidate.sdpMLineIndex)&&candidate.sdpMLineIndex>=0&&candidate.sdpMLineIndex<=32))throw Error("invalid direct candidate");
  await this.#pc.addIceCandidate(candidate);
 }
 async rollback(){if(this.#pc.signalingState==="have-local-offer")await this.#pc.setLocalDescription({type:"rollback"});this.#update();}
 async waitConnected(ms=this.connectionTimeout){
  if(this.connected)return;
  await new Promise((resolve,reject)=>{let timer;const finish=err=>{clearTimeout(timer);off1();off2();err?reject(err):resolve();};const off1=this.on("ready",()=>finish());const off2=this.on("state",state=>{if(state==="failed"||state==="closed")finish(Error("direct connection "+state));});timer=setTimeout(()=>finish(Error("direct connection timed out; try a reachable network or restart ICE")),ms);if(this.connected)finish();else if(["failed","closed"].includes(this.state))finish(Error("direct connection "+this.state));});
 }
 send(data,{channel="reliable"}={}){if(!Object.hasOwn(LIMITS,channel))throw Error("invalid channel");const size=checkSize(data,LIMITS[channel]);const c=this.#channels[channel];if(!this.connected||c?.readyState!=="open"||c.bufferedAmount+size>BUFFERS[channel]){this.#dropped++;return false;}
  try{c.send(data);this.#sent++;return true;}catch{this.#dropped++;return false;}}
 async sampleIce(){await this.#trace.sample()}
 async diagnostics(){const d=await this.#trace.snapshot();return {...d,classification:this.connected?"CONNECTED":classifyIce({...d,dataChannelsReady:false}),dataChannels:Object.fromEntries(Object.entries(this.#channels).map(([name,c])=>[name,c.readyState])),gatherTimeouts:this.#gatherTimedOut};}
 async stats(){const s=await this.#pc.getStats();let selected=null;for(const r of s.values())if(r.type==="transport"&&r.selectedCandidatePairId)selected=s.get(r.selectedCandidatePairId);if(!selected)for(const r of s.values())if(r.type==="candidate-pair"&&r.state==="succeeded"&&r.nominated){selected=r;break;}
 const local=selected?s.get(selected.localCandidateId):null,remote=selected?s.get(selected.remoteCandidateId):null;
 return {connected:this.connected,state:this.state,sent:this.#sent,received:this.#received,dropped:this.#dropped,gatherTimeouts:this.#gatherTimedOut,rttMs:selected?.currentRoundTripTime!=null?selected.currentRoundTripTime*1000:null,bytesSent:selected?.bytesSent??null,bytesReceived:selected?.bytesReceived??null,localCandidateType:local?.candidateType??null,remoteCandidateType:remote?.candidateType??null,relayed:local?.candidateType==="relay"||remote?.candidateType==="relay"};}
 close(){if(this.#closed)return;this.#closed=true;this.#abort.abort();for(const c of Object.values(this.#channels))c.close();this.#pc.close();this.#update();this.clear();}
}
const P="ZDP1.", A="ZDA1.";
export async function createPeerInvite(options={}){
 const link=new PeerLink({...options,initiator:true});try{const secret=bytes(32),session=id(),offer=await link.offer();return {link,invite:code(P,{session,secret:b64(secret),offer}),accept:async answer=>{const a=parse(A,answer);if(a.session!==session)throw Error("answer session mismatch");await link.accept(await decrypt(secret,"ZD/manual/"+session+"/answer",a.sealed));}};}catch(e){link.close();throw e;}
}
export async function joinPeerInvite(invite,options={}){
 const data=parse(P,invite);if(typeof data.session!=="string"||data.session.length!==22)throw Error("invalid session");
 const secret=unb64(data.secret,32);if(secret.length!==32)throw Error("invalid secret");const link=new PeerLink({...options,initiator:false});
 try{const answer=await link.answer(data.offer);return {link,answer:code(A,{session:data.session,sealed:await encrypt(secret,"ZD/manual/"+data.session+"/answer",answer)})};}catch(e){link.close();throw e;}
}
