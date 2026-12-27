import {PeerLink} from "./peer.js";
import {timeout} from "./util.js";
/**
 * Local candidate discovery only. Does not contact the room coordinator,
 * create a match, or prove that any remote endpoint is reachable.
 */
export async function probeDirectPaths({profiles=[{}],rtcFactory=null,iceServers=[],signal,onDiagnostic=()=>{}}={}){
 if(!Array.isArray(profiles)||profiles.length<1||profiles.length>3)throw Error("1–3 probe profiles required");
 return Promise.all(profiles.map(async(p,index)=>{
  const start=performance.now();let link=null,diagnostics=null,error=null;
  const abort=()=>link?.close();signal?.addEventListener("abort",abort,{once:true});
  try{if(signal?.aborted)throw Error("cancelled");link=new PeerLink({initiator:true,iceServers:p.iceServers??iceServers,gatherTimeout:p.gatherTimeout??10000,connectionTimeout:1000,rtcFactory:p.rtcFactory??rtcFactory});await link.offer();}catch{error=signal?.aborted?"CANCELLED":"GATHER_FAILED"}
  finally{if(link){try{diagnostics=await timeout(link.diagnostics(),2000,"diagnostic deadline")}catch{}link.close()}signal?.removeEventListener("abort",abort)}
  const keys=Object.keys(diagnostics?.localSdp||{}),host=keys.some(s=>s.startsWith("host/")),reflexive=keys.some(s=>s.startsWith("srflx/")),ipv6=keys.some(s=>s.endsWith("/ipv6"));
  const observed=Object.keys(diagnostics?.rtc?.local||{}),observedTypes={host:observed.some(x=>x.startsWith("host/")),reflexive:observed.some(x=>x.startsWith("srflx/")),ipv6:observed.some(x=>x.endsWith("/ipv6")),udp:observed.some(x=>x.includes("/udp/"))};
  const result={observed:observedTypes,advertised:{host,reflexive,ipv6,udp:keys.some(x=>x.includes("/udp/"))},stunPartialError:!!diagnostics?.stunErrors?.some(e=>e.code===701),profile:index+1,elapsedMs:Math.round(performance.now()-start),error,host,reflexive,ipv6,stunUnreachable:!!diagnostics?.configuredServers?.length&&!reflexive&&!observedTypes.reflexive&&!!diagnostics?.stunErrors.some(e=>e.code===701),diagnostics,remoteReachability:"NOT_TESTED"};
  try{onDiagnostic(result)}catch{}return result;
 }))
}
