import {nodeRtcFactory} from "../src/node.js";
export const rtcFactory=nodeRtcFactory({additionalHostAddresses:["127.0.0.1"],ipv6:false});
