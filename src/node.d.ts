export function nodeRtcFactory(options?:{additionalHostAddresses?:string[];ipv6?:boolean}):(config:RTCConfiguration)=>RTCPeerConnection;
export type UdpMappingEvidence={sameLocalSocket:boolean;configuredDestinations:number;reachableDestinations:number;distinctDestinationAddresses:number;distinctMappings:number;sameDestinationStable:boolean;mapping:string;filtering:"NOT_TESTED";remoteReachability:"NOT_TESTED"};
export function discoverUdpMapping(options:{destinations:Array<{host:string;port:number}>;timeoutMs?:number}):Promise<UdpMappingEvidence>;
