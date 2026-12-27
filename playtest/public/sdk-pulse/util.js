export const te=new TextEncoder(), td=new TextDecoder('utf-8',{fatal:true});
export function bytes(n=16){return crypto.getRandomValues(new Uint8Array(n));}
export function b64(v){let s="";for(const b of v)s+=String.fromCharCode(b);return btoa(s).replaceAll("+","-").replaceAll("/","_").replace(/=+$/,"");}
export function unb64(s,max=262144){
  if(typeof s!=="string"||s.length>max*2||!/^[A-Za-z0-9_-]+$/.test(s))throw Error("invalid encoding");
  const a=atob(s.replaceAll("-","+").replaceAll("_","/"));if(a.length>max)throw Error("message too large");return Uint8Array.from(a,c=>c.charCodeAt(0));
}
export function id(){return b64(bytes(16));}
export function validId(s){return typeof s==="string"&&/^[A-Za-z0-9_-]{22}$/.test(s);}
export function code(prefix,obj){return prefix+b64(te.encode(JSON.stringify(obj)));}
export function parse(prefix,s,max=65536){if(typeof s!=="string"||!s.startsWith(prefix))throw Error("invalid invite");return JSON.parse(td.decode(unb64(s.slice(prefix.length),max)));}
export function checkSize(x,max){const n=typeof x==="string"?te.encode(x).length:x instanceof ArrayBuffer?x.byteLength:ArrayBuffer.isView(x)?x.byteLength:-1;if(n<0||n>max)throw Error("invalid message size");return n;}
export function deferred(){let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b});return {promise,resolve,reject};}
export function timeout(p,ms,msg="timeout"){let t;return Promise.race([p,new Promise((_,reject)=>{t=setTimeout(()=>reject(Error(msg)),ms);})]).finally(()=>clearTimeout(t));}
export class Emitter{
  #handlers=new Map();
  on(type,fn){if(typeof fn!=="function")throw TypeError("handler");const s=this.#handlers.get(type)||new Set();s.add(fn);this.#handlers.set(type,s);return ()=>s.delete(fn);}
  emit(type,...args){for(const f of [...(this.#handlers.get(type)||[])]){try{f(...args)}catch(err){if(type!=="handlerError")this.emit("handlerError",err);}}}
  clear(){this.#handlers.clear();}
}
export async function hmac(secret,msg){const key=await crypto.subtle.importKey("raw",secret,{name:"HMAC",hash:"SHA-256"},false,["sign"]);return b64(new Uint8Array(await crypto.subtle.sign("HMAC",key,te.encode(msg))));}
export async function encrypt(secret,aad,obj){const k=await crypto.subtle.importKey("raw",secret,"AES-GCM",false,["encrypt"]);const iv=bytes(12);const data=te.encode(JSON.stringify(obj)); if(data.length>32768)throw Error("signal too large");return b64(iv)+"."+b64(new Uint8Array(await crypto.subtle.encrypt({name:"AES-GCM",iv,additionalData:te.encode(aad)},k,data)));}
export async function decrypt(secret,aad,s){if(typeof s!=="string"||s.length>48000)throw Error("signal too large");const [iv,ct,...rest]=s.split(".");if(rest.length||!iv||!ct)throw Error("invalid signal");const k=await crypto.subtle.importKey("raw",secret,"AES-GCM",false,["decrypt"]);return JSON.parse(td.decode(await crypto.subtle.decrypt({name:"AES-GCM",iv:unb64(iv,12),additionalData:te.encode(aad)},k,unb64(ct,32784))));}
