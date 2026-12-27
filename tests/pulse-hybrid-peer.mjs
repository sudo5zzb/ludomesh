import {connectPulseRoom} from "../src/index.js";
import {rtcFactory} from "./werift-adapter.mjs";
const [url,invite]=process.argv.slice(2);let room,timer;
try{
 room=await connectPulseRoom(invite,{signalingUrl:url,setupTransport:process.env.PULSE_SOCKET==="1"?"socket":"http",profiles:[{iceServers:[],rtcFactory,connectionTimeout:25000}],setupTimeout:50000});
 room.on("message",({from,data})=>{if(data==="browser-challenge")room.send(from,"native-response",{channel:"reliable"})});
 console.log(JSON.stringify({ready:room.ready,proof:room.connectionDiagnostics.attempts[0].proofCount,requests:room.signalingRequests,upgrades:room.connectionDiagnostics.socketUpgrades,http:room.connectionDiagnostics.setupHttpRequests}));
 // Exit only after browser gets an echo; process stdin is a test harness control
 // channel, not network signaling.
 process.stdin.resume();await new Promise(resolve=>{timer=setTimeout(resolve,40000);process.stdin.once("data",resolve)});
}catch(e){console.log(JSON.stringify({ready:false,diagnostics:e.diagnostics}));process.exitCode=1}
finally{clearTimeout(timer);room?.close();process.stdin.pause()}
