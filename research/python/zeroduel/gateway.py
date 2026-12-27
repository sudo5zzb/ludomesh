"""Optional explicit mapping on your own first-hop gateway.
No Internet discovery server. Mapping is opt-in, leased and deleted on exit.
PCP (RFC 6887) and NAT-PMP (RFC 6886); no router credentials needed.
"""
from dataclasses import dataclass
import ipaddress, secrets, socket, struct, threading, time
from .invite import Endpoint

def as_v6(ip):
    a=ipaddress.ip_address(ip)
    return (ipaddress.IPv6Address("::ffff:"+str(a)) if a.version==4 else a).packed

def pcp_request(local_ip,port,nonce,lifetime=120,suggested=0,external="::"):
    if len(nonce)!=12:raise ValueError("PCP nonce")
    return struct.pack("!BBHI16s12sB3xHH16s",2,1,0,lifetime,as_v6(local_ip),nonce,17,port,suggested,as_v6(external))

def parse_pcp(raw,port,nonce):
    if len(raw)<24 or raw[0]!=2 or raw[1]!=129:raise ValueError("not PCP MAP response")
    if raw[3]!=0:raise OSError(f"PCP result {raw[3]}")
    if len(raw)<60 or raw[24:36]!=nonce or raw[36]!=17 or struct.unpack_from("!H",raw,40)[0]!=port:
        raise ValueError("PCP mapping mismatch")
    lifetime=struct.unpack_from("!I",raw,4)[0]
    extport=struct.unpack_from("!H",raw,42)[0]
    ip=ipaddress.IPv6Address(raw[44:60]);ip=str(ip.ipv4_mapped or ip)
    return Endpoint(ip,extport),lifetime

def pmp_request(port,lifetime=120,suggested=0):
    return struct.pack("!BBHHHI",0,1,0,port,suggested,lifetime)
def parse_pmp_address(raw):
    if len(raw)!=12:raise ValueError("invalid NAT-PMP address response")
    v,op,result,epoch,ip=struct.unpack("!BBHI4s",raw)
    if v!=0 or op!=128 or result:raise OSError(f"NAT-PMP address result {result}")
    return str(ipaddress.IPv4Address(ip))
def parse_pmp_map(raw,port):
    if len(raw)!=16:raise ValueError("invalid NAT-PMP map response")
    v,op,result,epoch,internal,external,lifetime=struct.unpack("!BBHIHHI",raw)
    if v!=0 or op!=129 or result or internal!=port:raise OSError(f"NAT-PMP map mismatch/result {result}")
    return external,lifetime

class GatewayLease:
    def __init__(self,gateway,port,protocol="auto",lifetime=120,local_ip=None):
        self.gateway=ipaddress.ip_address(gateway)
        if self.gateway.is_multicast or self.gateway.is_unspecified or self.gateway.is_loopback:
            raise ValueError("provide your own gateway's unicast interface IP")
        self.port=port;self.protocol=protocol;self.ttl=lifetime
        self.endpoint=None;self.granted=0;self.local_ip=local_ip;self.nonce=secrets.token_bytes(12)
        self.stop=threading.Event();self.thread=None
    def _socket(self):
        s=socket.socket(socket.AF_INET if self.gateway.version==4 else socket.AF_INET6,socket.SOCK_DGRAM)
        if self.local_ip:s.bind((self.local_ip,0))
        s.connect((str(self.gateway),5351))
        return s
    def _exchange(self,s,req):
        for delay in (.25,.5,1.0):
            s.settimeout(delay);s.send(req)
            try:return s.recv(1100)
            except socket.timeout:pass
        raise TimeoutError("gateway did not answer")
    def _map(self,lifetime,protocol):
        suggested=self.endpoint.port if self.endpoint else self.port
        with self._socket() as s:
            if protocol=="pcp":
                request=pcp_request(s.getsockname()[0],self.port,self.nonce,lifetime,suggested,self.endpoint.ip if self.endpoint else "::")
                return parse_pcp(self._exchange(s,request),self.port,self.nonce)
            if self.gateway.version!=4:raise ValueError("NAT-PMP requires IPv4")
            ip=parse_pmp_address(self._exchange(s,b"\x00\x00"))
            port,ttl=parse_pmp_map(self._exchange(s,pmp_request(self.port,lifetime,suggested)),self.port)
            return Endpoint(ip,port),ttl
    def acquire(self):
        last=None
        for protocol in (("pcp","pmp") if self.protocol=="auto" else (self.protocol,)):
            try:
                self.endpoint,self.granted=self._map(self.ttl,protocol)
                if self.granted<=0:raise OSError("gateway granted no lifetime")
                self.protocol=protocol;return self.endpoint
            except (OSError,ValueError) as error:last=error
        raise OSError(f"no local gateway mapping: {last}")
    def maintain(self,callback=print):
        if self.endpoint is None:raise RuntimeError("acquire first")
        def run():
            wait=max(1,self.granted/2)
            while not self.stop.wait(wait):
                try:
                    updated,granted=self._map(self.ttl,self.protocol)
                    if granted<=0:raise OSError("expired")
                    if updated!=self.endpoint:callback(f"mapping changed: {updated}; re-share if required")
                    self.endpoint=updated; self.granted=granted;wait=max(1,granted/2)
                except (OSError,ValueError) as e:
                    callback(f"mapping refresh failed: {e}");wait=5
        self.thread=threading.Thread(target=run,daemon=True);self.thread.start()
    def close(self):
        self.stop.set()
        if self.thread:self.thread.join(5)
        if self.endpoint:
            try:self._map(0,self.protocol)
            except (OSError,ValueError):pass
