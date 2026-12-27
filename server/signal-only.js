import {createSignalingServer} from "./signaling.js";
const int=(name,fallback,min,max)=>{const n=Number(process.env[name]??fallback);if(!Number.isInteger(n)||n<min||n>max)throw Error("invalid "+name);return n;};
const {server}=createSignalingServer({maxRooms:int("SIGNAL_MAX_ROOMS",64,1,1024),maxPending:int("SIGNAL_MAX_PENDING",256,1,2048),rateLimit:int("SIGNAL_RATE_LIMIT",160,1,100000),ttlMs:int("SIGNAL_TTL_MS",180000,10000,600000),allowedOrigins:(process.env.ALLOWED_ORIGINS||"").split(",").filter(Boolean)});
server.listen(int("PORT",8787,1,65535),process.env.HOST||"127.0.0.1",()=>console.log("ZeroDuel signaling listening"));
function stop(){server.close();server.closeAllConnections();}process.on("SIGINT",stop);process.on("SIGTERM",stop);
