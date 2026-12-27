import {rtcFactory} from "./werift-adapter.mjs";
const {createPeerInvite,joinPeerInvite}=await import("../src/index.js");
const h=await createPeerInvite({rtcFactory}),j=await joinPeerInvite(h.invite,{rtcFactory});await h.accept(j.answer);await Promise.all([h.link.waitConnected(),j.link.waitConnected()]);
const received=new Promise(r=>j.link.on("message",(d,ch)=>r({d,ch})));
console.log("connected",await h.link.stats(),await j.link.stats());
if(!h.link.send("hello"))throw Error("send failed");
console.log("received",await received);
h.link.close();j.link.close();
