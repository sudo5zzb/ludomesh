import {fork} from "node:child_process";
import {once} from "node:events";
import {createSignalingServer} from "../server/signaling.js";
import {createRoomInvite} from "../src/room.js";
const n=Number(process.argv[2]||10),frames=Number(process.argv[3]||120),period=Number(process.argv[4]||50);
const signal=createSignalingServer({waitMs:5000});signal.server.listen(0,"127.0.0.1");await once(signal.server,"listening");const url="http://127.0.0.1:"+signal.server.address().port;
let ps=[], inbox=new Map();
function wait(p,kind,ms=120000){return new Promise((resolve,reject)=>{const timer=setTimeout(()=>{cleanup();reject(Error("timeout waiting "+kind));},ms);const check=m=>{if(m.kind==="error"||m.kind==="desync"){cleanup();reject(Error(JSON.stringify(m)));}else if(m.kind===kind){cleanup();resolve(m);}};const cleanup=()=>{clearTimeout(timer);p.off("message",check);p.off("exit",exit);};const exit=(c)=>{cleanup();reject(Error("worker exited "+c))};p.on("message",check);p.on("exit",exit);});}
try{
 const invite=createRoomInvite(n);for(let i=0;i<n;i++){const p=fork(new URL("./room-worker.mjs",import.meta.url),[],{stdio:["ignore","ignore","inherit","ipc"]});ps.push(p);}
 const readyPromises=ps.map(p=>wait(p,"ready"));for(const p of ps)p.send({kind:"setup",invite,url});
 const ready=await Promise.all(readyPromises);console.log(JSON.stringify({phase:"ready",players:n,links:n*(n-1)/2,allDirect:ready.every(r=>!r.relayed&&r.connectionCount===n-1),requests:ready.map(x=>x.requests),setupMaxMs:Math.max(...ready.map(x=>x.setupMs)),server:signal.stats()}));
 if(!ready.every(x=>x.connectionCount===n-1&&!x.relayed))throw Error("links incomplete");
 const requestCount=signal.stats().requests;await new Promise(r=>{signal.server.close(r);signal.server.closeAllConnections()});
 console.log(JSON.stringify({phase:"signaling stopped",requests:requestCount}));
 if(n>=3){const ordered=[...ready].sort((a,b)=>a.id<b.id?-1:1);const i=ready.indexOf(ordered[0]);const p=ps[i];const w=wait(p,"repaired",30000);p.send({kind:"repair",peer:ordered[1].id});const res=await w;console.log(JSON.stringify({phase:"in-band ICE restart",...res}));}
 const results=ps.map(p=>wait(p,"result",frames*period+30000));for(const p of ps)p.send({kind:"play",frames,period,fastDrop:25});
 const all=await Promise.all(results);for(const r of all)console.log(JSON.stringify(r));
 const ok=all.every(x=>x.stats.confirmedFrame===frames&&x.equal&&x.stats.hashMismatches===0&&x.stats.conflicts===0&&!x.relayed&&x.requests>=3&&x.requests<=8);
 console.log(JSON.stringify({phase:"complete",players:n,frames,period,ok,allStatesEqual:new Set(all.map(x=>JSON.stringify(x.state))).size===1,
 serverStoppedBeforeGame:true,setupRequests:requestCount,idealSetupRequests:n*3,setupBudgetExceeded:all.some(x=>x.requests>3),gameSignalingRequests:0,fastChannelInjectedDropPercent:25,proofType:"actual loopback UDP WebRTC via optional Werift implementation",maxConfirmLagP95Ms:Math.max(...all.map(x=>x.confirmLagP95Ms)),hashMatches:all.reduce((a,x)=>a+x.stats.hashMatches,0)}));
 if(!ok)throw Error("game mismatch");
}finally{for(const p of ps){try{p.send({kind:"close"});}catch{}}await new Promise(r=>setTimeout(r,300));for(const p of ps)p.kill();if(signal.server.listening){signal.server.close();signal.server.closeAllConnections();}}
