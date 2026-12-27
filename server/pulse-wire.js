// Shared bounded websocket request adapter. No generic broadcast API.
import {ROOM_TOKEN,ROOM_ID} from "../src/adaptive-coordinator.js";
export const PULSE_SOCKET_ROUTE=/^\/v3\/rooms\/([A-Za-z0-9_-]{22})\/socket$/;
const stages=new Set(["join","push","pull","leave"]);
export function bindPulseSocket(socket,dispatch,onClose=()=>{}){
 let bound=null,last=0,pending=0,closed=false,firstTimer;const ac=new AbortController();
 const expire=setTimeout(()=>end(1000),180000);expire.unref?.();
 function end(code){if(closed)return;closed=true;clearTimeout(expire);clearTimeout(firstTimer);ac.abort();try{socket.close(code)}catch{}onClose()}
 firstTimer=setTimeout(()=>{if(!bound)end(1008)},10000);firstTimer.unref?.();
 socket.addEventListener("close",()=>end(1000),{once:true});
 socket.addEventListener("error",()=>end(1011),{once:true});
 socket.addEventListener("message",async e=>{
  if(closed)return;
  let m;try{if(typeof e.data!=="string"||e.data.length>500000)throw Error();m=JSON.parse(e.data)}catch{end(1003);return}
  if(!Number.isInteger(m.id)||m.id<=last||m.id>2048||!stages.has(m.stage)||!ROOM_TOKEN.test(m.auth||"")||!ROOM_ID.test(m.body?.peerId||"")||!ROOM_TOKEN.test(m.body?.memberToken||"")||pending>=4){end(1008);return}
  if(!bound){if(m.stage!=="join"){end(1008);return}bound={auth:m.auth,peer:m.body.peerId,token:m.body.memberToken};clearTimeout(firstTimer)}
  if(m.auth!==bound.auth||m.body.peerId!==bound.peer||m.body.memberToken!==bound.token){end(1008);return}
  last=m.id;pending++;
  try{let result;try{result=await dispatch(m.stage,m.auth,m.body,ac.signal)}catch(e){result={status:e.status||500,data:{error:e.status?e.message:"internal signaling error"}}}
   if(!closed){const wire=JSON.stringify({id:m.id,...result});if(wire.length>500000){end(1009);return}socket.send(wire)}
  }catch{end(1011)}finally{pending--}
 });
 return ()=>end(1000);
}
