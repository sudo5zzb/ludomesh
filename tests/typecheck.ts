import {createRoomInvite,connectRoom,createPeerInvite,joinPeerInvite,Lockstep,Room} from "../src/index.js";
async function demo(){
 const invite=createRoomInvite(2);const room:Room=await connectRoom(invite,{signalingUrl:"http://127.0.0.1:8787"});
 room.on("message",x=>console.log(x.from,x.data));
 room.broadcast("test",{channel:"fast"});
 const g=new Lockstep(room,{initialState:{x:0},reduce:(s,inputs)=>({x:s.x+inputs.reduce((a,b)=>a+b,0)})});
 g.submit(1);g.poll();g.state.x;g.close();room.close();
 const m=await createPeerInvite();const j=await joinPeerInvite(m.invite);await m.accept(j.answer);m.link.close();j.link.close();
}
void demo;

import {createAdaptiveInvite,connectAdaptiveRoom,probeDirectPaths,DirectConnectionError,type AdaptiveRoom,type ConnectionDiagnostics} from "../src/index.js";
const adaptiveInvite:string=createAdaptiveInvite(2,{attempts:2});
async function adaptiveTypecheck():Promise<ConnectionDiagnostics|null>{try{const room:AdaptiveRoom=await connectAdaptiveRoom(adaptiveInvite,{signalingUrl:"https://example.com",profiles:[{iceServers:[]},{gatherTimeout:15000}],onDiagnostic:e=>void e});await probeDirectPaths({profiles:[{iceServers:[]}]});return room.connectionDiagnostics}catch(e){return e instanceof DirectConnectionError?e.diagnostics:null}}
void adaptiveTypecheck;
