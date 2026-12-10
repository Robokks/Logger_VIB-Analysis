"""Reliable TCP VIB1 envelope: committed cumulative sample ACK, replay on reconnect.
A sender must retain unacknowledged source blocks; simulator pauses generation
when the receiver is slower. Real acquisition must spool upstream independently.
"""
import struct,socket,queue,threading
HELLO=struct.Struct("<4sQQQ")
ACK=struct.Struct("<4sQQQ")
def hello(sock,run,seq,index):sock.sendall(HELLO.pack(b"VHR1",run,seq,index))
def ack(sock,run,seq,index):sock.sendall(ACK.pack(b"VAK1",run,seq,index))
def unpack(sock,fmt,magic):
    from wave_tcp import exact
    tag,run,seq,index=fmt.unpack(exact(sock,fmt.size))
    if tag!=magic:raise ValueError("Reliable transport magic mismatch")
    return run,seq,index
class ReplaySender:
    """One outstanding block plus bounded, independently produced source backlog."""
    def __init__(self,frames,run):
        self.frames=iter(frames);self.run=run;self.seq=0;self.index=0;self.pending=None;self.finished=False
        self.queue=queue.Queue(8);self.halt=threading.Event();self.producer_done=threading.Event();self.producer=None;self.error=None;self.high_water=0;self.backpressure=0
    def start(self):
        if self.producer is None:
            self.producer=threading.Thread(target=self.produce,name="simulator-source-spool",daemon=True);self.producer.start()
    def produce(self):
        try:
            for f in self.frames:
                while not self.halt.is_set():
                    try:self.queue.put(f,timeout=.05);self.high_water=max(self.high_water,self.queue.qsize());break
                    except queue.Full:self.backpressure+=1
                if self.halt.is_set():break
        except Exception as exc:self.error=str(exc)
        finally:
            self.frames.close();self.producer_done.set()
    def next_frame(self,stop):
        while not self.halt.is_set() and not stop.is_set():
            try:return self.queue.get(timeout=.1)
            except queue.Empty:
                if self.producer_done.is_set():
                    if self.error:raise ValueError(self.error)
                    return None
        return None
    def close(self):
        self.halt.set()
        if self.producer:self.producer.join(3.)
    def _advance(self):
        f=self.pending;self.seq=f.seq+1;self.index=f.first+f.data.shape[1];self.pending=None
    def session(self,client,stop,disconnect=None):
        from wave_tcp import encode
        run,seq,index=unpack(client,HELLO,b"VHR1")
        if run not in (0,self.run) or (run==0 and (seq or index)):raise ValueError("Unknown replay run")
        if self.pending is not None and (seq,index)==(self.pending.seq+1,self.pending.first+self.pending.data.shape[1]):self._advance()
        if (seq,index)!=(self.seq,self.index):raise ValueError("Replay index outside sender retention; gap")
        self.start()
        while not stop.is_set():
            if self.pending is None:
                self.pending=self.next_frame(stop)
                if self.pending is None:self.finished=True;return
            f=self.pending
            if (f.run,f.seq,f.first)!=(self.run,self.seq,self.index):raise ValueError("Sender discontinuity")
            h,p=encode(f);action=disconnect(f) if disconnect is not None else None;client.sendall(h)
            if action=="partial":
                client.sendall(p[:max(1,len(p)//2)]);client.shutdown(socket.SHUT_RDWR);return
            client.sendall(p)
            if action:
                client.shutdown(socket.SHUT_RDWR);return
            got=unpack(client,ACK,b"VAK1")
            if got!=(f.run,f.seq+1,f.first+f.data.shape[1]):raise ValueError("Invalid committed ACK")
            self._advance()
