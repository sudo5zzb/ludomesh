import http from "node:http";import assert from "node:assert/strict";import {once} from "node:events";
import {createPulseSignaling} from "../server/pulse-signaling.js";
import {createPulseInvite,connectPulseRoom} from "../src/index.js";import {rtcFactory} from "./werift-adapter.mjs";
const signal=createPulseSignaling({waitMs:1000});const server=http.createServer(async(req,res)=>{if(!await signal.api(req,res)){res.writeHead(404);res.end()}});
// Simulate an HTTP-only coordinator or network that refuses WS upgrade.
server.on("upgrade",(_,socket)=>{socket.write("HTTP/1.1 426 Upgrade Required\r\nConnection: close\r\n\r\n");socket.destroy()});
server.listen(0,"127.0.0.1");await once(server,"listening");let rooms=[];
try{const invite=createPulseInvite(2,{attempts:1});rooms=await Promise.all([0,1].map(()=>connectPulseRoom(invite,{signalingUrl:"http://127.0.0.1:"+server.address().port,setupTransport:"socket",rtcFactory,profiles:[{iceServers:[],connectionTimeout:12000}]})));
 assert(rooms.every(r=>r.ready&&r.connectionDiagnostics.socketUpgrades===1&&r.connectionDiagnostics.setupHttpRequests>0&&r.connectionDiagnostics.events.some(e=>e.event==="setup-transport-fallback")));
 const count=signal.stats().requests;await new Promise(r=>{server.close(r);server.closeAllConnections()});const data=new Promise(r=>rooms[1].on("message",m=>r(m.data)));assert(rooms[0].send(rooms[1].id,"fallback-success"));assert.equal(await data,"fallback-success");assert.equal(signal.stats().requests,count);
 console.log(JSON.stringify({socketRejected:true,httpFallback:true,direct:true,gameSignalRequests:0,httpCalls:count}))
}finally{rooms.forEach(r=>r.close());signal.close();if(server.listening){server.close();server.closeAllConnections()}}
