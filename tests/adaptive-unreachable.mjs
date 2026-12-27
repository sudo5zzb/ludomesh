import assert from "node:assert/strict";
import {once} from "node:events";
import {createAdaptiveSignalingServer} from "../server/adaptive-signaling.js";
import {createAdaptiveInvite,connectAdaptiveRoom,probeDirectPaths} from "../src/index.js";
import {rtcFactory} from "./werift-adapter.mjs";
const {server,stats}=createAdaptiveSignalingServer({waitMs:1200});server.listen(0,"127.0.0.1");await once(server,"listening");const url="http://127.0.0.1:"+server.address().port;
function unreachable(config){const pc=rtcFactory(config),set=pc.setRemoteDescription.bind(pc);pc.setRemoteDescription=d=>set({...d,sdp:d.sdp.replace(/^(a=candidate:\S+\s+\d+\s+\S+\s+\d+)\s+\S+\s+\d+/gm,"$1 127.0.0.1 1")});return pc}
let rooms=[];
try{
 const candidates=await probeDirectPaths({profiles:[{rtcFactory}]});assert(candidates[0].host);assert.equal(candidates[0].remoteReachability,"NOT_TESTED");console.log(JSON.stringify({phase:"preflight",host:candidates[0].host,reflexive:candidates[0].reflexive,remoteReachability:candidates[0].remoteReachability}));
 const code=createAdaptiveInvite(2,{attempts:2});rooms=await Promise.all([0,1].map(()=>connectAdaptiveRoom(code,{signalingUrl:url,profiles:[{rtcFactory:unreachable,connectionTimeout:3000},{rtcFactory,connectionTimeout:15000}],setupTimeout:90000})));
 for(const r of rooms){assert(r.ready);assert.equal(r.connectionDiagnostics.attempts.length,2);assert.equal(r.connectionDiagnostics.attempts[0].ok,false);assert.equal(r.connectionDiagnostics.attempts[0].reason,"DIRECT_ICE_FAILED");assert(r.connectionDiagnostics.attempts[0].pairs[0].localSdp);assert(!JSON.stringify(r.connectionDiagnostics).includes("127.0.0.1"));assert(!JSON.stringify(r.connectionDiagnostics).includes("a=candidate"));assert((await r.stats()).connectedPeers.length===1)}
 console.log(JSON.stringify({phase:"recovered",actualWebRTC:true,fault:"test-only remote candidate rewritten to unavailable local port",perClient:rooms.map(r=>({setup:r.signalingRequests,attempts:r.connectionDiagnostics.attempts.map(a=>({ok:a.ok,reason:a.reason,classification:a.pairs.map(p=>p.classification)}))})),requests:stats().requests}));
}catch(e){console.error(e);if(e.diagnostics)console.error(JSON.stringify(e.diagnostics).slice(-8000));process.exitCode=1}finally{rooms.forEach(r=>r.close());server.close();server.closeAllConnections()}
