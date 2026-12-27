// Native-only diagnostic: compare Binding responses from the SAME bound UDP
// socket across multiple explicitly configured STUN destinations.
// It measures observed mapping differences, NOT filtering behavior or a
// universal NAT "type". No addresses, ports or credentials leave the report.
import {createSocket} from "node:dgram";
import {lookup} from "node:dns/promises";
import {randomBytes} from "node:crypto";
const COOKIE=0x2112a442;
function request(){const b=Buffer.alloc(20);b.writeUInt16BE(1,0);b.writeUInt32BE(COOKIE,4);randomBytes(12).copy(b,8);return b}
function parseBinding(b,tx){
 if(b.length<20||b.readUInt16BE(0)!==0x0101||b.readUInt32BE(4)!==COOKIE||!b.subarray(8,20).equals(tx)||b.readUInt16BE(2)!==b.length-20||b.length>2048)return null;
 for(let i=20;i+4<=b.length;){const type=b.readUInt16BE(i),len=b.readUInt16BE(i+2),v=i+4;if(v+len>b.length)return null;
  // IPv4 XOR-MAPPED-ADDRESS, never accept invented data from unverified source.
  if(type===0x0020&&len===8&&b[v]===0&&b[v+1]===1){const port=b.readUInt16BE(v+2)^(COOKIE>>>16),addr=b.readUInt32BE(v+4)^COOKIE;if(!port)return null;return (addr>>>0)+":"+port}
  i=v+Math.ceil(len/4)*4;
 }return null;
}
const bounded=(promise,ms)=>{let timer;return Promise.race([promise,new Promise((_,r)=>timer=setTimeout(()=>r(Error("timeout")),ms))]).finally(()=>clearTimeout(timer))};
function probe(socket,target,ms){
 return new Promise(resolve=>{let timer,done=false;
  const b=request(),tx=b.subarray(8,20);
  function finish(v){if(done)return;done=true;clearTimeout(timer);socket.off("message",recv);resolve(v)}
  function recv(packet,r){if(r.address!==target.address||r.port!==target.port)return;const value=parseBinding(packet,tx);if(value)finish(value)}
  socket.on("message",recv);timer=setTimeout(()=>finish(null),ms);
  socket.send(b,target.port,target.address,e=>{if(e)finish(null)});
 });
}
export function classifyMappingEvidence(rows){
 const reachable=rows.filter(r=>r.first&&r.second),sameDestinationStable=reachable.length>0&&reachable.every(r=>r.first===r.second);
 const distinctMappings=new Set(reachable.map(r=>r.first)).size;
 const distinctAddresses=new Set(reachable.map(r=>r.address)).size;
 let mapping="INSUFFICIENT_OBSERVATIONS";
 if(reachable.length&&!sameDestinationStable)mapping="MAPPING_CHANGED_ON_REPEAT";
 else if(reachable.length>=2&&distinctMappings>1)mapping="DESTINATION_DEPENDENCE_OBSERVED";
 else if(reachable.length>=2&&distinctAddresses>=2)mapping="SAME_MAPPING_OBSERVED_ACROSS_ADDRESSES";
 else if(reachable.length>=2)mapping="SAME_MAPPING_OBSERVED_ACROSS_PORTS";
 return {sameLocalSocket:true,configuredDestinations:rows.length,reachableDestinations:reachable.length,distinctDestinationAddresses:distinctAddresses,distinctMappings,sameDestinationStable,mapping,filtering:"NOT_TESTED",remoteReachability:"NOT_TESTED"};
}
export async function discoverUdpMapping({destinations,timeoutMs=1000}={}){
 if(!Array.isArray(destinations)||destinations.length<2||destinations.length>4||!Number.isFinite(timeoutMs)||timeoutMs<200||timeoutMs>3000)throw Error("2–4 explicit IPv4 STUN destinations and 200–3000ms timeout required");
 const targets=await Promise.all(destinations.map(async d=>{if(typeof d?.host!=="string"||d.host.length>253||!/^[a-zA-Z0-9.-]+$/.test(d.host)||!Number.isInteger(d.port)||d.port<1||d.port>65535)throw Error("invalid STUN destination");try{const {address}=await bounded(lookup(d.host,{family:4}),timeoutMs);return {address,port:d.port}}catch{return null}}));
 const distinct=new Map();for(const t of targets)if(t)distinct.set(t.address+":"+t.port,t);
 if(distinct.size<2)return {...classifyMappingEvidence([]),configuredDestinations:destinations.length,mapping:"INSUFFICIENT_DISTINCT_DESTINATIONS",sameLocalSocket:false};
 const socket=createSocket("udp4");socket.on("error",()=>{});
 try{await bounded(new Promise((resolve,reject)=>{socket.once("error",reject);socket.bind(0,()=>{socket.off("error",reject);resolve()})}),timeoutMs);
  const rows=[...distinct.values()].map(t=>({...t,first:null,second:null}));
  // Interleave repeat measurements on this one socket.
  for(const key of ["first","second"])for(const t of rows)t[key]=await probe(socket,t,timeoutMs);
  return {...classifyMappingEvidence(rows),configuredDestinations:destinations.length};
 }finally{try{socket.close()}catch{}}
}
