"""Research protocol. Peer.tick() is single-threaded and never uses a third-party host."""
from dataclasses import dataclass
import hashlib, hmac, secrets, socket, struct, time
from collections import deque
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey,X25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .invite import Endpoint
from .nat64 import embed
from .lanes import Lanes,KINDS

MAGIC=b"ZD01"
HELLO=1; DATA=2
READY=0; REL=1; ACK=2; SNAP=3; PING=4; PONG=5; CHALLENGE=6; RESPONSE=7; INPUT=8; NOMINATE=9; NOM_ACK=10
MAX_PACKET=1200
MAX_PAYLOAD=1000
WINDOW=32
INPUT_HISTORY=8
MAX_INPUT=64
HEADER=struct.Struct("!4sB16sBQ") # magic, envelope, room, sender role, packet number
HELLO_STRUCT=struct.Struct("!4sB16sB16s32s")
REPLAY=4096

@dataclass
class Event:
    kind: str
    data: object=None

class ReplayWindow:
    def __init__(self):
        self.high=0;self.bits=0
    def accept(self,n):
        if n<=0:return False
        if n>self.high:
            shift=n-self.high
            self.bits=1 if shift>=REPLAY else ((self.bits<<shift)|1)&((1<<REPLAY)-1)
            self.high=n
            return True
        d=self.high-n
        if d>=REPLAY or self.bits>>d&1:return False
        self.bits|=1<<d
        return True

