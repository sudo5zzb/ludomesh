import test from "node:test";import assert from "node:assert/strict";
import {createSocket} from "node:dgram";import {once} from "node:events";
import {discoverUdpMapping,classifyMappingEvidence} from "../src/nat-probe.js";
const COOKIE=0x2112a442;
async function fake(port){
 const s=createSocket("udp4"),seen=[];s.on("message",(b,r)=>{seen.push(r.port);const reply=Buffer.alloc(32);reply.writeUInt16BE(0x0101,0);reply.writeUInt16BE(12,2);reply.writeUInt32BE(COOKIE,4);b.copy(reply,8,8,20);reply.writeUInt16BE(0x20,20);reply.writeUInt16BE(8,22);reply[25]=1;reply.writeUInt16BE(port^(COOKIE>>>16),26);reply.writeUInt32BE((0xcb007101^COOKIE)>>>0,28);s.send(reply,r.port,r.address)});
 s.bind(0,"127.0.0.1");await once(s,"listening");return {s,seen,port:s.address().port}
}
test("same actual UDP socket measures two destinations without exporting addresses",async()=>{
 const a=await fake(40001),b=await fake(40002);
 try{
  const r=await discoverUdpMapping({destinations:[{host:"127.0.0.1",port:a.port},{host:"127.0.0.1",port:b.port}],timeoutMs:500});
  assert.equal(r.mapping,"DESTINATION_DEPENDENCE_OBSERVED");assert.equal(r.reachableDestinations,2);assert.equal(r.filtering,"NOT_TESTED");
  assert.equal(new Set([...a.seen,...b.seen]).size,1);assert.equal(a.seen.length,2);assert.equal(b.seen.length,2);assert(!JSON.stringify(r).includes("127.0.0.1"));assert(!JSON.stringify(r).includes("40001"));
 }finally{a.s.close();b.s.close()}
});
test("same answer across destinations is weaker evidence, not NAT or reachability proof",()=>{
 const r=classifyMappingEvidence([{address:"a",first:"m",second:"m"},{address:"b",first:"m",second:"m"}]);assert.equal(r.mapping,"SAME_MAPPING_OBSERVED_ACROSS_ADDRESSES");assert.equal(r.remoteReachability,"NOT_TESTED");
 assert.equal(classifyMappingEvidence([{address:"a",first:"m",second:"n"}]).mapping,"MAPPING_CHANGED_ON_REPEAT");
 assert.equal(classifyMappingEvidence([{address:"a",first:"m",second:null}]).mapping,"INSUFFICIENT_OBSERVATIONS");
});
