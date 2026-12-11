"""Versioned synthetic waveform TCP transport. Not the NI Network Streams protocol."""
import socket,struct,zlib,threading,time
from dataclasses import dataclass
import numpy as np
from vibration import load_dll,Simulator
from simulator_signals import Signals,MODES
FS=102400.
BLOCK=5120
# magic, version, header bytes, run, seq, first, trigger, fs, channels,
# samples, flags, payload bytes, payload crc32. Little endian, channel-major f32.
HEADER=struct.Struct("<4sHHQQQQdIIIII")
NO_TRIGGER=2**64-1
MAX_BYTES=160*65536*4
@dataclass(frozen=True)
class Frame:
    run:int
    seq:int
    first:int
    trigger:int
    fs:float
    flags:int
    data:np.ndarray
def exact(s,n):
    b=bytearray(n);v=memoryview(b);offset=0
    while offset<n:
        k=s.recv_into(v[offset:])
        if k==0:raise EOFError("Waveform connection closed")
        offset+=k
    return b
def encode(f):
    x=np.ascontiguousarray(f.data,dtype="<f4")
    if x.ndim!=2:raise ValueError("Expected channel-major waveform")
    c,n=x.shape
    if not 1<=c<=160 or not 1<=n<=65536 or not np.isfinite(f.fs) or not 1<=f.fs<=1e6:raise ValueError("Invalid waveform dimensions")
    p=memoryview(x).cast("B")
    h=HEADER.pack(b"VIB1",1,HEADER.size,f.run,f.seq,f.first,f.trigger,f.fs,c,n,f.flags,len(p),zlib.crc32(p))
    return h,p
def receive(s):
    magic,version,hs,run,seq,first,trigger,fs,c,n,flags,size,crc=HEADER.unpack(exact(s,HEADER.size))
    if magic!=b"VIB1" or version!=1 or hs!=HEADER.size or not 1<=c<=160 or not 1<=n<=65536 or size!=c*n*4 or size>MAX_BYTES or not np.isfinite(fs) or not 1<=fs<=1e6 or first+n>2**64-1:raise ValueError("Invalid waveform header")
    if flags&~7 or (flags&1 and not first<=trigger<first+n) or (not flags&1 and trigger!=NO_TRIGGER):raise ValueError("Invalid trigger or flags")
    p=exact(s,size)
    if zlib.crc32(p)!=crc:raise ValueError("Waveform CRC mismatch")
    return Frame(run,seq,first,trigger,fs,flags,np.frombuffer(p,dtype="<f4").reshape(c,n))
class Continuity:
    def __init__(self):self.last=None
    def check(self,f):
        if f.flags&6 or not np.isfinite(f.data).all():raise ValueError("Source gap or corrupt waveform")
        if self.last is not None:
            prev=self.last
            if f.run!=prev[0] or f.seq!=prev[1]+1 or f.first!=prev[2] or (f.fs,f.data.shape)!=prev[3]:raise ValueError("Stream discontinuity or configuration change")
        self.last=(f.run,f.seq,f.first+f.data.shape[1],(f.fs,f.data.shape))
