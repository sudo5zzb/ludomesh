import {createPeerInvite,joinPeerInvite,Lockstep} from "./public/sdk/index.js";
import {rtcFactory as nodeRtcFactory} from "../tests/werift-adapter.mjs";
import {initial,reduce} from "./public/physics.js";
const sleep=x=>new Promise(r=>setTimeout(r,x));
const a=await createPeerInvite({rtcFactory:nodeRtcFactory,iceServers:[]});
const b=await joinPeerInvite(a.invite,{rtcFactory:nodeRtcFactory,iceServers:[]});
await a.accept(b.answer);await Promise.all([a.link.waitConnected(),b.link.waitConnected()]);
function room(l,me,other){return {id:me,roster:["a","b"],on:(t,fn)=>t==="message"?l.on(t,(data,channel)=>fn({from:other,data,channel})):l.on(t,fn),send:(id,x,opts)=>l.send(x,opts),broadcast:(x,opts)=>({[other]:l.send(x,opts)})}}
const cfg={initialState:initial(),reduce,validateInput:x=>Number.isInteger(x)&&x>=-2&&x<=480,maxRollback:8,hashEvery:30,gameId:"orbital-pong-v1"};
const x=new Lockstep(room(a.link,"a","b"),cfg),y=new Lockstep(room(b.link,"b","a"),cfg);
try{
 for(let t=0;t<500&&(!x.ready||!y.ready);t++){x.poll();y.poll();await sleep(10)}
 if(!x.ready||!y.ready)throw Error("initial sync failed");
 for(let i=1;i<=240;i++){for(const [e,v] of [[x,240],[y,390]]){while(!e.submit(v)){x.poll();y.poll();await sleep(10)}}await sleep(15);x.poll();y.poll()}
 for(let t=0;t<500&&(x.confirmedFrame<240||y.confirmedFrame<240);t++){x.poll();y.poll();await sleep(10)}
 const aa=await a.link.stats(),bb=await b.link.stats();console.log(JSON.stringify({a:x.stats,b:y.stats,stateA:x.state,stateB:y.state,direct:!aa.relayed&&!bb.relayed,rtcA:aa,rtcB:bb},null,2));
 if(x.confirmedFrame!==240||y.confirmedFrame!==240||JSON.stringify(x.state)!==JSON.stringify(y.state)||x.failed||y.failed)throw Error("sync not complete");
}finally{x.close();y.close();a.link.close();b.link.close()}
