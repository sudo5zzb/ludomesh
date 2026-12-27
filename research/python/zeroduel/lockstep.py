"""Deterministic symmetric game state demo (no player elected as game server).
Both players submit one byte per tick, each runs the same state transition.
Fast path rolling UDP inputs, repair path reliable batches.
"""
from dataclasses import dataclass
import hashlib, struct
from .receipt import Ledger

@dataclass
class Arena:
    tick:int=0
    ax:int=2;ay:int=3;bx:int=9;by:int=3
    ahp:int=5;bhp:int=5
    def step(self,a,b):
        if a not in range(6) or b not in range(6):raise ValueError("input out of range")
        dirs=((0,0),(0,-1),(0,1),(-1,0),(1,0),(0,0))
        ax,ay=dirs[a];bx,by=dirs[b]
        self.ax=max(0,min(11,self.ax+ax));self.ay=max(0,min(6,self.ay+ay))
        self.bx=max(0,min(11,self.bx+bx));self.by=max(0,min(6,self.by+by))
        # simultaneous attack, same positions in both copies; deterministic.
        hit=abs(self.ax-self.bx)+abs(self.ay-self.by)<=2
        self.ahp=max(0,self.ahp-int(hit and b==5))
        self.bhp=max(0,self.bhp-int(hit and a==5))
        self.tick+=1
    def digest(self):
        return hashlib.sha256(struct.pack("!Q6B",self.tick,self.ax,self.ay,self.bx,self.by,self.ahp,self.bhp)).hexdigest()

class Lockstep:
    """Tick inputs bounded to a 512-frame lookahead; late missing ticks wait for repair.
    Send repair groups of 8 frames; hash checks can be exchanged via reliable channel."""
    def __init__(self,peer):
        self.peer=peer;self.arena=Arena();self.ledger=Ledger(peer.room.room_id);self.local={};self.remote={};self.unsent=[];self.next_frame=1
        self.conflicts=0;self.hashes={};self.peer_hashes={};self.hash_pending=[];self.hash_matches=0;self.hash_mismatches=0
    def submit(self,command):
        if command not in range(6):raise ValueError("command")
        if self.next_frame>self.arena.tick+512:raise BufferError("lockstep waiting on peer")
        frame=self.next_frame;self.next_frame+=1
        self.local[frame]=command;self.unsent.append((frame,command))
        self.peer.send_input(frame,bytes([command]))
        self.flush()
    def flush(self,force=False):
        while len(self.unsent)>=8 or (force and self.unsent):
            chunk=self.unsent[:8];start=chunk[0][0]
            data=b"I"+struct.pack("!QB",start,len(chunk))+bytes(x[1] for x in chunk)
            try:self.peer.send_reliable(data)
            except BufferError:return
            del self.unsent[:len(chunk)]
        while self.hash_pending:
            frame,digest=self.hash_pending[0]
            try:self.peer.send_reliable(b"H"+struct.pack("!Q",frame)+bytes.fromhex(digest))
            except BufferError:return
            self.hash_pending.pop(0)
    def accept(self,frame,command):
        if not self.arena.tick<frame<=self.arena.tick+512 or command not in range(6):return
        if frame in self.remote and self.remote[frame]!=command:
            self.conflicts+=1
            return
        self.remote[frame]=command
    def handle(self,event):
        if event.kind=="input":
            frame,data=event.data
            if len(data)==1:self.accept(frame,data[0])
        elif event.kind=="reliable":
            data=event.data
            if len(data)==41 and data[:1]==b"H":
                frame=struct.unpack_from("!Q",data,1)[0]
                if frame%60==0 and max(0,self.arena.tick-3840)<=frame<=self.arena.tick+512:
                    self.peer_hashes[frame]=data[9:].hex();self._check(frame)
            elif len(data)>=11 and data[:1]==b"I":
                start,count=struct.unpack_from("!QB",data,1)
                if 1<=count<=8 and len(data)==10+count:
                    for i,command in enumerate(data[10:]):self.accept(start+i,command)
    def _check(self,frame):
        if frame in self.peer_hashes and frame in self.hashes:
            if self.peer_hashes.pop(frame)==self.hashes[frame]:self.hash_matches+=1
            else:self.hash_mismatches+=1
    def advance(self):
        while self.arena.tick+1 in self.local and self.arena.tick+1 in self.remote:
            f=self.arena.tick+1;x=self.local.pop(f);y=self.remote.pop(f)
            a,b=(x,y) if self.peer.role==0 else (y,x)
            self.arena.step(a,b)
            self.ledger.append(f,a,b,bytes.fromhex(self.arena.digest()))
            if f%60==0:
                digest=self.arena.digest();self.hashes[f]=digest;self.hash_pending.append((f,digest));self._check(f)
                self.hashes={k:v for k,v in self.hashes.items() if k>=f-3840}
                self.peer_hashes={k:v for k,v in self.peer_hashes.items() if k>=f-3840}
        self.flush()
