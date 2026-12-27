"""Small read-only STUN Binding client (RFC 8489). No TURN, no relay.
Opt-in only; ordinary startup never contacts any external provider.
"""
import ipaddress, secrets, socket, struct, time
from .invite import Endpoint

COOKIE=0x2112A442
HDR=struct.Struct("!HHI12s")
BINDING=0x0001
SUCCESS=0x0101
XOR_MAPPED=0x0020

def binding(txid=None):
    txid=txid or secrets.token_bytes(12)
    if len(txid)!=12:raise ValueError("transaction ID")
    return HDR.pack(BINDING,0,COOKIE,txid),txid

def mapped_response(request,endpoint):
    """Test fixtures only: create response for an observed address."""
    typ,n,magic,tid=HDR.unpack(request)
    if typ!=BINDING or n or magic!=COOKIE:raise ValueError("not binding")
    a=ipaddress.ip_address(endpoint.ip)
    mask=struct.pack("!I",COOKIE)+tid
    raw=bytes(x^y for x,y in zip(a.packed,mask))
    value=bytes([0,1 if a.version==4 else 2])+struct.pack("!H",endpoint.port^(COOKIE>>16))+raw
    attr=struct.pack("!HH",XOR_MAPPED,len(value))+value
    return HDR.pack(SUCCESS,len(attr),COOKIE,tid)+attr

def parse_mapped(packet,tid):
    if len(packet)<HDR.size:return None
    typ,n,magic,got=HDR.unpack_from(packet)
    if typ!=SUCCESS or magic!=COOKIE or got!=tid or n%4 or len(packet)!=HDR.size+n:return None
    off=HDR.size
    while off<len(packet):
        if off+4>len(packet):return None
        attr,size=struct.unpack_from("!HH",packet,off);off+=4
        pad=(size+3)&~3
        if off+pad>len(packet):return None
        val=packet[off:off+size];off+=pad
        if attr!=XOR_MAPPED:continue
        if size not in (8,20) or val[0]!=0 or (val[1],size) not in ((1,8),(2,20)):return None
        port=struct.unpack_from("!H",val,2)[0]^(COOKIE>>16)
        mask=struct.pack("!I",COOKIE)+tid
        raw=bytes(x^y for x,y in zip(val[4:],mask))
        try:return Endpoint(str(ipaddress.ip_address(raw)),port)
        except ValueError:return None
    return None

def resolve_service(value,families):
    try:
        ep=Endpoint.parse(value)
        return [ep] if ep.version in families else []
    except ValueError:pass
    host,port=value.rsplit(":",1)
    if not host or not 1<=int(port)<=65535:raise ValueError("invalid STUN service")
    result=[]
    for f in families:
        try:
            addresses=socket.getaddrinfo(host.strip("[]"),int(port),socket.AF_INET if f==4 else socket.AF_INET6,socket.SOCK_DGRAM)
        except OSError:continue
        for _,_,_,_,addr in addresses:
            try:ep=Endpoint.from_addr(addr)
            except ValueError:continue
            if ep not in result:result.append(ep);break # one per service/family
    return result

class Probe:
    def __init__(self,peer,servers,timeout=1.5):
        self.peer=peer;self.servers=list(dict.fromkeys(servers))[:8];self.timeout=timeout
        self.pending={};self.candidates=[];self.sent=0;self.received=0
        self.started=peer.clock();self.done=False
    def start(self):
        for ep in self.servers:
            if ep.version not in self.peer.sockets:continue
            packet,tid=binding()
            try:
                self.peer.sockets[ep.version].sendto(packet,ep.socket_addr)
                self.pending[ep]=tid;self.sent+=1
            except OSError:pass
        self.done=not self.pending
    def consume(self,packet,ep):
        if self.done or ep not in self.pending:return False
        candidate=parse_mapped(packet,self.pending[ep])
        if candidate is None:return False
        self.received+=1;del self.pending[ep]
        if candidate not in self.candidates:self.candidates.append(candidate)
        self.done=not self.pending
        return True
    def tick(self):
        if self.peer.clock()-self.started>=self.timeout:self.done=True

def gather(peer,services,timeout=1.5):
    """Before invitation only; same socket used later for peer authentication.
    One binding transaction/provider/family, bounded deadline, no retries or keepalive.
    """
    servers=[]
    for value in services:servers+=resolve_service(value,peer.sockets)
    probe=Probe(peer,servers,timeout);probe.start()
    # sockets are nonblocking; if an early direct HELLO arrives, its sender retries.
    while not probe.done:
        for sock in peer.sockets.values():
            for _ in range(64):
                try:wire,addr=sock.recvfrom(1201)
                except (BlockingIOError,InterruptedError,OSError):break
                try:ep=Endpoint.from_addr(addr)
                except ValueError:continue
                probe.consume(wire,ep)
        probe.tick()
        if not probe.done:time.sleep(.005)
    return probe
