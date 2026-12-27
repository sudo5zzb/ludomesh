// Optional one-upgrade setup transport. It carries ONLY the same bounded
// coordinator calls as HTTP. The data channels are unchanged.
export class PulseSetupSocket{
 constructor(url,auth,Factory=globalThis.WebSocket){this.url=url;this.auth=auth;this.Factory=Factory;this.ws=null;this.pending=new Map();this.seq=0;this.disabled=false;this.upgrades=0;this.frames=0}
 async open(signal){
  if(this.disabled||!this.Factory)throw Error("setup socket unavailable");
  if(this.ws?.readyState===1)return;
  if(this.opening)return this.opening;
  this.upgrades++;
  this.opening=new Promise((resolve,reject)=>{
   let ws,timer;const finish=e=>{clearTimeout(timer);signal?.removeEventListener("abort",abort);ws?.removeEventListener("open",onOpen);ws?.removeEventListener("error",onError);ws?.removeEventListener("close",onError);e?reject(e):resolve()};
   const onOpen=()=>finish(),onError=()=>finish(Error("setup socket open failed")),abort=()=>{finish(Error("setup socket cancelled"));try{ws?.close()}catch{}};
   try{ws=new this.Factory(this.url);this.ws=ws;
    ws.addEventListener("open",onOpen,{once:true});ws.addEventListener("error",onError,{once:true});ws.addEventListener("close",onError,{once:true});
    ws.addEventListener("message",e=>this.receive(e.data));
    ws.addEventListener("close",()=>this.close());ws.addEventListener("error",()=>this.close());
    signal?.addEventListener("abort",abort,{once:true});timer=setTimeout(abort,6000);
    if(signal?.aborted)abort();
   }catch(e){finish(e)}
  }).catch(e=>{this.close();throw e});
  return this.opening;
 }
 receive(raw){
  if(typeof raw!=="string"||raw.length>500000){this.close();return}
  let m;try{m=JSON.parse(raw)}catch{this.close();return}
  if(!Number.isInteger(m?.id)||!Number.isInteger(m.status)||!this.pending.has(m.id))return;
  this.pending.get(m.id).finish(null,{status:m.status,data:m.data})
 }
 async call(stage,body,signal){
  await this.open(signal);if(this.ws?.readyState!==1)throw Error("setup socket not open");
  if(this.pending.size>=4)throw Error("setup socket inflight limit");
  const id=++this.seq;
  return new Promise((resolve,reject)=>{
   let timer;const finish=(err,value)=>{clearTimeout(timer);this.pending.delete(id);signal?.removeEventListener("abort",abort);err?reject(err):resolve(value)};
   const abort=()=>finish(Error("setup socket request aborted"));
   this.pending.set(id,{finish});signal?.addEventListener("abort",abort,{once:true});timer=setTimeout(abort,20000);
   if(signal?.aborted){abort();return}
   try{this.ws.send(JSON.stringify({id,stage,auth:this.auth,body}));this.frames++}catch(e){finish(e)}
  });
 }
 close(){if(this.disabled)return;this.disabled=true;for(const p of [...this.pending.values()])p.finish(Error("setup socket closed"));try{this.ws?.close()}catch{}}
}
