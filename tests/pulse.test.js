import test from "node:test";
import assert from "node:assert/strict";
import {PulseCoordinator} from "../src/pulse-coordinator.js";
import {PulseSignalObject,routePulseEdge} from "../server/pulse-edge.js";
const A="A".repeat(22),B="B".repeat(22),C="C".repeat(22),auth="D".repeat(43),token=k=>k[0].repeat(43),at=100;
const member=peerId=>({peerId,memberToken:token(peerId)});
const join=(core,k,n=3)=>core.apply("join",auth,{...member(k),capacity:n,attempts:2},at);
const push=(core,k,batch,messages=[],vote=null,attempt=0,proved)=>core.apply("push",auth,{...member(k),attempt,batch,messages,vote,proved},at);
const pull=(core,k,cursor=0,waitOutcome=false,attempt=0)=>core.apply("pull",auth,{...member(k),attempt,cursor,waitOutcome},at);
const msg=(to,seq,sealed="abc.def")=>({to,seq,sealed});
test("one pair exchanges descriptors before other pair publishes; exact replay not duplicated",()=>{
 const c=new PulseCoordinator();join(c,A);join(c,B);assert.deepEqual(join(c,C).roster,[A,B,C]);
 assert.deepEqual(push(c,A,1,[msg(B,1)]),{ack:1});
 const first=pull(c,B);assert.equal(first.cursor,1);assert.deepEqual(first.messages,[{from:A,seq:1,sealed:"abc.def"}]);assert.equal(pull(c,C),null);
 assert.deepEqual(push(c,A,1,[msg(B,1)]),{ack:1});assert.equal(pull(c,B,1),null);
 assert.throws(()=>push(c,A,1,[msg(B,2)]),/replay mismatch/);
 push(c,B,1,[msg(A,1)]);assert.equal(pull(c,A).messages[0].from,B);
 push(c,A,2,[msg(B,2),msg(B,3)]);assert.deepEqual(pull(c,B,1).messages.map(m=>m.seq),[2,3]);
});
test("bounded candidate mailbox rejects foreign recipients, wrong auth, excessive bytes and batches atomically",()=>{
 const c=new PulseCoordinator({maxBytes:1500,maxInbox:2});join(c,A,2);join(c,B,2);
 assert.throws(()=>push(c,A,1,[msg(B,1),msg(C,2)]),/invalid encrypted/);
 assert.equal(pull(c,B),null);
 assert.throws(()=>c.apply("push",auth,{peerId:A,memberToken:token(B),attempt:0,batch:1,messages:[],vote:null},at),/credential/);
 assert.throws(()=>push(c,A,2,[msg(B,1)]),/out of order/);
 assert.throws(()=>push(c,A,1,[msg(B,1,"a".repeat(1200)+".z")]),/budget/);
 push(c,A,1,[msg(B,1),msg(B,2)]);assert.throws(()=>push(c,A,2,[msg(B,3)]),/mailbox limit/);assert.equal(pull(c,B).messages.length,2);
});
test("partial failure preserves independent mailboxes; votes finish generation and stale replay safe",()=>{
 const c=new PulseCoordinator();join(c,A,2);join(c,B,2);
 push(c,A,1,[],false);assert.equal(pull(c,B),null);assert.equal(pull(c,A,0,true),null);
 push(c,B,1,[],false);assert.deepEqual(pull(c,A,0,true).outcome,{allReady:false,retry:true,attempt:0,keep:[]});
 assert.deepEqual(push(c,B,1,[],false),{ack:1});
 push(c,A,1,[],true,1);push(c,B,1,[],true,1);
 assert.deepEqual(pull(c,B,0,true,1).outcome,{allReady:true,retry:false,attempt:1,keep:[A]});assert(c.state.completed);
 assert.throws(()=>push(c,A,2,[],false,1),/finished/);
});
test("bounded request budget and TTL",()=>{
 const c=new PulseCoordinator({ttlMs:20,maxRequests:2});join(c,A,2);join(c,B,2);assert.throws(()=>pull(c,A),/request budget/);assert.throws(()=>c.result("join",member(A),at+20),/expired/);
});
test("edge mailboxes survive re-instantiation and isolate per-recipient messages",async()=>{
 const store=new Map();let alarm;
 const storage={get:async k=>structuredClone(store.get(k)),put:async(k,v)=>store.set(k,structuredClone(v)),setAlarm:async x=>alarm=x,deleteAll:async()=>store.clear()};
 async function setup(){const ctx={storage,blockConcurrencyWhile:f=>ctx.ready=f()};const o=new PulseSignalObject(ctx);await ctx.ready;return o}
 const req=(stage,b)=>new Request("https://example.test/v3/rooms/"+"R".repeat(22)+"/"+stage,{method:"POST",headers:{"Content-Type":"application/json","Authorization":"Bearer "+auth,Origin:"https://example.test"},body:JSON.stringify(b)});
 let o=await setup();const [a,b]=await Promise.all([o.fetch(req("join",{...member(A),capacity:2,attempts:2})),o.fetch(req("join",{...member(B),capacity:2,attempts:2}))]);assert.equal(a.status,200);assert.equal(b.status,200);assert(alarm);
 assert.equal((await o.fetch(req("push",{...member(A),attempt:0,batch:1,messages:[msg(B,1)],vote:null}))).status,200);
 o=await setup();assert.deepEqual((await (await o.fetch(req("pull",{...member(B),attempt:0,cursor:0,waitOutcome:false}))).json()).messages,[{from:A,seq:1,sealed:"abc.def"}]);await o.alarm();assert.equal(store.size,0);
 let allocated=0;const env={PULSE_ROOMS:{idFromName(){allocated++}}};
 const wrong=new Request(req("join",{}).url,{method:"POST",headers:{Origin:"https://other.test",Authorization:"Bearer "+auth},body:"{}"});assert.equal(routePulseEdge(wrong,env).status,403);assert.equal(allocated,0)
});

test("only mutually proved edges survive retry; asymmetric claims cannot retain a path",()=>{const c=new PulseCoordinator();join(c,A);join(c,B);join(c,C);push(c,A,1,[],true,0,[B,C]);push(c,B,1,[],false,0,[A]);push(c,C,1,[],false,0,[]);assert.deepEqual(pull(c,A,0,true).outcome.keep,[B]);assert.deepEqual(pull(c,B,0,true).outcome.keep,[A]);assert.deepEqual(pull(c,C,0,true).outcome.keep,[]);});

test("SDP candidate reconciliation captures candidate after event coalescing without raw diagnostic disclosure",async()=>{
 const {PeerLink}=await import("../src/peer.js");
 class Fake extends EventTarget{
  constructor(){super();this.connectionState="new";this.iceConnectionState="new";this.iceGatheringState="complete";this.signalingState="stable";this.localDescription={sdp:"v=0\r\nm=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\na=mid:data\r\na=candidate:1 1 udp 1 192.0.2.1 9000 typ host\r\na=end-of-candidates\r\n"}}
  async getStats(){return new Map()}close(){}
 }
 const link=new PeerLink({rtcFactory:()=>new Fake()});
 const c=link.localCandidateSnapshot();assert.equal(c.length,1);assert.equal(c[0].sdpMid,"data");assert.equal(c[0].sdpMLineIndex,0);
 const diag=await link.diagnostics();assert(!JSON.stringify(diag).includes("192.0.2.1"));link.close();
});
