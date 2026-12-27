"""Small public integration API for a two-device direct game; research stability.
Use Peer for custom protocols and GameSession for the deterministic example.
No STUN, rendezvous, gateway mapping or cloud calls unless called separately.
"""
from .peer import Peer
from .invite import Room,Endpoint,encode_card,decode_card
from .discovery import local_candidates
from .lockstep import Lockstep
from dataclasses import asdict

class GameSession:
    def __init__(self,room,role,port=0,bind="0.0.0.0",advertise=None):
        self.peer=Peer(room,role,port,families=(4,),binds={4:bind})
        try:
            self.game=Lockstep(self.peer)
            self.events=[]
            local=([Endpoint(advertise,self.peer.port)] if advertise
                   else local_candidates(self.peer.port,self.peer.sockets))
            if not local and bind!="0.0.0.0":local=[Endpoint(bind,self.peer.port)]
            if not local:raise ValueError("no advertise address: provide a numeric address")
            self.card=encode_card(room,local[:8],role)
        except BaseException:
            self.peer.close();raise
    @classmethod
    def host(cls,**kwargs):
        return cls(Room.create(),0,**kwargs)
    @classmethod
    def join(cls,invite,**kwargs):
        room,role,endpoints=decode_card(invite)
        if role!=0:raise ValueError("host invite required")
        self=cls(room,1,**kwargs)
        self.peer.add_candidates(endpoints)
        return self
    def accept_answer(self,answer):
        if self.peer.role!=0:raise ValueError("host only")
        _,role,eps=decode_card(answer,self.peer.room)
        if role!=1:raise ValueError("join answer required")
        self.peer.add_candidates(eps)
    @property
    def connected(self):return self.peer.state=="connected"
    @property
    def state(self):
        return dict(**asdict(self.game.arena),connection=self.peer.state,
                    digest=self.game.arena.digest(),rtt_ms=round(1000*self.peer.srtt,1),
                    conflicts=self.game.conflicts,hash_mismatches=self.game.hash_mismatches)
    def submit(self,command):
        if not self.connected:raise RuntimeError("not connected")
        if self.game.conflicts or self.game.hash_mismatches:raise RuntimeError("desync")
        self.game.submit(command)
    def poll(self):
        events=self.peer.tick()
        for event in events:self.game.handle(event)
        self.game.advance()
        return events
    def flush(self):self.game.flush(force=True)
    def close(self):self.peer.close()
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()
