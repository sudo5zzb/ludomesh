export const W=960,H=600,UP=1,DOWN=2,LEFT=4,RIGHT=8,FIRE=16;
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
function random(s,max){s.rng=(Math.imul(s.rng,1664525)+1013904223)>>>0;return s.rng%max}
function orb(s){return{x:54+random(s,W-108),y:54+random(s,H-108)}}
export function initial(n){const s={rng:8241067,frame:0,actors:Array.from({length:n},(_,i)=>({x:100+((i%2)?760:0),y:80+Math.floor(i/2)*Math.floor(440/Math.ceil(n/2)),score:0,stun:0,pulse:0,cooldown:0})),orbs:[],teams:[0,0],round:1};for(let i=0;i<Math.max(6,n+2);i++)s.orbs.push(orb(s));return s}
export function reduce(s,inputs,frame){s.frame=frame;const a=s.actors;
 for(let i=0;i<a.length;i++){const p=a[i],k=inputs[i];if(p.stun>0)p.stun--;if(p.pulse>0)p.pulse--;if(p.cooldown>0)p.cooldown--;if(!p.stun){let dx=!!(k&RIGHT)-!!(k&LEFT),dy=!!(k&DOWN)-!!(k&UP);const v=dx&&dy?7:10;p.x=clamp(p.x+v*dx,20,W-20);p.y=clamp(p.y+v*dy,20,H-20)}}
 const hits=a.map(()=>false);for(let i=0;i<a.length;i++){const p=a[i];if((inputs[i]&FIRE)&&!p.stun&&!p.cooldown){p.pulse=8;p.cooldown=35;for(let j=0;j<a.length;j++)if(i%2!==j%2&&((p.x-a[j].x)**2+(p.y-a[j].y)**2<100**2))hits[j]=true}}
 for(let i=0;i<a.length;i++)if(hits[i])a[i].stun=Math.max(a[i].stun,18);
 for(let j=0;j<s.orbs.length;j++){const o=s.orbs[j];let best=-1,dist=32**2;for(let i=0;i<a.length;i++){const p=a[i],d=(p.x-o.x)**2+(p.y-o.y)**2;if(!p.stun&&d<dist){best=i;dist=d}}if(best>=0){a[best].score++;s.teams[best%2]++;s.orbs[j]=orb(s)}}
 return s}
export function autoInput(s,seat){const p=s.actors[seat];let o=null,d=Infinity;for(const v of s.orbs){const dist=(p.x-v.x)**2+(p.y-v.y)**2;if(dist<d){d=dist;o=v}}let k=0;if(o){if(o.x>p.x+8)k|=RIGHT;if(o.x<p.x-8)k|=LEFT;if(o.y>p.y+8)k|=DOWN;if(o.y<p.y-8)k|=UP}if(s.actors.some((v,i)=>i%2!==seat%2&&(p.x-v.x)**2+(p.y-v.y)**2<90**2))k|=FIRE;return k}
