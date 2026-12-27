"""Minimal UDP rendezvous; no gameplay forwarding. Research prototype, not ICE.
All datagrams fixed-size; a source-address cookie must be returned before pairing.
"""
import argparse, hashlib, hmac, ipaddress, secrets, socket, struct, time
from dataclasses import dataclass, field
from .invite import Endpoint, Room, b64, unb64

MAGIC = b"ZDR2"
REQUEST, CHALLENGE, REGISTER, MATCH, WAIT = range(1, 6)
# kind, role, opaque room tag, client nonce, return-route cookie, one endpoint
WIRE = struct.Struct("!4sBB16s16s32sB16sH")
ZERO = bytes(32)
EMPTY = (0, bytes(16), 0)
BUCKET = 30

def invite(room):
    return "ZD2." + b64(room.room_id + room.secret)

def parse_invite(code):
    if not code.startswith("ZD2.") or len(code) != 68:
        raise ValueError("invalid rendezvous invite")
    data = unb64(code[4:])
    if len(data) != 48:
        raise ValueError("invalid room")
    return Room(data[:16], data[16:])

def room_tag(room):
    # Server learns only an opaque matching key, not the game's authentication secret.
    return hmac.digest(room.secret, b"ZD2/rendezvous/" + room.room_id, "sha256")[:16]

def encode(kind, role, tag, nonce, cookie=ZERO, endpoint=None):
    tail = EMPTY
    if endpoint is not None:
        addr = ipaddress.ip_address(endpoint.ip)
        tail = (addr.version, addr.packed.ljust(16, b"\0"), endpoint.port)
    return WIRE.pack(MAGIC, kind, role, tag, nonce, cookie, *tail)

def decode(packet):
    if len(packet) != WIRE.size:
        raise ValueError("invalid packet length")
    magic, kind, role, tag, nonce, cookie, family, raw, port = WIRE.unpack(packet)
    if magic != MAGIC or kind not in (REQUEST, CHALLENGE, REGISTER, MATCH, WAIT) or role not in (0, 1):
        raise ValueError("invalid packet type")
    if kind == MATCH:
        if family not in (4, 6) or (family == 4 and raw[4:] != bytes(12)):
            raise ValueError("invalid endpoint")
        ep = Endpoint(str(ipaddress.ip_address(raw[:4] if family == 4 else raw)), port)
    else:
        if (family, raw, port) != EMPTY:
            raise ValueError("unexpected endpoint")
        ep = None
    return kind, role, tag, nonce, cookie, ep

@dataclass
class Registration:
    endpoint: Endpoint
    nonce: bytes
    cookie: bytes
    expires: float
    last_reply: float = -1e9