class Peer:
    """Fixed room and one peer. Poll at 60+ Hz. No shared infrastructure.
    Reliable ordered small events + sequenced latest-state packets. Bounded send queues.
    Optional sockets argument is for test injection or custom platform transport."""
    def __init__(self,room,role,port=0,families=(4,6),binds=None,sockets=None,clock=time.monotonic,input_history=INPUT_HISTORY,nat64_prefix=None,experimental_lanes=False,lane_rotation=15):
        if role not in (0,1):raise ValueError("bad role")
        self.room=room;self.role=role;self.clock=clock
        self.sockets={};self.candidates=[];self.rendezvous=None;self.nat64_prefix=nat64_prefix
        if sockets is not None:self.sockets=dict(sockets)
        else:
            binds=binds or {}
            for v in families:
                s=None
                try:
                    s=socket.socket(socket.AF_INET if v==4 else socket.AF_INET6,socket.SOCK_DGRAM)
                    if v==6:s.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,1)
                    s.setblocking(False)
                    s.bind((binds.get(v,"0.0.0.0" if v==4 else "::"),port))
                    self.sockets[v]=s
                    port=s.getsockname()[1]
                except OSError:
                    if s:s.close()
            if not self.sockets:raise OSError("no UDP socket available")
        self.private=X25519PrivateKey.generate()
        self.pub=self.private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.nonce=secrets.token_bytes(16)
        self.remote_hello=None;self.tx=self.rx=None;self.hello_replies={}
        self.hello=HELLO_STRUCT.pack(MAGIC,HELLO,room.room_id,role,self.nonce,self.pub)
        self.hello+=hmac.digest(room.secret,self.hello,"sha256")
        self.send_no=0;self.replay=ReplayWindow()
        self.active=None;self.nominee=None;self.nomination=None;self.nomination_started=0.;self.last_rx=0.;self.last_probe=-1e9;self.last_ping=-1e9
        self.state="connecting"
        self.events=deque();self.pending={};self.recv_rel={};self.next_send=1;self.next_recv=1
        self.next_snap=1;self.high_snap=0;self.latest=None;self.last_snap=-1e9
        if not 1<=input_history<=INPUT_HISTORY:raise ValueError("bad input history")
        self.input_history=deque(maxlen=input_history);self.input_rx=ReplayWindow();self.last_input=-1e9;self.next_input_send=-1e9;self.last_input_frame=0
        self.srtt=.1;self.rttvar=.05
        self.pings={};self.challenge=None;self.last_challenge=-1e9
        self.stats={"sent":0,"received":0,"auth_fail":0,"duplicate":0,"retransmit":0,"snapshot_sent":0,"snapshot_received":0,"path_changes":0,"input_packets":0,"input_frames":0}
        self.started=self.clock();self.last_valid=self.started
        self.tx_budget=64;self.last_budget=self.started
        self.lanes=Lanes(self,lane_rotation) if experimental_lanes else None
    @property
    def port(self):return next(iter(self.sockets.values())).getsockname()[1]
    def close(self):
        for s in self.sockets.values():s.close()
    def add_candidates(self,endpoints,priority=False):
        for ep in endpoints:
            if not isinstance(ep,Endpoint):ep=Endpoint.parse(ep)
            if ep.version==4 and self.nat64_prefix and 6 in self.sockets:
                try:
                    translated=embed(self.nat64_prefix,ep)
                    if translated not in self.candidates and len(self.candidates)<8:self.candidates.append(translated)
                except ValueError:pass
            if ep.version not in self.sockets:continue
            if priority:
                if ep in self.candidates:self.candidates.remove(ep)
                self.candidates.insert(0,ep)
                del self.candidates[8:]
            elif ep not in self.candidates and len(self.candidates)<8:self.candidates.append(ep)
    def _send(self,wire,ep):
        if ep is None or ep.version not in self.sockets:return
        try:
            self.sockets[ep.version].sendto(wire,ep.socket_addr);self.stats["sent"]+=1
        except (OSError,BlockingIOError):pass
    def _key(self,nonce,pub):
        # PSK authenticates the unordered candidate cards and both fresh X25519 keys.
        # Canonical role order binds transcript; independent direction keys/nonce counters.
        shared=self.private.exchange(X25519PublicKey.from_public_bytes(pub))
        pair=(self.nonce+self.pub+nonce+pub) if self.role==0 else (nonce+pub+self.nonce+self.pub)
        keys=HKDF(algorithm=hashes.SHA256(),length=64,salt=self.room.secret,
            info=b"ZD01/session/"+self.room.room_id+pair).derive(shared)
        self.tx=AESGCM(keys[:32] if self.role==0 else keys[32:])
        self.rx=AESGCM(keys[32:] if self.role==0 else keys[:32])
        self.remote_hello=(nonce,pub)
    def _packet(self,kind,payload=b""):
        self.send_no+=1
        header=HEADER.pack(MAGIC,DATA,self.room.room_id,self.role,self.send_no)
        nonce=b"\0"*4+struct.pack("!Q",self.send_no)
        return header+self.tx.encrypt(nonce,bytes([kind])+payload,header)
    def _data(self,kind,payload=b"",ep=None):
        if self.tx is None:return
        self._send(self._packet(kind,payload),ep or (self.lanes.tx if self.lanes and self.lanes.tx else self.active))
    def _offer(self,wire,ep,now):
        if len(wire)!=HELLO_STRUCT.size+32:return
        body,tag=wire[:-32],wire[-32:]
        if not hmac.compare_digest(hmac.digest(self.room.secret,body,"sha256"),tag):
            self.stats["auth_fail"]+=1;return
        _,_,room,role,nonce,pub=HELLO_STRUCT.unpack(body)
        if room!=self.room.room_id or role!=1-self.role:return
        if self.remote_hello and self.remote_hello!=(nonce,pub):return # single-use match
        if not self.remote_hello:
            try:self._key(nonce,pub)
            except ValueError:return
        self.add_candidates([ep])
        # Respond at most at the incoming HELLO rate; no data until authenticated READY.
        if (self.active is None or self.active==ep) and now-self.hello_replies.get(ep,-1e9)>=.3:
            self.hello_replies[ep]=now;self._send(self.hello,ep);self._data(READY,ep=ep)
    def _connect(self,ep,now):
        old=self.state; self.active=ep; self.last_rx=now;self.last_valid=now;self.state="connected"
        if old!="connected":self.events.append(Event("connected",str(ep)))
    def _rtt(self,sample):
        if 0<sample<10:
            self.rttvar=.75*self.rttvar+.25*abs(self.srtt-sample)
            self.srtt=.875*self.srtt+.125*sample
    def _receive(self,wire,ep,now):
        if len(wire)>MAX_PACKET or len(wire)<5 or wire[:4]!=MAGIC:return
        if wire[4]==HELLO:
            self._offer(wire,ep,now);return
        if self.rx is None or wire[4]!=DATA or len(wire)<HEADER.size+17:return
        _,_,room,role,no=HEADER.unpack(wire[:HEADER.size])
        if room!=self.room.room_id or role!=1-self.role:return
        try:payload=self.rx.decrypt(b"\0"*4+struct.pack("!Q",no),wire[HEADER.size:],wire[:HEADER.size])
        except Exception:
            self.stats["auth_fail"]+=1;return
        if not self.replay.accept(no):
            self.stats["duplicate"]+=1;return
        kind,body=payload[0],payload[1:]
        self.stats["received"]+=1
        if kind in KINDS:
            if self.lanes:self.lanes.handle(kind,body,ep,now)
            return
        if self.active is None:
            if kind==READY and not body and self.role==0:
                # One nominated route avoids two peers choosing opposite IP families.
                if self.nominee is None or now-self.nomination_started>1.5:
                    self.nominee=ep;self.nomination=secrets.token_bytes(16);self.nomination_started=now
                if ep==self.nominee:self._data(NOMINATE,self.nomination,ep)
            elif kind==NOMINATE and self.role==1 and len(body)==16:
                self.nomination=body;self._connect(ep,now);self._data(NOM_ACK,body,ep)
            elif kind==NOM_ACK and self.role==0 and ep==self.nominee and body==self.nomination:
                self._connect(ep,now)
            return
        if kind==NOMINATE and self.role==1 and len(body)==16 and ep==self.active:
            self._data(NOM_ACK,body,ep);return
        if ep != self.active:
            if self.lanes and self.lanes.tx is not None:return # directional revalidation via Lanes
            # Only switch after fresh authenticated challenge/response on that path.
            if kind==CHALLENGE and len(body)==16:self._data(RESPONSE,body,ep);return
            if kind==RESPONSE and self.challenge and self.challenge[:2]==(ep,body) and now-self.challenge[2]<3:
                self.active=ep;self.challenge=None;self.stats["path_changes"]+=1
                self.events.append(Event("path_changed",str(ep)));self._connect(ep,now)
                return
            if now-self.last_rx>.45 and now-self.last_challenge>.3:
                token=secrets.token_bytes(16);self.challenge=(ep,token,now);self.last_challenge=now
                self._data(CHALLENGE,token,ep)
            return
        self.last_rx=now;self.last_valid=now
        if self.state=="stalled":self._connect(ep,now)
        if kind==READY:return
        if kind==REL and len(body)>=8:
            seq=struct.unpack("!Q",body[:8])[0];data=body[8:]
            if seq<self.next_recv:self._data(ACK,body[:8]);return
            if seq>=self.next_recv+WINDOW:return
            self.recv_rel.setdefault(seq,data);self._data(ACK,body[:8])
            while self.next_recv in self.recv_rel:
                self.events.append(Event("reliable",self.recv_rel.pop(self.next_recv)));self.next_recv+=1
        elif kind==ACK and len(body)==8:
            seq=struct.unpack("!Q",body)[0];item=self.pending.pop(seq,None)
            if item and item[2]==1:self._rtt(now-item[1])
        elif kind==SNAP and len(body)>=8:
            seq=struct.unpack("!Q",body[:8])[0]
            if seq>self.high_snap:
                self.high_snap=seq;self.stats["snapshot_received"]+=1
                # Application sees latest data; stale packets never overwrite newer state.
                self.events.append(Event("snapshot",body[8:]))
        elif kind==INPUT:
            frames=decode_inputs(body)
            if frames is None:return
            for frame,data in frames:
                if self.input_rx.accept(frame):
                    self.stats["input_frames"]+=1;self.events.append(Event("input",(frame,data)))
        elif kind==PING and len(body)==8:self._data(PONG,body)
        elif kind==PONG and len(body)==8:
            t=self.pings.pop(body,None)
            if t is not None:self._rtt(now-t)
        elif kind==CHALLENGE and len(body)==16:self._data(RESPONSE,body)
    def send_reliable(self, payload):
        payload=bytes(payload)
        if len(payload)>MAX_PAYLOAD:raise ValueError("payload >1000")
        if len(self.pending)>=WINDOW:raise BufferError("reliable window full")
        # Limit sequence span in addition to count; a lost first event cannot let later ones outrun receiver.
        if self.pending and self.next_send-min(self.pending)>=WINDOW:raise BufferError("reliable window waiting for oldest ack")
        seq=self.next_send;self.next_send+=1;self.pending[seq]=[payload,-1e9,0,self.clock()]
        return seq
    def send_snapshot(self,payload):
        payload=bytes(payload)
        if len(payload)>MAX_PAYLOAD:raise ValueError("payload >1000")
        self.latest=(self.next_snap,payload);self.next_snap+=1
    def send_input(self,frame,payload):
        """Send newest control input together with up to 7 predecessors.
        Frames may arrive out of order; game layer can rollback or wait for repair.
        Must provide monotonically increasing positive frame numbers."""
        payload=bytes(payload)
        if type(frame)!=int or frame<=self.last_input_frame or frame>=2**64 or len(payload)>MAX_INPUT:
            raise ValueError("invalid input frame or size")
        self.last_input_frame=frame;self.input_history.append((frame,payload));self.last_input=self.clock()
    def tick(self):
        now=self.clock()
        if self.rendezvous:self.rendezvous.tick(now)
        for s in self.sockets.values():
            for _ in range(128):
                try:wire,addr=s.recvfrom(MAX_PACKET+1)
                except (BlockingIOError,InterruptedError):break
                except OSError:break
                try:ep=Endpoint.from_addr(addr)
                except ValueError:continue
                if self.rendezvous and wire[:4]==b"ZDR2":
                    self.rendezvous.consume(wire,ep,now)
                else:self._receive(wire,ep,now)
        if self.lanes:self.lanes.tick(now)
        if self.active is None:
            if now-self.last_probe>=.35:
                self.last_probe=now
                for ep in self.candidates:
                    self._send(self.hello,ep)
                    if self.tx:self._data(READY,ep=ep)
                if self.nominee and self.role==0:
                    self._data(NOMINATE,self.nomination,self.nominee)
            if self.state=="connecting" and now-self.started>12:
                self.state="searching";self.events.append(Event("searching","no direct handshake yet"))
        else:
            if now-self.last_rx>3 and self.state=="connected":
                self.state="stalled";self.events.append(Event("stalled","keepalive timeout"))
            if now-self.last_ping>=.5:
                self.last_ping=now
                tag=secrets.token_bytes(8);self.pings[tag]=now
                self.pings={k:v for k,v in self.pings.items() if now-v<10}
                self._data(PING,tag)
                # Re-probe known alternate candidates only when path stalls.
                if now-self.last_rx>=max(.45,min(.9,4*self.srtt)):
                    for ep in self.candidates:
                        if ep!=self.active:self._data(PING,tag,ep)
            if self.state in ("connected","stalled") and any(now-item[3]>20 for item in self.pending.values()):
                self.state="failed";self.events.append(Event("failed","reliable delivery timed out; resync or new match required"))
            if self.state=="connected":
                # Lightweight paced, bounded sender, not production congestion control.
                interval=max(.12,min(1.2,self.srtt+4*self.rttvar))
                elapsed=max(0.,now-self.last_budget);self.last_budget=now
                self.tx_budget=min(64,self.tx_budget+elapsed*100)
                # Prioritize game input frames; repeat recent inputs instead of waiting for ACK.
                if self.input_history and now-self.last_input<=.5 and now>=self.next_input_send and self.tx_budget>=1:
                    self._data(INPUT,encode_inputs(self.input_history));self.next_input_send=max(now+0.001,self.next_input_send+1/60) if now-self.next_input_send<0.05 else now+1/60
                    self.stats["input_packets"]+=1;self.tx_budget-=1
                for seq,item in list(self.pending.items()):
                    if now-item[3]>20:
                        self.state="failed";self.events.append(Event("failed","reliable delivery timed out; resync or new match required"));break
                    if self.tx_budget>=1 and now-item[1]>=min(4,interval*(2**min(max(0,item[2]-1),3))):
                        if item[2]: self.stats["retransmit"]+=1
                        self._data(REL,struct.pack("!Q",seq)+item[0]);item[1]=now;item[2]+=1;self.tx_budget-=1
                if self.latest and now-self.last_snap>=1/30 and self.tx_budget>=1:
                    seq,data=self.latest;self.latest=None;self.last_snap=now
                    self._data(SNAP,struct.pack("!Q",seq)+data);self.stats["snapshot_sent"]+=1;self.tx_budget-=1
        out=list(self.events);self.events.clear();return out

def encode_inputs(frames):
    frames=list(frames)
    if not 1<=len(frames)<=INPUT_HISTORY:raise ValueError("input count")
    return bytes([len(frames)])+b"".join(struct.pack("!QB",n,len(data))+data for n,data in frames)

def decode_inputs(data):
    if not data or not 1<=data[0]<=INPUT_HISTORY:return None
    count=data[0];off=1;frames=[];prev=0
    for _ in range(count):
        if len(data)-off<9:return None
        frame,n=struct.unpack_from("!QB",data,off);off+=9
        if frame<=prev or n>MAX_INPUT or len(data)-off<n:return None
        frames.append((frame,data[off:off+n]));off+=n;prev=frame
    if off!=len(data):return None
    return frames
