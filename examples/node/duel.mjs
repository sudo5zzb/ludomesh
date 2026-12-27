#!/usr/bin/env node
// Interactive Node CLI: independent device keys and UDP channels.
import readline from "node:readline";
import {nodeRtcFactory} from "../../src/node.js";
import {createPeerInvite,joinPeerInvite,createRoomInvite,connectRoom,Lockstep} from "../../src/index.js";
const args=process.argv.slice(2),mode=args.shift(),get=x=>{const i=args.indexOf(x);return i<0?null:args[i+1]},flag=x=>args.includes(x);
if(mode==="new"){console.log(createRoomInvite(Number(get("--capacity")||2)));process.exit();}
if(!["host","join","room"].includes(mode)){console.log("node examples/node/duel.mjs host|join|room [--invite CODE] [--url https://signal.example] [--stun stun:host:port] [--local]");process.exit(1);}
const rtcFactory=nodeRtcFactory(flag("--local")?{additionalHostAddresses:["127.0.0.1"],ipv6:false}:{});
const stun=get("--stun");const options={rtcFactory,iceServers:stun?[{urls:stun}]:[]};
const io=readline.createInterface({input:process.stdin,output:process.stdout,terminal:process.stdin.isTTY});
const lineQueue=[];let waiter;io.on("line",s=>{if(waiter){const w=waiter;waiter=null;w(s);}else lineQueue.push(s);});const line=()=>lineQueue.length?Promise.resolve(lineQueue.shift()):new Promise(r=>waiter=r);
let room,game,timer;const close=()=>{clearInterval(timer);game?.close();room?.close();io.close();};process.on("SIGINT",()=>{close();process.exit(0);});
function pair(link,role){const me=role?"b":"a",other=role?"a":"b";return {id:me,roster:["a","b"],on:(type,fn)=>link.on(type,(d,c)=>type==="message"?fn({from:other,data:d,channel:c}):fn(d)),send:(i,data,opts)=>link.send(data,opts),broadcast:(d,o)=>({[other]:link.send(d,o)}),close:()=>link.close()};}
try{
 if(mode==="host"){const h=await createPeerInvite(options);room=pair(h.link,0);console.log("INVITE",h.invite);console.log("Paste answer:");await h.accept(await line());await h.link.waitConnected();}
 if(mode==="join"){const inv=get("--invite")||await line();const j=await joinPeerInvite(inv,options);room=pair(j.link,1);console.log("ANSWER",j.answer);await j.link.waitConnected();}
 if(mode==="room"){room=await connectRoom(get("--invite")||await line(),{...options,signalingUrl:get("--url")||"http://127.0.0.1:8787"});}
 game=new Lockstep(room,{initialState:{players:room.roster.map((_,i)=>({x:i*4,hp:5}))},validateInput:v=>v>=0&&v<=3,
  reduce:(s,a)=>{const p=s.players;for(let i=0;i<p.length;i++)p[i].x=Math.max(0,Math.min(40,p[i].x+(a[i]===1?-1:a[i]===2?1:0)));const hits=p.map(()=>0);for(let i=0;i<p.length;i++)if(a[i]===3&&p[i].hp)for(let j=0;j<p.length;j++)if(i!==j&&Math.abs(p[i].x-p[j].x)<3)hits[j]++;for(let i=0;i<p.length;i++)p[i].hp=Math.max(0,p[i].hp-hits[i]);return s;}});
 console.log("Connected. a left, d right, f attack, q quit. Press enter after each command.");
 let cmd=0;let count=0;timer=setInterval(()=>{while(lineQueue.length){const k=lineQueue.shift().trim();if(k==="q"){close();return;}cmd={a:1,d:2,f:3}[k]||0;}game.poll();if(!game.failed&&game.submit(cmd))cmd=0;if(++count%20===0)console.log(JSON.stringify({players:game.view.players,status:game.stats}));if(game.failed){console.log("GAME DESYNC");close();}},50);
 io.on("close",()=>{clearInterval(timer);game?.close();room?.close();});
}catch(e){console.error(e.message);close();process.exitCode=1;}