class Pairing:
    def __init__(self, secret=None, ttl=90, max_rooms=10000):
        self.secret = secret or secrets.token_bytes(32)
        self.ttl = ttl
        self.max_rooms = max_rooms
        self.rooms = {}
        self.stats = dict(received=0, challenges=0, registrations=0, matches_sent=0, waits=0, ignored=0)
        self.last_gc = -1e9

    def _cookie(self, ep, role, tag, nonce, bucket):
        return hmac.digest(self.secret, b"ZD2/cookie/" + str(ep).encode() + bytes([role]) + tag + nonce + struct.pack("!q", bucket), "sha256")

    def gc(self, now):
        if now - self.last_gc < 1:
            return
        self.last_gc = now
        for key, members in list(self.rooms.items()):
            for role, r in list(members.items()):
                if r.expires <= now:
                    del members[role]
            if not members:
                del self.rooms[key]

    def receive(self, packet, endpoint, now=None):
        """Return (destination, response) pairs, always bounded. No game protocol accepted."""
        now = time.monotonic() if now is None else now
        self.stats["received"] += 1
        self.gc(now)
        try:
            kind, role, tag, nonce, cookie, _ = decode(packet)
        except (ValueError, struct.error):
            self.stats["ignored"] += 1
            return []
        bucket = int(now // BUCKET)
        if kind == REQUEST and cookie == ZERO:
            self.stats["challenges"] += 1
            return [(endpoint, encode(CHALLENGE, role, tag, nonce, self._cookie(endpoint, role, tag, nonce, bucket)))]
        if kind != REGISTER or not any(hmac.compare_digest(cookie, self._cookie(endpoint, role, tag, nonce, b)) for b in (bucket, bucket-1)):
            self.stats["ignored"] += 1
            return []
        key = (tag, endpoint.version)
        if key not in self.rooms and len(self.rooms) >= self.max_rooms:
            self.stats["ignored"] += 1
            return []
        members = self.rooms.setdefault(key, {})
        previous = members.get(role)
        if previous and previous.expires > now and previous.nonce != nonce:
            # A room is single-use; do not replace an existing role with a different client.
            self.stats["ignored"] += 1
            return []
        last = previous.last_reply if previous and previous.endpoint == endpoint else -1e9
        members[role] = Registration(endpoint, nonce, cookie, now+self.ttl, last)
        self.stats["registrations"] += 1
        if 1-role not in members or members[1-role].expires <= now:
            self.stats["waits"]+=1
            return [(endpoint, encode(WAIT,role,tag,nonce,cookie))]
        result = []
        for destination_role in (0, 1):
            own, other = members[destination_role], members[1-destination_role]
            if now-own.last_reply < .5:
                continue
            own.last_reply = now
            result.append((own.endpoint, encode(MATCH, destination_role, tag, own.nonce, own.cookie, other.endpoint)))
        self.stats["matches_sent"] += len(result)
        return result

class Client:
    def __init__(self, peer, endpoint, wait_seconds=300, start_delay=0):
        if endpoint.version not in peer.sockets:
            raise ValueError("rendezvous socket family unavailable")
        self.peer, self.endpoint = peer, endpoint
        self.tag = room_tag(peer.room)
        self.nonce = secrets.token_bytes(16)
        self.cookie = ZERO
        self.cookie_at = -1e9
        self.next_send = -1e9
        self.delay = 1
        self.done = False
        self.started = peer.clock()+start_delay
        self.wait_seconds=wait_seconds
        self.match_at=None
        self.sent = self.received = 0
        self.matched = None

    def tick(self, now):
        if now<self.started:return
        if self.done or self.peer.state == "connected" or now-self.started > self.wait_seconds or (self.match_at is not None and now-self.match_at>20):
            self.done = True
            return
        if now < self.next_send:return
        if now-self.cookie_at > 25 and self.cookie != ZERO:
            self.cookie = ZERO
            self.next_send = now
            self.delay = 1
        if now < self.next_send:
            return
        packet = encode(REQUEST if self.cookie == ZERO else REGISTER, self.peer.role, self.tag, self.nonce, self.cookie)
        try:
            self.peer.sockets[self.endpoint.version].sendto(packet, self.endpoint.socket_addr)
            self.sent += 1
        except OSError:
            pass
        self.next_send = now + self.delay
        self.delay = min(15, self.delay*2)

    def consume(self, packet, ep, now):
        if ep != self.endpoint or self.done:
            return
        try:
            kind, role, tag, nonce, cookie, candidate = decode(packet)
        except (ValueError, struct.error):
            return
        if (role, tag, nonce) != (self.peer.role, self.tag, self.nonce):
            return
        if kind == CHALLENGE and self.cookie == ZERO and cookie != ZERO:
            self.received += 1
            self.cookie, self.cookie_at = cookie, now
            self.delay, self.next_send = 1, now
            self.tick(now)
        elif kind == WAIT and self.cookie != ZERO and hmac.compare_digest(cookie,self.cookie):
            self.received+=1
            self.delay=1
            self.next_send=now+20
        elif kind == MATCH and self.cookie != ZERO and hmac.compare_digest(cookie, self.cookie):
            self.received += 1
            self.matched = candidate
            self.peer.add_candidates([candidate], priority=True)
            if self.match_at is None:self.match_at=now
            self.next_send=now+4 # bounded retry if peer auth fails or peer rebinds before connecting
            self.delay=1

class Race:
    """Stagger optional community rendezvous nodes. Each node may fail independently.
    A working direct path stops all service traffic, never forwards gameplay.
    """
    def __init__(self,peer,endpoints,wait_seconds=300,stagger=3):
        self.peer=peer
        endpoints=list(dict.fromkeys(e for e in endpoints if e.version in peer.sockets))[:4]
        if not endpoints:raise ValueError("no reachable-address-family rendezvous config")
        self.clients=[Client(peer,e,wait_seconds,idx*stagger) for idx,e in enumerate(endpoints)]
    @property
    def sent(self):return sum(c.sent for c in self.clients)
    @property
    def received(self):return sum(c.received for c in self.clients)
    @property
    def done(self):return all(c.done for c in self.clients)
    def tick(self,now):
        for c in self.clients:c.tick(now)
    def consume(self,packet,ep,now):
        for c in self.clients:
            if c.endpoint==ep:c.consume(packet,ep,now);break

class Server:
    def __init__(self, endpoint, ttl=90, max_rooms=10000, ephemeral=False, bind_any=False):
        self.pairing = Pairing(ttl=ttl, max_rooms=max_rooms)
        self.sock = socket.socket(socket.AF_INET if endpoint.version==4 else socket.AF_INET6, socket.SOCK_DGRAM)
        if endpoint.version == 6:
            self.sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        host=("0.0.0.0" if endpoint.version==4 else "::") if bind_any else endpoint.ip
        self.sock.bind((host,0 if ephemeral else endpoint.port))
        self.sock.setblocking(False)

    def step(self):
        for _ in range(256):
            try:
                packet, addr = self.sock.recvfrom(WIRE.size+1)
            except BlockingIOError:
                break
            try:
                ep = Endpoint.from_addr(addr)
            except ValueError:
                continue
            for to, response in self.pairing.receive(packet, ep):
                try:
                    self.sock.sendto(response, to.socket_addr)
                except OSError:
                    pass

    def close(self):
        self.sock.close()

def main():
    p=argparse.ArgumentParser(description="ZeroDuel matchmaking only; never relays game data")
    p.add_argument("--listen", default="127.0.0.1:33333", help="numeric bind address (use a specific supported IP)")
    p.add_argument("--bind-any", action="store_true", help="explicitly listen on every interface of the selected address family")
    p.add_argument("--max-rooms", type=int, default=10000)
    a=p.parse_args()
    server=Server(Endpoint.parse(a.listen),max_rooms=a.max_rooms,bind_any=a.bind_any)
    print("RENDEZVOUS", server.sock.getsockname(), flush=True)
    try:
        while True:
            server.step()
            time.sleep(.002)
    except KeyboardInterrupt:
        print(server.pairing.stats, flush=True)
    finally:
        server.close()

if __name__ == "__main__":
    main()
