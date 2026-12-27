import {rtcFactory} from "./werift-adapter.mjs";
import {connectRoom,Lockstep} from "../src/index.js";
let room,game,dropCount=0;
process.on("message",async m=>{
 try{
  if(m.kind==="setup"){
   const start=performance.now();room=await connectRoom(m.invite,{signalingUrl:m.url,setupTimeout:90000,rtcFactory});
   const s=await room.stats();process.send({kind:"ready",id:room.id,roster:room.roster,requests:s.signalingRequests,connectionCount:s.connectedPeers.length,relayed:Object.values(s.pairs).some(p=>p.relayed),setupMs:performance.now()-start});
  }
  if(m.kind==="repair"){const s=performance.now();const res=await room.restartPeer(m.peer);process.send({kind:"repaired",res,timeMs:performance.now()-s});}
  if(m.kind==="play"){
   const seat=room.roster.indexOf(room.id),n=room.roster.length;
   const wrapped={id:room.id,roster:room.roster,on:(...a)=>room.on(...a),send:(...a)=>room.send(...a),broadcast:(data,opts)=>{
      // Inject application-level fast-channel drops only; reliable repair remains real SCTP.
      if(opts?.channel==="fast"&&((++dropCount*17+seat*11)%100)<m.fastDrop)return Object.fromEntries(room.connectedPeers.map(x=>[x,false]));
      return room.broadcast(data,opts);
   }};
   game=new Lockstep(wrapped,{initialState:{positions:Array(n).fill(0)},reduce:(s,inputs)=>({positions:s.positions.map((x,i)=>(x+inputs[i])%4096)}),hashEvery:30,maxRollback:8,validateInput:i=>Number.isInteger(i)&&i>=0&&i<6});
   game.on("desync",e=>process.send({kind:"desync",e}));let submitted=0;const begin=performance.now();let next=begin;const deadline=begin+m.frames*m.period+15000;let stalls=0;const commitDelays=[];
   let last=0;
   while(performance.now()<deadline){
    const now=performance.now();
    if(submitted<m.frames&&now>=next){if(game.submit((seat*3+(submitted+1)*7)%6)){submitted++;next=Math.max(next+m.period,now);}else stalls++;}
    game.poll();while(last<game.confirmedFrame){last++;commitDelays.push(Math.max(0,performance.now()-begin-(last-1)*m.period));}
    if(game.confirmedFrame===m.frames){await new Promise(r=>setTimeout(r,500));game.poll();break;}
    if(game.failed)break;await new Promise(r=>setTimeout(r,2));
   }
   const expected=Array.from({length:n},(_,i)=>{let s=0;for(let j=1;j<=m.frames;j++)s=(s+(i*3+j*7)%6)%4096;return s;});
   const stats=game.stats;const transport=await room.stats();
   commitDelays.sort((a,b)=>a-b);
   process.send({kind:"result",id:room.id,seat,stats,state:game.state,expected,equal:JSON.stringify(game.state.positions)===JSON.stringify(expected),stalls,
       elapsedMs:performance.now()-begin,confirmLagP95Ms:commitDelays[Math.ceil(commitDelays.length*.95)-1]??null,
       relayed:Object.values(transport.pairs).some(x=>x.relayed),requests:transport.signalingRequests,
       pairBytesSent:Object.values(transport.pairs).reduce((a,p)=>a+(p.bytesSent||0),0)});
  }
  if(m.kind==="close"){game?.close();room?.close();process.send({kind:"closed"});setTimeout(()=>process.exit(0),100);}
 }catch(e){process.send({kind:"error",error:e.stack});}
});
