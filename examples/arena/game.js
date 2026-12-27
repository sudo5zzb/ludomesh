import {createPeerInvite,joinPeerInvite,createRoomInvite,connectRoom,Lockstep} from "../../src/index.js";
const $=id=>document.getElementById(id),status=s=>{$("status").textContent=String(s);};
let room=null,engine=null,pending=null,manual=null,manualLink=null,command=0,keys=new Set(),press=0,timer=null,abort=null;
const colors=["#68b7ff","#ff7d99","#8ee2a6","#eab766","#bf9dff","#4be2d4","#f0caee","#b3c0de","#b8ffa5","#fa967e"];
function opts(){return {iceServers:$("stun").checked?[{urls:"stun:stun.cloudflare.com:3478"}]:[]};}
function stop(){abort?.abort();abort=null;clearInterval(timer);timer=null;engine?.close();engine=null;room?.close();room=null;manualLink?.close();manualLink=null;manual=null;pending=null;status("已离开");}
function initial(n){return {actors:Array.from({length:n},(_,i)=>({x:50+(i%4)*180,y:60+Math.floor(i/4)*105,hp:10,score:0})),frame:0};}
export function reduce(s,inputs,frame){
 const a=s.actors;for(let i=0;i<a.length;i++){const p=a[i];if(!p.hp)continue;const k=inputs[i];p.x=Math.max(16,Math.min(752,p.x+(k===4?6:k===3?-6:0)));p.y=Math.max(16,Math.min(464,p.y+(k===2?6:k===1?-6:0)));}
 const hits=a.map(()=>0);for(let i=0;i<a.length;i++)if(a[i].hp&&inputs[i]===5&&frame%5===0){for(let j=0;j<a.length;j++)if(i!==j&&a[j].hp&&Math.abs(a[i].x-a[j].x)+Math.abs(a[i].y-a[j].y)<76)hits[j]++;}
 for(let i=0;i<a.length;i++){a[i].hp=Math.max(0,a[i].hp-hits[i]);}s.frame=frame;return s;
}
function start(r){
 room=r;engine=new Lockstep(r,{initialState:initial(r.roster.length),reduce,validateInput:x=>Number.isInteger(x)&&x>=0&&x<=5,maxRollback:8,hashEvery:30});
 engine.on("desync",()=>{status("状态冲突，已停止确认");clearInterval(timer);});
 $("local").textContent="玩家 "+(r.roster.indexOf(r.id)+1)+" / "+r.roster.length;
 timer=setInterval(()=>{try{engine?.poll();engine?.submit(command);}catch(e){status(e.message);clearInterval(timer);}},50);
 status("已连接：游戏数据直接在参与者设备间传递");window.gameSession=engine;window.gameRoom=r;
}
function pairRoom(link,role){const me=role?"b":"a",other=role?"a":"b";return {id:me,roster:["a","b"],on:(type,fn)=>type==="message"?link.on("message",(data,channel)=>fn({from:other,data,channel})):link.on(type,fn),send:(id,data,options)=>link.send(data,options),broadcast:(data,options)=>({[other]:link.send(data,options)}),close:()=>link.close()};}
$("create").onclick=()=>{try{$("invite").value=createRoomInvite(Number($("capacity").value));status("邀请码已生成，私下分享给伙伴（包含房间密钥）");}catch(e){status(e.message)}};
$("copy").onclick=async()=>{try{await navigator.clipboard.writeText($("invite").value);status("已复制");}catch{status("请手动复制");}};
$("join").onclick=async()=>{if(room||pending)return;abort=new AbortController();const a=abort;pending=true;status("等待名单与直接连接…");
 try{const r=await connectRoom($("invite").value.trim(),{...opts(),signalingUrl:$("signal").value.trim()||location.origin,signal:a.signal});if(a.signal.aborted){r.close();return;}start(r);}catch(e){status(e.message);}finally{pending=null;}};
$("offer").onclick=async()=>{stop();try{status("收集本地候选…");manual=await createPeerInvite(opts());manualLink=manual.link;$("manual").value=manual.invite;status("把 Offer 私下发给伙伴");}catch(e){status(e.message)}};
$("answer").onclick=async()=>{const invite=$("manual").value.trim();stop();try{const j=await joinPeerInvite(invite,opts());manualLink=j.link;$("manual").value=j.answer;status("把 Answer 私下发给创建方，等待连接");await j.link.waitConnected();start(pairRoom(j.link,1));}catch(e){status(e.message)}};
$("accept").onclick=async()=>{try{if(!manual)throw Error("先生成 Offer");await manual.accept($("manual").value.trim());await manual.link.waitConnected();start(pairRoom(manual.link,0));}catch(e){status(e.message)}};
$("stop").onclick=stop;
$("repair").onclick=async()=>{try{if(!room?.restartPeer)throw Error("手工双端模式请重新交换邀请");const id=room.connectedPeers[0];if(!id)throw Error("无连接伙伴");status("尝试 ICE 重协商…");await room.restartPeer(id);status("重协商请求已处理（连接路径由浏览器恢复）");}catch(e){status(e.message)}};
const moves={w:1,ArrowUp:1,s:2,ArrowDown:2,a:3,ArrowLeft:3,d:4,ArrowRight:4," ":5};
function update(){command=press||Array.from(keys).map(k=>moves[k]).filter(Boolean).at(-1)||0;}
addEventListener("keydown",e=>{if(["INPUT","TEXTAREA","BUTTON"].includes(e.target.tagName))return;if(e.key in moves){e.preventDefault();keys.add(e.key);update();}});
addEventListener("keyup",e=>{keys.delete(e.key);update();});addEventListener("blur",()=>{keys.clear();press=0;update();});
for(const b of document.querySelectorAll("[data-key]")){const reset=()=>{press=0;update()};b.onpointerdown=e=>{e.preventDefault();b.setPointerCapture(e.pointerId);press=+b.dataset.key;update();};b.onpointerup=reset;b.onpointercancel=reset;b.onlostpointercapture=reset;}
const ctx=$("game").getContext("2d");
function render(){ctx.fillStyle="#0e182c";ctx.fillRect(0,0,768,480);ctx.strokeStyle="#1f3250";for(let x=0;x<=768;x+=32){ctx.beginPath();ctx.moveTo(x,0);ctx.lineTo(x,480);ctx.stroke();}for(let y=0;y<=480;y+=32){ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(768,y);ctx.stroke();}
 if(engine){const v=engine.view;for(const [i,p] of v.actors.entries()){ctx.fillStyle=colors[i%colors.length];ctx.globalAlpha=p.hp?1:.35;ctx.beginPath();ctx.arc(p.x,p.y,15,0,Math.PI*2);ctx.fill();ctx.globalAlpha=1;ctx.fillStyle="#dceaff";ctx.font="12px sans-serif";ctx.fillText("P"+(i+1)+" "+p.hp,p.x-14,p.y-23);}const s=engine.stats;$("metrics").textContent="确认 "+s.confirmedFrame+" / 预测 "+s.viewFrame+" / 修正 "+s.rollbacks;}
 requestAnimationFrame(render);}
render();window.addEventListener("pagehide",stop);
