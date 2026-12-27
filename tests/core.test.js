import test from "node:test";
import assert from "node:assert/strict";
import {Emitter,encrypt,decrypt,b64,bytes,id,hmac} from "../src/util.js";
import {createRoomInvite,connectRoom} from "../src/room.js";
import {Lockstep} from "../src/lockstep.js";
import {createSignalingServer} from "../server/signaling.js";
import {once} from "node:events";
function pair(){
 const roster=["a","b"],wire=[];const rooms=roster.map(p=>{const e=new Emitter();return {id:p,roster,on:e.on.bind(e),emit:e.emit.bind(e),send(to,data,opts){wire.push({from:p,to,data,channel:opts.channel});return true;},broadcast(data,opts){for(const to of roster)if(to!==p)wire.push({from:p,to,data,channel:opts.channel});return {}}};});
 function drain({dropFast=false,reverse=false}={}){let n=0;while(wire.length&&n++<10000){let m=reverse?wire.pop():wire.shift();if(dropFast&&m.channel==="fast")continue;rooms[roster.indexOf(m.to)].emit("message",m)}assert(n<10000);}
 return {rooms,wire,drain};
}
const conf={initialState:{sum:0},reduce:(s,a)=>({sum:s.sum+a.reduce((x,y)=>x+y,0)}),validateInput:x=>Number.isInteger(x)&&x>=0&&x<=5,maxRollback:8,hashEvery:4};
test("encrypted signaling binds direction, room and stage",async()=>{
 const secret=bytes(32),code=await encrypt(secret,"r/a/b/offer",{sdp:"x"});
 assert.deepEqual(await decrypt(secret,"r/a/b/offer",code),{sdp:"x"});
 await assert.rejects(decrypt(secret,"r/b/a/offer",code));
 await assert.rejects(decrypt(bytes(32),"r/a/b/offer",code));
 assert.equal((await hmac(secret,"auth")).length,43);
});
test("lockstep same result with loss, duplicates, reorder and rollback",()=>{
 const {rooms,drain}=pair();const a=new Lockstep(rooms[0],conf),b=new Lockstep(rooms[1],conf);drain();
 for(let f=0;f<100;f++){assert(a.submit(f%6));assert(b.submit((f+3)%6));drain({dropFast:f%2===0,reverse:f%3===0});a.poll();b.poll();drain();}
 assert.equal(a.confirmedFrame,100);assert.equal(b.confirmedFrame,100);assert.deepEqual(a.state,b.state);assert.deepEqual(a.view,a.state);assert.equal(a.failed,false);assert.equal(b.failed,false);assert.equal(a.stats.hashMatches,25);assert.equal(b.stats.hashMatches,25);a.close();b.close();
});
test("prediction horizon stalls instead of unbounded state",()=>{
 const {rooms,drain}=pair();const a=new Lockstep(rooms[0],conf), b=new Lockstep(rooms[1],conf);drain();
 for(let i=0;i<9;i++)assert(a.submit(1));
 assert.equal(a.submit(1),false);assert.equal(a.confirmedFrame,0);assert.equal(a.viewFrame,8);assert.equal(a.state.sum,0);a.close();b.close();
});
test("conflicting remote inputs stop commit",()=>{
 const {rooms,drain}=pair();const a=new Lockstep(rooms[0],conf),b=new Lockstep(rooms[1],conf);drain();a.submit(1);
 rooms[0].emit("message",{from:"b",data:JSON.stringify({zd:"lockstep1",gameId:"default",type:"input",inputs:[[1,2]]})});
 assert.equal(a.confirmedFrame,1);
 rooms[0].emit("message",{from:"b",data:JSON.stringify({zd:"lockstep1",gameId:"default",type:"input",inputs:[[1,3]]})});
 assert.equal(a.failed,true);assert.throws(()=>a.submit(1));a.close();b.close();
});
test("different deterministic states detected by hashes",()=>{
 const {rooms,drain}=pair();const a=new Lockstep(rooms[0],conf),b=new Lockstep(rooms[1],{...conf,initialState:{sum:1}});
 drain();
 assert(a.failed||b.failed);a.close();b.close();
});
test("room invite capacity, unsafe URLs",async()=>{
 assert.throws(()=>createRoomInvite(17));assert.throws(()=>createRoomInvite(1));await assert.rejects(connectRoom(createRoomInvite(2),{signalingUrl:"http://example.com"}),/HTTPS/);
});
async function fixture(opts,fn){const s=createSignalingServer(opts);s.server.listen(0,"127.0.0.1");await once(s.server,"listening");const base="http://127.0.0.1:"+s.server.address().port;try{await fn(s,base);}finally{await new Promise(r=>{s.server.close(r);s.server.closeAllConnections();});}}
function member(){return {peerId:id(),memberToken:b64(bytes(32))};}
async function post(base,room,stage,auth,b,headers={}){const res=await fetch(base+"/v1/rooms/"+room+"/"+stage,{method:"POST",headers:{"content-type":"application/json",authorization:"Bearer "+auth,...headers},body:JSON.stringify(b)});return [res.status,await res.json()];}
test("setup stage roster, exact recipients, retries immutable, no gameplay endpoint",async()=>fixture({waitMs:300},async(s,base)=>{
 const room=id(),auth=b64(bytes(32));const a=member(),b=member();const players=[a,b].sort((x,y)=>x.peerId<y.peerId?-1:1);const [lo,hi]=players;
 const joins=await Promise.all(players.map(x=>post(base,room,"join",auth,{...x,capacity:2})));
 assert(joins.every(([status])=>status===200));assert.deepEqual(joins[0][1].roster,players.map(x=>x.peerId));
 assert.equal((await post(base,room,"join",b64(bytes(32)),{...a,capacity:2}))[0],403);
 assert.equal((await post(base,room,"join",auth,{...a,memberToken:b64(bytes(32)),capacity:2}))[0],403);
 assert.equal((await post(base,room,"answer",auth,{...lo,messages:[]}))[0],409);
 const [o1,o2]=await Promise.all([post(base,room,"offer",auth,{...lo,messages:[{to:hi.peerId,sealed:"abc.def"}]}),post(base,room,"offer",auth,{...hi,messages:[]})]);
 assert.deepEqual(o2[1].messages,[{from:lo.peerId,sealed:"abc.def"}]);assert.equal(o1[0],200);
 assert.equal((await post(base,room,"offer",auth,{...lo,messages:[{to:hi.peerId,sealed:"ghi.jkl"}]}))[0],409);
 const [a1,a2]=await Promise.all([post(base,room,"answer",auth,{...lo,messages:[]}),post(base,room,"answer",auth,{...hi,messages:[{to:lo.peerId,sealed:"res.ans"}]})]);
 assert.deepEqual(a1[1].messages,[{from:hi.peerId,sealed:"res.ans"}]);assert.equal(a2[0],200);
 assert.equal((await fetch(base+"/v1/rooms/"+room+"/game",{method:"POST"})).status,404);
 assert.equal(s.stats().pending,0);
}));
test("pending room TTL, cancellation, memory and origin limits",async()=>fixture({waitMs:30,ttlMs:180,maxRooms:1,maxRoomBytes:8},async(s,base)=>{
 const room=id(),auth=b64(bytes(32)),a=member();
 assert.equal((await post(base,room,"join",auth,{...a,capacity:2},{origin:"https://unexpected.example"}))[0],403);
 assert.equal((await post(base,room,"join",auth,{...a,capacity:2}))[0],202);
 assert.equal((await post(base,id(),"join",auth,{...a,capacity:2}))[0],503);
 assert.equal((await post(base,room,"leave",auth,a))[0],200);
 const b=member(),c=member();const result=await Promise.all([post(base,room,"join",auth,{...b,capacity:2}),post(base,room,"join",auth,{...c,capacity:2})]);assert(result.every(r=>r[0]===200));
 const [lo,hi]=[b,c].sort((x,y)=>x.peerId<y.peerId?-1:1);
 assert.equal((await post(base,room,"offer",auth,{...lo,messages:[{to:hi.peerId,sealed:"abc.def"}]}))[0],413);
 await new Promise(r=>setTimeout(r,200));
 assert.equal((await post(base,room,"offer",auth,{...hi,messages:[]}))[0],404);
}));
test("ready barrier survives late-installed game listener",()=>{
 const {rooms,drain}=pair();const a=new Lockstep(rooms[0],conf);drain();
 assert.equal(a.ready,false);assert.equal(a.submit(1),false);
 const b=new Lockstep(rooms[1],conf);drain();
 assert(a.ready&&b.ready);a.submit(1);b.submit(2);drain();assert.equal(a.confirmedFrame,1);assert.deepEqual(a.state,b.state);a.close();b.close();
});
