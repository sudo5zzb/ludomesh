"""Experimental separately authenticated unidirectional routes.
Used only when explicitly enabled. No public-address guessing or relay.
A peer must already have authenticated X25519 session keys and known candidates.
"""
import secrets
PROBE,REPLY,COMMIT,COMMIT_ACK=11,12,13,14
KINDS=(PROBE,REPLY,COMMIT,COMMIT_ACK)

class Lanes:
    def __init__(self,peer,rotation=15):
        self.peer=peer;self.rotation=rotation
        self.tx=None;self.swap_at=None;self.start=None;self.targets=[]
        self.proofs={};self.good=None;self.last_probe=-1e9
        self.selection=None;self.last_commit=-1e9
        self.accepted=None;self.reply_at={};self.rotations=0

    def begin(self,now):
        self.start=now
        # Rotation sends to the authenticated source of current inbound packets:
        # this is a mapping the remote is maintaining through its own outbound traffic.
        self.targets=[self.peer.active] if self.tx is not None else list(self.peer.candidates)
        self.targets=[x for x in self.targets if x is not None][:8]
        self.proofs={};self.good=None;self.selection=None;self.last_probe=-1e9
        self.last_commit=-1e9

    def tick(self,now):
        p=self.peer
        if p.tx is None:return
        if self.tx is None and p.active is not None and (p.role==0 or self.start is None):return # ordinary symmetric path won unless peer requested fallback
        if self.start is None:
            if self.tx is None:
                if now-p.started<1.5:return
            elif now-self.swap_at<self.rotation:return
            self.begin(now)
        if now-self.start>5:
            # Never tear down a known route merely because a replacement failed.
            self.start=None
            if self.tx is not None:self.swap_at=now
            return
        if now-self.last_probe>=.35:
            self.last_probe=now
            if not self.targets and self.tx is None:self.targets=list(p.candidates)[:8]
            for dest in self.targets:
                token=secrets.token_bytes(16);self.proofs[token]=(dest,now)
                p._data(PROBE,token,dest)
            self.proofs={token:value for token,value in self.proofs.items() if now-value[1]<2}
        if p.role==0 and self.good is not None and now-self.last_commit>=.35:
            if self.selection is None:self.selection=(secrets.token_bytes(16),self.good)
            self.last_commit=now
            p._data(COMMIT,self.selection[0],self.selection[1])

    def handle(self,kind,token,source,now):
        p=self.peer
        if len(token)!=16:return
        if self.tx is None and p.active is not None and p.role==0:return
        if kind==PROBE:
            # Initially, the exact observed source may be different from the known
            # ingress address. Reply via at most four already-known destinations.
            if self.start is None and (self.tx is None or now-self.swap_at>=self.rotation*.6):
                self.begin(now)
            if self.tx is not None:
                targets=[self.tx,p.active]
            else:
                targets=list(p.candidates[:4])+[source]
            # Same authenticated request token handled at most once; bounded memory.
            if token in self.reply_at:return
            self.reply_at[token]=now
            self.reply_at={t:v for t,v in self.reply_at.items() if now-v<3}
            if len(self.reply_at)>64:self.reply_at.pop(next(iter(self.reply_at)))
            for dest in list(dict.fromkeys(x for x in targets if x is not None))[:4]:
                p._data(REPLY,token,dest)
        elif kind==REPLY and token in self.proofs and self.start is not None:
            dest,at=self.proofs.pop(token)
            if now-at<2 and self.good is None:self.good=dest
        elif kind==COMMIT and p.role==1:
            if self.accepted==token and self.tx is not None:
                p._data(COMMIT_ACK,token,self.tx);return
            if self.start is not None and self.good is not None:
                target=self.good
                self.accepted=token
                self.activate(source,target,now)
                p._data(COMMIT_ACK,token,target)
        elif kind==COMMIT_ACK and p.role==0 and self.selection and self.selection[0]==token:
            target=self.selection[1]
            self.activate(source,target,now)

    def activate(self,rx,tx,now):
        old=self.tx
        self.tx=tx;self.swap_at=now
        self.start=None;self.targets=[];self.proofs={};self.good=None;self.selection=None
        if old is not None and old!=tx:self.rotations+=1
        self.peer._connect(rx,now)
