import assert from "node:assert/strict";
import {once} from "node:events";
import {createPulseSignalingServer} from "../server/pulse-signaling.js";
import {createPulseInvite,connectPulseRoom,Lockstep} from "../src/index.js";
import {rtcFactory} from "./werift-adapter.mjs";
const sleep=ms=>new Promise(r=>setTimeout(r,ms)),n=Number(process.argv[2]||4),inject=process.argv[3]!=="clean";
const {server,stats}=createPulseSignalingServer({waitMs:1000});server.listen(0,"127.0.0.1");await once(server,"listening");const url="http://127.0.0.1:"+server.address().port,invite=createPulseInvite(n,{attempts:2});
let rooms=[],games=[],injected=false;
try{
 // Inject one failed edge constructor in the first attempt; keep every other proven link.
 // This is deterministic fault injection, not a physical NAT change.
 const results=await Promise.all(Array.from({length:n},(_,i)=>connectPulseRoom(invite,{signalingUrl:url,setupTransport:process.env.PULSE_SOCKET==="1"?"socket":"http",setupTimeout:120000,profiles:[{rtcFactory:inject&&i===0?(cfg)=>{if(!injected){injected=true;throw Error("injected one-edge factory failure")}return rtcFactory(cfg)}:rtcFactory,connectionTimeout:12000},{rtcFactory,gatherTimeout:10000,connectionTimeout:25000}]})));
 rooms=results;const setup=stats().requests;
 if(process.env.PULSE_SOCKET==="1"){assert.equal(stats().upgrades,n);assert.equal(stats().httpRequests,0);assert.equal(stats().socketFrames,setup);for(const r of rooms){assert.equal(r.connectionDiagnostics.socketUpgrades,1);assert.equal(r.connectionDiagnostics.setupHttpRequests,0)};for(let t=0;t<100&&stats().activeSockets>0;t++)await sleep(20);assert.equal(stats().activeSockets,0);console.log(JSON.stringify({phase:"setup-only-socket",upgrades:stats().upgrades,httpRequests:stats().httpRequests,socketFrames:stats().socketFrames,activeSocketsAfterCommit:stats().activeSockets}));}
 for(const r of rooms){assert(r.ready);assert.equal(r.connectedPeers.length,n-1);assert.equal(r.connectionDiagnostics.attempts.length,inject?2:1);const result=await r.stats();assert(Object.values(result.pairs).every(x=>x.connected&&!x.relayed));for(const [peer,l] of Object.entries(result.pairs)){const retained=r.connectionDiagnostics.attempts.at(-1).pairs.find(x=>x.seat===r.roster.indexOf(peer)+1).retained;assert.equal(r.link(peer).initiator,inject&&!retained?r.id>peer:r.id<peer)}}
 const retainedEdges=rooms.reduce((n,r)=>n+r.connectionDiagnostics.attempts.at(-1).retainedPaths,0)/2;assert.equal(retainedEdges,inject?n*(n-1)/2-1:0);
 console.log(JSON.stringify({retainedEdges,newEdgesOnFinalAttempt:n*(n-1)/2-retainedEdges,phase:"connected",players:n,links:n*(n-1)/2,setupRequests:setup,perClient:rooms.map(r=>r.signalingRequests),attempts:rooms.map(r=>r.connectionDiagnostics.attempts.map(a=>({ok:a.ok,reason:a.reason,pairCount:a.pairs.length}))),directOnly:true}));
 await new Promise(resolve=>{server.close(resolve);server.closeAllConnections()});
 // Inverted initiation must remain compatible with in-band renegotiation.
 if(n>=3){const r=rooms[0],peer=r.connectedPeers[0];const remote=rooms.find(x=>x.id===peer),offerer=r.link(peer).initiator?r:remote;let stop;const repaired=new Promise((resolve,reject)=>{const t=setTimeout(()=>{stop?.();reject(Error("repair event timed out"))},15000);stop=offerer.on("repaired",d=>{clearTimeout(t);stop();resolve(d)})});const p=await r.restartPeer(peer);await repaired;await Promise.all([r.link(peer).waitConnected(20000),remote.link(r.id).waitConnected(20000)]);assert(r.link(peer).connected);console.log(JSON.stringify({phase:"repair",role:r.link(peer).initiator?"offerer":"answerer",result:p,gameSignaling:stats().requests-setup}))}
 for(const r of rooms)games.push(new Lockstep(r,{initialState:{v:0},reduce:(s,inputs)=>({v:s.v+inputs.reduce((a,b)=>a+b,0)}),gameId:"pulse-local",hashEvery:10}));
 for(let t=0;t<300&&!games.every(g=>g.ready);t++){games.forEach(g=>g.poll());await sleep(10)}
 assert(games.every(g=>g.ready));for(let f=1;f<=100;f++){const done=new Set();for(let t=0;t<400&&done.size<n;t++){games.forEach((g,i)=>{g.poll();if(!done.has(i)&&g.submit(i+1))done.add(i)});if(done.size<n)await sleep(5)}assert.equal(done.size,n);await sleep(10)}
 for(let t=0;t<500&&!games.every(g=>g.confirmedFrame===100&&g.stats.hashMatches>=10*(n-1));t++){games.forEach(g=>g.poll());await sleep(10)}
 assert(games.every(g=>g.confirmedFrame===100&&!g.failed&&g.state.v===100*n*(n+1)/2));assert.equal(stats().requests,setup);console.log(JSON.stringify({phase:"game",players:n,frames:100,hashMatches:games.reduce((a,g)=>a+g.stats.hashMatches,0),statesEqual:true,gameSignalRequests:0}));
}catch(e){console.error(e);if(e.diagnostics)console.error(JSON.stringify(e.diagnostics).slice(0,10000));process.exitCode=1}finally{games.forEach(g=>g.close());rooms.forEach(r=>r.close());if(server.listening){server.close();server.closeAllConnections()}}
