import test from "node:test";import assert from "node:assert/strict";import {AdaptiveSignalObject,routeAdaptiveEdge} from "../server/adaptive-edge.js";
const id="R".repeat(22),auth="A".repeat(43),a="X".repeat(22),b="Y".repeat(22),tok1="B".repeat(43),tok2="C".repeat(43);
function storage(){const data=new Map();let expiry=null;return {data,get:async k=>structuredClone(data.get(k)),put:async(k,v)=>{data.set(k,structuredClone(v))},setAlarm:async exp=>{expiry=exp},deleteAll:async()=>data.clear(),alarm:()=>expiry}}
async function setup(store){const ctx={storage:store,blockConcurrencyWhile(f){this.ready=f()}};const o=new AdaptiveSignalObject(ctx);await ctx.ready;return o}
function req(stage,body,token=auth){return new Request("https://example.test/v2/rooms/"+id+"/"+stage,{method:"POST",headers:{"Content-Type":"application/json",Authorization:"Bearer "+token,Origin:"https://example.test"},body:JSON.stringify(body)})}
test("edge adapter retains roster and retry vote across object re-instantiation",async()=>{
 const store=storage();let o=await setup(store);
 const j1=o.fetch(req("join",{peerId:a,memberToken:tok1,capacity:2,attempts:2}));const j2=o.fetch(req("join",{peerId:b,memberToken:tok2,capacity:2,attempts:2}));const [r1,r2]=await Promise.all([j1,j2]);assert.equal(r1.status,200);assert.deepEqual((await r2.json()).roster,[a,b]);assert(store.alarm());
 const v1=o.fetch(req("verify",{peerId:a,memberToken:tok1,attempt:0,ok:false}));const v2=o.fetch(req("verify",{peerId:b,memberToken:tok2,attempt:0,ok:false}));assert.deepEqual(await (await v1).json(),{allReady:false,retry:true,attempt:0});assert.deepEqual(await (await v2).json(),{allReady:false,retry:true,attempt:0});
 o=await setup(store);const re=await o.fetch(req("verify",{peerId:b,memberToken:tok2,attempt:0,ok:false}));assert.equal((await re.json()).retry,true);
 const spoof=await o.fetch(req("offer",{peerId:a,memberToken:tok2,attempt:1,messages:[]}));assert.equal(spoof.status,403);
 await o.alarm();assert.equal(store.data.size,0);
});
test("edge guard drops cross-origin or malformed auth before allocation",async()=>{
 let calls=0;const env={ADAPTIVE_ROOMS:{idFromName(){calls++;return id},get(){return {fetch:()=>Response.json({ok:true})}}}};
 const request=new Request("https://example.test/v2/rooms/"+id+"/join",{method:"POST",headers:{Origin:"https://other.test",Authorization:"Bearer "+auth},body:"{}"});assert.equal(routeAdaptiveEdge(request,env).status,403);assert.equal(calls,0);
 assert.equal(routeAdaptiveEdge(req("join",{},"bad"),env).status,401);assert.equal(calls,0);
});
