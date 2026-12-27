import test from "node:test";import assert from "node:assert/strict";import {once} from "node:events";
import {createPulseSignalingServer} from "../server/pulse-signaling.js";
import {PulseSetupSocket} from "../src/pulse-socket.js";
test("single ephemeral socket permits setup only; unknown game stage closes",async()=>{
 const {server,stats}=createPulseSignalingServer();server.listen(0,"127.0.0.1");await once(server,"listening");
 const url="ws://127.0.0.1:"+server.address().port+"/v3/rooms/"+"R".repeat(22)+"/socket";const ws=new WebSocket(url);
 try{await new Promise((res,rej)=>{ws.addEventListener("open",res,{once:true});ws.addEventListener("error",rej,{once:true})});const close=new Promise(res=>ws.addEventListener("close",res,{once:true}));ws.send(JSON.stringify({id:1,stage:"game",auth:"A".repeat(43),body:{peerId:"B".repeat(22),memberToken:"C".repeat(43)}}));assert.equal((await close).code,1008);assert.equal(stats().requests,0);assert.equal(stats().upgrades,1)}
 finally{ws.close();server.close();server.closeAllConnections()}
});
test("controller fallback does not expose credential via URL",async()=>{const url="ws://127.0.0.1:1/v3/rooms/"+"R".repeat(22)+"/socket";const s=new PulseSetupSocket(url,"SECRET");await assert.rejects(s.open());assert(s.disabled);assert(!s.url.includes("SECRET"));s.close()});
