import assert from "node:assert/strict";
import {once} from "node:events";
import {createAdaptiveSignalingServer} from "../server/adaptive-signaling.js";
import {createPulseSignalingServer} from "../server/pulse-signaling.js";
import {createAdaptiveInvite,connectAdaptiveRoom,createPulseInvite,connectPulseRoom} from "../src/index.js";
import {rtcFactory} from "./werift-adapter.mjs";
// Delay actual native candidate events/SDP visibility, without fabricating a
// candidate or altering the real UDP/DTLS transport.
const delay=2200;
function delayedFactory(config){
 const pc=rtcFactory(config),handlers=new Map();let reveal=Infinity;
 return new Proxy(pc,{get(target,key){
  if(key==="setLocalDescription")return async (...args)=>{reveal=performance.now()+delay;return target.setLocalDescription(...args)};
  if(key==="localDescription"){let d=target.localDescription;if(d&&performance.now()<reveal)return {type:d.type,sdp:d.sdp.split(/\r?\n/).filter(l=>!l.startsWith("a=candidate:")&&l!=="a=end-of-candidates").join("\r\n")};return d}
  if(key==="iceGatheringState"&&performance.now()<reveal&&target.iceGatheringState==="complete")return "gathering";
  if(key==="addEventListener")return (name,fn,...rest)=>{if(!["icecandidate","icegatheringstatechange"].includes(name))return target.addEventListener(name,fn,...rest);const cb=e=>setTimeout(()=>fn(e),Math.max(0,reveal-performance.now()));handlers.set(fn,cb);target.addEventListener(name,cb,...rest)};
  if(key==="removeEventListener")return (name,fn,...rest)=>target.removeEventListener(name,handlers.get(fn)||fn,...rest);
  const v=Reflect.get(target,key,target);return typeof v==="function"?v.bind(target):v;
 }});
}
for(const n of [2,3]){
 const {server,stats}=(n===2?createAdaptiveSignalingServer:createPulseSignalingServer)({waitMs:1000});
 server.listen(0,"127.0.0.1");await once(server,"listening");
 const url="http://127.0.0.1:"+server.address().port,invite=(n===2?createAdaptiveInvite:createPulseInvite)(2,{attempts:1});let rooms=[];
 try{
  const connect=n===2?connectAdaptiveRoom:connectPulseRoom;
  const result=await Promise.allSettled([0,1].map(()=>connect(invite,{signalingUrl:url,profiles:[{rtcFactory:delayedFactory,gatherTimeout:1000,iceServers:[],connectionTimeout:12000}],setupTimeout:16000})));
  if(n===2){assert(result.every(r=>r.status==="rejected"));console.log(JSON.stringify({protocol:n,success:false,reason:"candidate not available by gather deadline"}));continue}
  assert(result.every(r=>r.status==="fulfilled"),JSON.stringify(result.map(r=>r.reason?.diagnostics||r.status)).slice(0,8000));
  rooms=result.map(r=>r.value);
  assert(rooms.every(r=>r.ready&&r.connectionDiagnostics.attempts[0].proofCount===1));
  assert(rooms.reduce((n,r)=>n+r.connectionDiagnostics.attempts[0].rxCandidates,0)>0,JSON.stringify(rooms.map(r=>r.connectionDiagnostics)));
  const calls=stats().requests;await new Promise(r=>{server.close(r);server.closeAllConnections()});
  const delivery=new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error("payload timeout")),3000);rooms[1].on("message",m=>{clearTimeout(timer);resolve(m.data)})});
  assert(rooms[0].send(rooms[1].id,"after-setup",{channel:"reliable"}));assert.equal(await delivery,"after-setup");
  assert.equal(stats().requests,calls);
  console.log(JSON.stringify({protocol:n,success:true,delayMs:delay,rxCandidates:rooms.map(r=>r.connectionDiagnostics.attempts[0].rxCandidates),requests:rooms.map(r=>r.signalingRequests),elapsedMs:rooms.map(r=>r.connectionDiagnostics.elapsedMs),gameSignalRequests:0}));
 }finally{rooms.forEach(r=>r.close());if(server.listening){server.close();server.closeAllConnections()}}
}
