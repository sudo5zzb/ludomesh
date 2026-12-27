// Optional Node/Electron implementation. Browser entry point has zero dependencies.
import {RTCPeerConnection} from "werift";
export function nodeRtcFactory({additionalHostAddresses=[],ipv6=true}={}){
 if(!Array.isArray(additionalHostAddresses)||additionalHostAddresses.length>8)throw Error("invalid explicit host candidates");
 return config=>new RTCPeerConnection({...config,iceAdditionalHostAddresses:additionalHostAddresses,iceUseIpv6:!!ipv6});
}
export {discoverUdpMapping} from "./nat-probe.js";
