"""Offline, numeric endpoint cards; no name resolution or external service."""
from dataclasses import dataclass
import base64, hashlib, hmac, ipaddress, json, secrets

def b64(b): return base64.urlsafe_b64encode(b).decode().rstrip("=")
def unb64(s): return base64.b64decode(s + "="*(-len(s)%4), altchars=b"-_", validate=True)

@dataclass(frozen=True)
class Endpoint:
    ip: str
    port: int
    def __post_init__(self):
        a = ipaddress.ip_address(self.ip)
        if a.is_unspecified or a.is_multicast or a.is_link_local or "%" in self.ip:
            raise ValueError("use unicast non-link-local numeric address")
        if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
            a = a.ipv4_mapped
        if not isinstance(self.port,int) or isinstance(self.port,bool) or not 1 <= self.port <= 65535:
            raise ValueError("invalid port")
        object.__setattr__(self,"ip",str(a))
    @property
    def version(self): return ipaddress.ip_address(self.ip).version
    @property
    def socket_addr(self): return (self.ip,self.port) if self.version==4 else (self.ip,self.port,0,0)
    def __str__(self): return f"[{self.ip}]:{self.port}" if self.version==6 else f"{self.ip}:{self.port}"
    @classmethod
    def parse(cls,s):
        if not isinstance(s,str): raise ValueError("endpoint must be a string")
        host,port = s.rsplit(":",1)
        return cls(host.strip("[]"),int(port))
    @classmethod
    def from_addr(cls,a): return cls(a[0],a[1])

@dataclass(frozen=True)
class Room:
    room_id: bytes
    secret: bytes
    def __post_init__(self):
        if len(self.room_id)!=16 or len(self.secret)!=32: raise ValueError("bad room")
    @classmethod
    def create(cls): return cls(secrets.token_bytes(16),secrets.token_bytes(32))
    def card(self,endpoints): return encode_card(self,endpoints,0)

def encode_card(room,endpoints,role):
    if role not in (0,1): raise ValueError("bad role")
    eps = list(dict.fromkeys(str(x) for x in endpoints))
    if not 1<=len(eps)<=8: raise ValueError("1-8 candidates required")
    obj = {"v":1,"room":b64(room.room_id),"role":role,"candidates":eps}
    if role==0: obj["secret"]=b64(room.secret)  # invite is a bearer secret: share privately
    raw=json.dumps(obj,separators=(",",":"),sort_keys=True).encode()
    mac=hmac.digest(room.secret,b"ZD1/card/"+raw,"sha256")
    return "ZD1."+b64(raw+mac)

def decode_card(code, room=None):
    if not isinstance(code,str) or not code.startswith("ZD1.") or len(code)>4096:
        raise ValueError("invalid invite")
    data=unb64(code[4:]);raw,mac=data[:-32],data[-32:]
    obj=json.loads(raw)
    if obj["v"]!=1: raise ValueError("wrong version")
    role=obj["role"]
    if role not in (0,1): raise ValueError("wrong role")
    if room is None:
        if role!=0: raise ValueError("answer requires room")
        room=Room(unb64(obj["room"]),unb64(obj["secret"]))
    if unb64(obj["room"])!=room.room_id or not hmac.compare_digest(mac,hmac.digest(room.secret,b"ZD1/card/"+raw,"sha256")):
        raise ValueError("invalid card MAC or room")
    entries=obj["candidates"]
    if not isinstance(entries,list) or not 1<=len(entries)<=8: raise ValueError("bad candidates")
    endpoints=list(dict.fromkeys(Endpoint.parse(e) for e in entries))
    return room,role,endpoints
