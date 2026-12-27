import http from "node:http";
import {once} from "node:events";
import {RoomSignal} from "./worker.mjs";
import {createRoomInvite,connectRoom,Lockstep} from "./public/sdk/index.js";
import {rtcFactory} from "../tests/werift-adapter.mjs";
import {initial,reduce,autoInput} from "./public/arena-physics.js";
const rooms=new Map();
function get(id){if(!rooms.has(id)){const data=new Map(),state={storage:{get:async k=>structuredClone(data.get(k)),put:async(k,v)=>data.set(k,structuredClone(v)),setAlarm:async()=>{},deleteAll:async()=>data.clear()},blockConcurrencyWhile(f){this.init=f()}};const obj=new RoomSignal(state);rooms.set(id,{obj,state})}return rooms.get(id)}
let requests=0;const server=http.createServer(async(req,res)=>{try{requests++;const id=req.url.split("/")[3],parts=[];for await(const x of req)parts.push(x);const {obj,state}=get(id);await state.init;const result=await obj.fetch(new Request("http://127.0.0.1"+req.url,{method:req.method,headers:req.headers,body:Buffer.concat(parts)}));res.writeHead(result.status,{"content-type":"application/json"});res.end(await result.text())}catch(e){res.writeHead(500);res.end(JSON.stringify({error:e.message}))}});
server.listen(0,"127.0.0.1");await once(server,"listening");const url="http://127.0.0.1:"+server.address().port;const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const n=Number(process.argv[2]||4),frames=Number(process.argv[3]||180);
let clients=[],engines=[];
try{const code=createRoomInvite(n);
 const results=await Promise.all(Array.from({length:n},()=>connectRoom(code,{signalingUrl:url,rtcFactory,setupTimeout:120000,connectionTimeout:45000})));clients=results;
 const setup=requests;server.close();server.closeAllConnections();
 console.log(JSON.stringify({phase:"connected",players:n,links:clients.reduce((a,r)=>a+r.connectedPeers.length,0)/2,requests:setup,perClient:clients.map(r=>r.signalingRequests)}));
 for(const r of clients){const wrap={id:r.id,roster:r.roster,on:(...x)=>r.on(...x),send:(id,d,o)=>o?.channel==="fast"&&Math.random()<.25?true:r.send(id,d,o),broadcast:(d,o)=>Object.fromEntries(r.roster.filter(id=>id!==r.id).map(id=>[id,wrap.send(id,d,o)]))};engines.push(new Lockstep(wrap,{initialState:initial(n),reduce,validateInput:x=>Number.isInteger(x)&&x>=0&&x<=31,maxRollback:8,hashEvery:30,gameId:"arena-lab-1"}))}
 for(let t=0;t<300&&!engines.every(e=>e.ready);t++){engines.forEach(e=>e.poll());await sleep(20)}
 if(!engines.every(e=>e.ready))throw Error("not ready");
 for(let f=1;f<=frames;f++){const done=new Set();for(let t=0;t<400&&done.size<n;t++){engines.forEach((e,i)=>{e.poll();if(!done.has(i)&&e.submit(autoInput(e.view,clients[i].roster.indexOf(clients[i].id))))done.add(i)});if(done.size<n)await sleep(10)}if(done.size!==n)throw Error("stalled");await sleep(18)}
 for(let t=0;t<500&&!engines.every(e=>e.confirmedFrame===frames);t++){engines.forEach(e=>e.poll());await sleep(20)}
 const stats=engines.map(e=>e.stats),states=engines.map(e=>JSON.stringify(e.state)),allRTC=await Promise.all(clients.map(r=>r.stats()));
 const summary={players:n,frames,statesEqual:new Set(states).size===1,allConfirmed:stats.every(s=>s.confirmedFrame===frames),hashMatches:stats.reduce((a,s)=>a+s.hashMatches,0),conflicts:stats.reduce((a,s)=>a+s.conflicts+s.hashMismatches,0),direct:allRTC.every(s=>Object.values(s.pairs).every(x=>x.connected&&!x.relayed)),serverStoppedBeforeGame:true,gameSignalRequests:requests-setup,fastDropPercent:25};
 console.log(JSON.stringify(summary));if(!summary.statesEqual||!summary.allConfirmed||summary.conflicts||!summary.direct||summary.gameSignalRequests)throw Error("test failed");
}catch(e){console.error(e);process.exitCode=1}finally{engines.forEach(e=>e.close());clients.forEach(r=>r.close());if(server.listening){server.close();server.closeAllConnections()}}
