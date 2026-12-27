// Deliberately reports candidate characteristics, never address, port, SDP,
// ICE password, DTLS fingerprint, invite, or per-candidate ID.
const TYPES=new Set(["host","srflx","prflx","relay"]),PROT=new Set(["udp","tcp"]);
const STATES=new Set(["new","checking","connected","completed","disconnected","failed","closed","gathering","complete","stable","connecting","have-local-offer","have-remote-offer","frozen","waiting","in-progress","succeeded"]);
const label=(v,allowed)=>allowed.has(v)?v:"unknown";
export function candidateShape(line){
 if(typeof line!=="string")return null;
 const p=line.replace(/^a=/,"").trim().split(/\s+/),t=p.indexOf("typ");
 if(!p[0]?.startsWith("candidate:")||t<0||!p[t+1])return null;
 const addr=p[4]||"";
 return {type:label(p[t+1],TYPES),protocol:label((p[2]||"").toLowerCase(),PROT),family:addr.includes(":")?"ipv6":/^\d+\.\d+\.\d+\.\d+$/.test(addr)?"ipv4":addr.endsWith(".local")?"mdns":"unknown"};
}
export function summarizeSdp(sdp){
 const counts={};if(typeof sdp==="string")for(const l of sdp.split(/\r?\n/)){const d=candidateShape(l);if(d){const k=d.type+"/"+d.protocol+"/"+d.family;counts[k]=(counts[k]||0)+1}}
 return counts;
}
export function safeStunUrl(raw){
 // Restrict to public STUN origin/port structure, no credentials, params or paths.
 if(typeof raw!=="string")return null;
 const m=/^(stuns?):(?:([A-Za-z0-9.-]+)|\[([0-9a-fA-F:]+)\])(?::(\d{1,5}))?(?:\?transport=(?:udp|tcp))?$/i.exec(raw);
 if(!m)return null;const host=m[2]||m[3];
 if(!host||/^[\d.]+$/.test(host)||m[3])return m[1]+":<address>"+(m[4]?":"+m[4]:"");
 // A user-operated STUN hostname may be identifying. Never export hostnames.
 return m[1]+":<hostname>"+(m[4]?":"+m[4]:"");
}
const num=v=>typeof v==="number"&&Number.isFinite(v)&&v>=0?v:null;
export function summarizeRtcStats(report){
 const types={local:{},remote:{}},pairs={states:{},checksSent:0,responsesReceived:0,succeeded:0,nominated:0},values=report?.values?.();
 if(!values)return {available:false,...types,pairs};
 for(const r of values){
  if(r.type==="local-candidate"||r.type==="remote-candidate"){const side=r.type==="local-candidate"?"local":"remote",addr=r.address||r.ip||"";const d={type:label(r.candidateType,TYPES),protocol:label(r.protocol,PROT),family:addr.includes(":")?"ipv6":/^\d+\.\d+\.\d+\.\d+$/.test(addr)?"ipv4":addr.endsWith(".local")?"mdns":"unknown"};const k=d.type+"/"+d.protocol+"/"+d.family;types[side][k]=(types[side][k]||0)+1}
  if(r.type==="candidate-pair"){const k=label(r.state,STATES);pairs.states[k]=(pairs.states[k]||0)+1;pairs.checksSent+=num(r.requestsSent)||0;pairs.responsesReceived+=num(r.responsesReceived)||0;if(k==="succeeded")pairs.succeeded++;if(r.nominated)pairs.nominated++;}
 }
 return {available:true,...types,pairs};
}
export function newIceTrace(pc,iceServers=[]){
 const start=performance.now(),timeline=[],errors=[],candidates={},peak={samples:0,checksSent:0,responsesReceived:0,succeeded:0,nominated:0};const stunUrls=iceServers.flatMap(s=>Array.isArray(s?.urls)?s.urls:[s?.urls]).filter(x=>typeof x==="string").slice(0,32);const configuredServers=stunUrls.map((url,index)=>({slot:index+1,endpoint:safeStunUrl(url)}));const at=()=>Math.round(performance.now()-start);
 function push(event,value){if(timeline.length<64)timeline.push({ms:at(),event,value:label(value,STATES)})}
 function observe(){push("ice",pc.iceConnectionState);push("gather",pc.iceGatheringState);push("connection",pc.connectionState)}
 for(const [event,key] of [["iceconnectionstatechange","iceConnectionState"],["icegatheringstatechange","iceGatheringState"],["connectionstatechange","connectionState"],["signalingstatechange","signalingState"]])pc.addEventListener(event,()=>push(event,pc[key]));
 pc.addEventListener("icecandidate",ev=>{if(!ev?.candidate)return;const d=candidateShape(ev.candidate.candidate);if(d){const k=d.type+"/"+d.protocol+"/"+d.family;candidates[k]=(candidates[k]||0)+1}});
 pc.addEventListener("icecandidateerror",ev=>{if(errors.length<32)errors.push({ms:at(),code:Number.isInteger(ev?.errorCode)?ev.errorCode:null,server:safeStunUrl(ev?.url),slot:stunUrls.indexOf(ev?.url)>=0?stunUrls.indexOf(ev.url)+1:null})});
 observe();
 async function sample(){let rtc;try{rtc=summarizeRtcStats(await pc.getStats())}catch{rtc={available:false}}
  if(rtc.available){peak.samples++;for(const key of ["checksSent","responsesReceived","succeeded","nominated"])peak[key]=Math.max(peak[key],rtc.pairs[key]||0)}
  return rtc;
 }
 return {sample,async snapshot(){const rtc=await sample();return {elapsedMs:at(),iceState:label(pc.iceConnectionState,STATES),gatherState:label(pc.iceGatheringState,STATES),connectionState:label(pc.connectionState,STATES),localSdp:summarizeSdp(pc.localDescription?.sdp),remoteSdp:summarizeSdp(pc.remoteDescription?.sdp),candidateEvents:{...candidates},configuredServers,stunErrors:errors.map(x=>({...x})),timeline:timeline.map(x=>({...x})),rtc,rtcPeak:{...peak}}}};
}
export function classifyIce(trace){
 if(!trace)return "NO_DIAGNOSTICS";
 if(["connected","completed"].includes(trace.iceState)&&trace.connectionState==="connected")return trace.dataChannelsReady?"CONNECTED":"ICE_CONNECTED_CHANNEL_NOT_READY";
 const t=Object.keys(trace.localSdp||{}),r=Object.keys(trace.remoteSdp||{});
 if(!t.length||!r.length)return "NO_CANDIDATES_EXCHANGED";
 if(trace.configuredServers?.length&&trace.stunErrors?.some(e=>e.code===701)&&!t.some(k=>k.startsWith("srflx/")))return "STUN_UNREACHABLE_OR_NO_REFLEXIVE_PATH";
 if((trace.rtcPeak?.checksSent||trace.rtc?.pairs?.checksSent)>0&&!(trace.rtcPeak?.responsesReceived||trace.rtc?.pairs?.responsesReceived))return "CONNECTIVITY_CHECKS_NO_RESPONSE";
 if((trace.rtcPeak?.succeeded||trace.rtc?.pairs?.succeeded)>0)return "ICE_CHECK_SUCCEEDED_CHANNEL_NOT_READY";
 return "NO_NOMINATED_DIRECT_PAIR";
}