class Server:
    """Single-client simulation. Restart run on each connection; no hardware."""
    def __init__(self,host="127.0.0.1",port=5501,channels=128,dll=None,limit=None,threshold=.5,trigger_channel=0,falling=False,fs=FS,signal_mode="Fixed tones",reliable=False,disconnect_at=None,disconnect_partial=False):
        if not 1<=channels<=160 or not 0<=trigger_channel<channels or not np.isfinite(threshold):raise ValueError("Invalid simulator settings")
        if fs not in (25600,51200,102400,204800):raise ValueError("Unsupported simulator sample rate")
        if signal_mode not in MODES:raise ValueError("Invalid signal mode")
        self.signal_mode=signal_mode;self.reliable=reliable;self.disconnect_at=disconnect_at;self.disconnect_partial=disconnect_partial;self.replays=0;self._forced=False
        self.fs=float(fs);self.block=round(fs*.05)
        self.host=host;self.port=port;self.channels=channels;self.dll=dll;self.limit=limit
        self.threshold=threshold;self.trigger_channel=trigger_channel;self.falling=falling
        self.stop_event=threading.Event();self.ready=threading.Event();self.arm=threading.Event();self.manual=threading.Event();self.impulse=threading.Event()
        self.error=None;self.status="Idle";self.sent=0;self.run_id=0;self.replay=None
    def stop(self):self.stop_event.set()
    def serve(self):
        replay=None
        try:
            lib=load_dll(self.dll)
            with socket.socket() as listener:
                listener.bind((self.host,self.port));listener.listen(1);listener.settimeout(.25)
                self.port=listener.getsockname()[1];self.status="Listening";self.ready.set()
                while not self.stop_event.is_set():
                    try:client,addr=listener.accept()
                    except socket.timeout:continue
                    with client:
                        client.settimeout(2);client.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                        self.status="Streaming"
                        if self.reliable:
                            from reliable_tcp import ReplaySender
                            if replay is None or replay.finished:
                                if replay:replay.close()
                                self.sent=0;self.run_id+=1;replay=ReplaySender(self._frames(lib),self.run_id);self.replay=replay
                            else:self.replays+=1
                            def force(f):
                                if not self._forced and self.disconnect_at is not None and f.seq==self.disconnect_at:self._forced=True;return "partial" if self.disconnect_partial else "ack"
                                return False
                            try:replay.session(client,self.stop_event,force)
                            except (OSError,EOFError):pass
                            except ValueError as exc:
                                self.error=str(exc);self.status="Fault";return
                        else:
                            self.sent=0;self.run_id+=1
                            try:self._stream(lib,client)
                            except (OSError,EOFError):pass
                    self.status="Listening"
                    if self.limit is not None and (not self.reliable or replay.finished):break
        except Exception as exc:self.error=str(exc);self.status="Fault"
        finally:
            if replay:replay.close()
            if self.error is None:self.status="Stopped"
            self.ready.set()
    def _stream(self,lib,client):
        for f in self._frames(lib):
            h,p=encode(f);client.sendall(h);client.sendall(p)
    def _frames(self,lib):
        signals=Signals(self.channels,self.fs,self.signal_mode);prev=None;armed=True
        with Simulator(lib,self.channels,self.fs,self.block) as sim:
            for c in range(self.channels):sim.configure(c,frequency=1000+50*(c%20),peak=1+c*.01,phase=.015*c)
            sim.reset(self.run_id,0);sim.arm(self.trigger_channel,self.threshold,self.falling)
            t0=time.monotonic();i=0
            while not self.stop_event.is_set() and (self.limit is None or i<self.limit):
                delay=t0+i*self.block/self.fs-time.monotonic()
                if delay>0 and self.stop_event.wait(delay):break
                if self.arm.is_set():self.arm.clear();sim.arm(self.trigger_channel,self.threshold,self.falling);armed=True
                manual=self.manual.is_set()
                if manual:self.manual.clear()
                first=i*self.block
                if self.signal_mode=="Fixed tones":
                    x,m=sim.generate(self.block);trigger=int(m.trigger_sample);flags=int(m.flags)
                else:
                    x=signals.block(first,self.block);trigger=NO_TRIGGER;flags=0
                if self.impulse.is_set():self.impulse.clear();x[self.trigger_channel,self.block//2:self.block//2+8]+=20.
                if self.signal_mode!="Fixed tones":
                    y=x[self.trigger_channel];before=np.r_[y[0] if prev is None else prev,y[:-1]];prev=float(y[-1])
                    hits=np.flatnonzero((before>self.threshold)&(y<=self.threshold) if self.falling else (before<self.threshold)&(y>=self.threshold))
                    if len(hits) and (armed or self.signal_mode=="Shock / transient"):trigger=first+int(hits[0]);flags|=1;armed=False
                if manual:trigger=first;flags|=1
                i+=1;self.sent=i
                yield Frame(self.run_id,i-1,first,trigger,self.fs,flags,x)
