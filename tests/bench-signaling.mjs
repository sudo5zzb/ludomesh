import {fork} from "node:child_process";
import {createSignalingServer} from "../server/signaling.js";
import {once} from "node:events";
import {id,b64,bytes} from "../src/util.js";
if(process.argv[2]==="backend"){
 const s=createSignalingServer({waitMs:15000,rateLimit:10000,maxPending:512});s.server.listen(0,"127.0.0.1");await once(s.server,"listening");
 const start=process.cpuUsage(),mem=process.memoryUsage().rss;process.send({port:s.server.address().port,initialRss:mem});
 process.on("message",m=>{if(m==="stats")process.send({stats:s.stats(),memory:process.memoryUsage(),cpu:process.cpuUsage(start),initialRss:mem});if(m==="stop"){s.server.close();s.server.closeAllConnections();process.exit();}});
}else{
 const p=fork(new URL(import.meta.url),["backend"],{stdio:["ignore","ignore","inherit","ipc"]});const [backend]=await once(p,"message");const base="http://127.0.0.1:"+backend.port;
 const all=Array.from({length:64},()=>({room:id(),auth:b64(bytes(32)),players:Array.from({length:4},()=>({peerId:id(),memberToken:b64(bytes(32))})).sort((a,b)=>a.peerId<b.peerId?-1:1)}));
 const pfx=b64(bytes(12))+"."+b64(bytes(2048));let count=0;
 async function send(r,m,stage,data){count++;const res=await fetch(base+"/v1/rooms/"+r.room+"/"+stage,{method:"POST",headers:{"content-type":"application/json",authorization:"Bearer "+r.auth},body:JSON.stringify({...m,...data})});if(!res.ok||res.status===202)throw Error("setup failure "+res.status);return res.json();}
 const t=performance.now();try{
  await Promise.all(all.map(async r=>{await Promise.all(r.players.map(m=>send(r,m,"join",{capacity:4})));await Promise.all(r.players.map(m=>send(r,m,"offer",{messages:r.players.filter(x=>x.peerId>m.peerId).map(x=>({to:x.peerId,sealed:pfx}))})));await Promise.all(r.players.map(m=>send(r,m,"answer",{messages:r.players.filter(x=>x.peerId<m.peerId).map(x=>({to:x.peerId,sealed:pfx}))})));}));
  const wallMs=performance.now()-t;p.send("stats");const [stats]=await once(p,"message");console.log(JSON.stringify({rooms:64,members:256,httpRequests:count,wallMs,opaqueSignalBytesEach:pfx.length,...stats,syntheticSetupOnly:true}));
 }finally{p.send("stop");await once(p,"exit");}
}
