export const W=800,H=480,HALF=49;
export function initial(){return {p:[240,240],x:400,y:240,vx:9,vy:4,score:[0,0],serve:30,win:-1,frame:0}}
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
export function reduce(s,input,frame){
 s.frame=frame;
 for(let i=0;i<2;i++){let v=input[i];const target=v===-1?0:v===-2?H:v>0?v:s.p[i];s.p[i]=clamp(s.p[i]+clamp(target-s.p[i],-14,14),HALF,H-HALF);}
 if(s.win>=0){if(--s.serve<=0){const n=initial();n.frame=frame;return n;}return s;}
 if(s.serve>0){s.serve--;return s;}
 const oldX=s.x;s.x+=s.vx;s.y+=s.vy;
 if(s.y<9){s.y=18-s.y;s.vy=Math.abs(s.vy)}else if(s.y>H-9){s.y=2*(H-9)-s.y;s.vy=-Math.abs(s.vy)}
 for(let i=0;i<2;i++){let boundary=i?757:43;if((i?s.vx>0&&oldX<=boundary&&s.x>=boundary:s.vx<0&&oldX>=boundary&&s.x<=boundary)&&Math.abs(s.y-s.p[i])<=HALF+9){s.x=boundary;s.vx=(i?-1:1)*Math.min(18,Math.abs(s.vx)+1);s.vy=clamp(Math.trunc((s.y-s.p[i])/6),-9,9);if(s.vy===0)s.vy=frame%2?2:-2;}}
 if(s.x<0||s.x>W){const winner=s.x<0?1:0;s.score[winner]++;s.x=400;s.y=240;s.vx=winner?-9:9;s.vy=frame%2?4:-4;s.serve=26;if(s.score[winner]>=7){s.win=winner;s.serve=100;}}
 return s;
}
