// Two independently scheduled GitHub runners use the deployed Cloudflare
// signaling service for a single test room. No relay, no user game or data.
// Report contains no invite, IP, SDP or credential. Cloud runner results do
// not measure consumer ISP NAT reachability.
import {readFileSync,writeFileSync} from "node:fs";
import {connectAdaptiveRoom,probeDirectPaths} from "../src/index.js";
import {nodeRtcFactory} from "../src/node.js";
const sleep=ms=>new Promise(r=>setTimeout(r,ms)),start=performance.now();
const rtcFactory=nodeRtcFactory(),profiles=[{iceServers:[{urls:["stun:stun.cloudflare.com:3478","stun:stun.cloudflare.com:53"]}],gatherTimeout:12000,connectionTimeout:20000},{iceServers:[{urls:"stun:stun.l.google.com:19302"},{urls:"stun:stun.cloudflare.com:3478"}],gatherTimeout:15000,connectionTimeout:25000}];
let room,probe=null,report={platform:process.platform,endpoint:"github-hosted-runner",phase:"start",success:false};
try{
 const code=readFileSync("wan-invite.txt","utf8").trim();
 // A short candidate preflight is useful even if joining the test room fails.
 probe=await probeDirectPaths({profiles:[{iceServers:[],rtcFactory,gatherTimeout:4000},{...profiles[0],rtcFactory}],rtcFactory});report.preflight=probe;
 room=await connectAdaptiveRoom(code,{signalingUrl:"https://ludomesh.omnimoke.com",rtcFactory,profiles,setupTimeout:180000});
 report.connection=room.connectionDiagnostics;report.phase="direct";
 const peer=room.connectedPeers[0],pending=new Map(),latencies=[],seq=new Set();let responded=0;
 const off=room.on("message",({from,data})=>{if(typeof data!=="string"||data.length>200)return;let m;try{m=JSON.parse(data)}catch{return}
 if(m.wan==="ping"&&Number.isSafeInteger(m.seq)){if(room.send(from,JSON.stringify({wan:"pong",seq:m.seq}),{channel:"reliable"}))responded++}
 if(m.wan==="pong"&&pending.has(m.seq)&&!seq.has(m.seq)){seq.add(m.seq);latencies.push(performance.now()-pending.get(m.seq));pending.delete(m.seq)}});
 const sent=20;
 for(let i=0;i<sent;i++){pending.set(i,performance.now());room.send(peer,JSON.stringify({wan:"ping",seq:i}),{channel:"reliable"});await sleep(200)}
 for(let t=0;t<100&&latencies.length<sent;t++)await sleep(100);
 await sleep(2000);off();const s=await room.stats(),p=s.pairs[peer],sort=[...latencies].sort((a,b)=>a-b);
 report={...report,success:latencies.length===sent&&p.connected&&!p.relayed,setupRequests:room.signalingRequests,transport:{connected:p.connected,localCandidateType:p.localCandidateType,remoteCandidateType:p.remoteCandidateType,relayed:p.relayed,bytesSent:p.bytesSent,bytesReceived:p.bytesReceived},probes:{sent,received:latencies.length,responded,p50:sort[Math.floor((sort.length-1)*.5)]??null,p95:sort[Math.floor((sort.length-1)*.95)]??null}};
}catch(e){report={...report,phase:"failure",diagnostics:e.diagnostics||null,error:e.name||"Error"}}
finally{room?.close();report.elapsedMs=Math.round(performance.now()-start);writeFileSync("wan-report.json",JSON.stringify(report,null,2));const d=report.diagnostics||report.connection;console.log(JSON.stringify({platform:report.platform,success:report.success,phase:report.phase,preflight:probe?.map(x=>({host:x.host,reflexive:x.reflexive,ipv6:x.ipv6,stunUnreachable:x.stunUnreachable,localRtc:x.diagnostics?.rtc?.local})),setupRequests:report.setupRequests||d?.setupRequests,transport:report.transport,probes:report.probes,attempts:d?.attempts?.map(a=>({attempt:a.attempt,ok:a.ok,reason:a.reason,stage:a.stage,classifications:a.pairs.map(p=>p.classification)})),elapsedMs:report.elapsedMs}));if(!report.success)process.exitCode=1}
