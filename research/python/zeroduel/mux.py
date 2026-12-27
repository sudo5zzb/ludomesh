"""One physical UDP socket per address family, multiplex all pair sessions by room ID.
Only bounded packet demux; cryptographic acceptance still belongs to each Peer.
"""
import socket,collections

class SharedSocket:
    def __init__(self,host,port=0,family=4,max_queue=256):
        self.sock=socket.socket(socket.AF_INET if family==4 else socket.AF_INET6,socket.SOCK_DGRAM)
        if family==6:self.sock.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,1)
        self.sock.bind((host,port));self.sock.setblocking(False)
        self.channels={};self.max_queue=max_queue;self.ignored=0;self.dropped=0;self.sent=0;self.received=0
    def create_channel(self,room_id):
        if len(room_id)!=16 or room_id in self.channels:raise ValueError("room ID")
        channel=Channel(self,room_id);self.channels[room_id]=channel;return channel
    def pump(self):
        for _ in range(2048):
            try:wire,addr=self.sock.recvfrom(1201)
            except (BlockingIOError,InterruptedError):break
            except OSError:break
            self.received+=1
            if len(wire)<21 or len(wire)>1200 or wire[:4]!=b"ZD01":
                self.ignored+=1;continue
            c=self.channels.get(wire[5:21])
            if c is None:self.ignored+=1;continue
            if len(c.queue)>=self.max_queue:self.dropped+=1;continue
            c.queue.append((wire,addr))
    def close(self):
        self.sock.close();self.channels.clear()

class Channel:
    def __init__(self,mux,room_id):
        self.mux=mux;self.room_id=room_id;self.queue=collections.deque()
    def getsockname(self):return self.mux.sock.getsockname()
    def sendto(self,wire,addr):
        out=self.mux.sock.sendto(wire,addr);self.mux.sent+=1;return out
    def recvfrom(self,n):
        if not self.queue:raise BlockingIOError
        wire,addr=self.queue.popleft();return wire[:n],addr
    def close(self):self.mux.channels.pop(self.room_id,None)
