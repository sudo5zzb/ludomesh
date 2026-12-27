import test from "node:test";
import assert from "node:assert/strict";
import {AdaptiveCoordinator} from "../src/adaptive-coordinator.js";
import {candidateShape,summarizeSdp,summarizeRtcStats,classifyIce,safeStunUrl} from "../src/ice-diagnostics.js";
import {createAdaptiveInvite,connectAdaptiveRoom} from "../src/index.js";
const key=(c,n)=>c.repeat(n),ids=[key("A",22),key("B",22)],auth=key("Z",43),tokens=[key("X",43),key("Y",43)];
const b=(i,extra={})=>({peerId:ids[i],memberToken:tokens[i],...extra}),sig=(to)=>({to,sealed:"abc.def"});
test("candidate diagnostics only export type, transport and family; never addresses or SDP",()=>{
 const a="a=candidate:0 1 UDP 211 203.0.113.24 52204 typ srflx raddr 192.168.1.1 rport 54321";
 assert.deepEqual(candidateShape(a),{type:"srflx",protocol:"udp",family:"ipv4"});
 assert.deepEqual(summarizeSdp(a+"\r\na=candidate:1 1 TCP 44 abc.local 9 typ host\r\na=ice-pwd:secret"),{"srflx/udp/ipv4":1,"host/tcp/mdns":1});
 assert.equal(safeStunUrl("stun:203.0.113.55:3478"),"stun:<address>:3478");
 const rtc=summarizeRtcStats(new Map([[1,{type:"local-candidate",address:"2001:db8::2",port:99,candidateType:"host",protocol:"udp"}],[2,{type:"candidate-pair",state:"failed",requestsSent:4,responsesReceived:0}]]));
 assert.equal(rtc.local["host/udp/ipv6"],1);assert.equal(rtc.pairs.checksSent,4);
 assert.equal(classifyIce({localSdp:{"host/udp/ipv4":1},remoteSdp:{"host/udp/ipv4":1},configuredServers:[{slot:1}],stunErrors:[{code:701}],rtc}),"STUN_UNREACHABLE_OR_NO_REFLEXIVE_PATH");
 const js=JSON.stringify(rtc);assert(!js.includes("2001:db8")&&!js.includes("203.0.113")&&!js.includes("secret"));
});
test("one failed participant releases pending offer and both vote before rotated retry",()=>{
 const c=new AdaptiveCoordinator();
 assert.equal(c.apply("join",auth,b(0,{capacity:2,attempts:2})),null);
 assert.deepEqual(c.apply("join",auth,b(1,{capacity:2,attempts:2})).roster,ids);
 assert.equal(c.apply("offer",auth,b(0,{attempt:0,messages:[sig(ids[1])]})),null);
 assert.equal(c.apply("verify",auth,b(1,{attempt:0,ok:false})),null);
 assert.deepEqual(c.result("offer",b(0,{attempt:0})),{aborted:true});
 assert.deepEqual(c.apply("verify",auth,b(0,{attempt:0,ok:false})),{allReady:false,retry:true,attempt:0});
 assert.deepEqual(c.result("verify",b(1,{attempt:0})),{allReady:false,retry:true,attempt:0});
 assert.throws(()=>c.apply("offer",auth,b(0,{attempt:1,messages:[sig(ids[1])]})),/message count/);
 assert.equal(c.apply("offer",auth,b(0,{attempt:1,messages:[]})),null);
 assert.deepEqual(c.apply("offer",auth,b(1,{attempt:1,messages:[sig(ids[0])]})),{messages:[]});
 assert.equal(c.result("offer",b(0,{attempt:1})).messages[0].from,ids[1]);
 assert.equal(c.apply("answer",auth,b(1,{attempt:1,messages:[]})),null);
 assert.deepEqual(c.apply("answer",auth,b(0,{attempt:1,messages:[sig(ids[1])]})),{messages:[]});
 assert.equal(c.apply("verify",auth,b(1,{attempt:1,ok:true})),null);
 assert.deepEqual(c.apply("verify",auth,b(0,{attempt:1,ok:true})),{allReady:true,retry:false,attempt:1});
 assert.equal(c.state.completed,true);
 assert.throws(()=>c.apply("verify",auth,b(1,{attempt:1,ok:false})),/vote already submitted/);
});
test("reject incorrect credentials, future attempts, recipients and premature positive votes",()=>{
 const c=new AdaptiveCoordinator();c.apply("join",auth,b(0,{capacity:2,attempts:2}));c.apply("join",auth,b(1,{capacity:2,attempts:2}));
 assert.throws(()=>c.apply("offer",key("Q",43),b(0,{attempt:0,messages:[sig(ids[1])]})),/credential/);
 assert.throws(()=>c.apply("offer",auth,b(0,{attempt:1,messages:[]})),/invalid attempt/);
 assert.throws(()=>c.apply("offer",auth,b(0,{attempt:0,messages:[sig(ids[0])]})),/recipients/);
 assert.throws(()=>c.apply("verify",auth,b(0,{attempt:0,ok:true})),/incomplete/);
 assert.throws(()=>c.apply("answer",auth,b(1,{attempt:0,messages:[sig(ids[0])]})),/offers not complete/);
 c.apply("leave",auth,b(1));assert.throws(()=>c.result("join",b(0)),/cancelled/);
});
test("bounded retry budget, no third attempt, immutable outcomes",()=>{
 const c=new AdaptiveCoordinator();c.apply("join",auth,b(0,{capacity:2,attempts:1}));c.apply("join",auth,b(1,{capacity:2,attempts:1}));c.apply("verify",auth,b(0,{attempt:0,ok:false}));const outcome=c.apply("verify",auth,b(1,{attempt:0,ok:false}));assert.deepEqual(outcome,{allReady:false,retry:false,attempt:0});assert.throws(()=>c.apply("offer",auth,b(0,{attempt:1,messages:[]})),/invalid attempt/);
});
test("invite limits and direct-only RTC profile validation",async()=>{
 assert.throws(()=>createAdaptiveInvite(17),/capacity/);assert.throws(()=>createAdaptiveInvite(2,{attempts:4}),/attempts/);await assert.rejects(()=>connectAdaptiveRoom(createAdaptiveInvite(),{signalingUrl:"http://remote.test"}),/HTTPS/);
});
