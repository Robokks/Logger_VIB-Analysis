"""Independent network and recorder threads. Only the analysis queue is lossy."""
import queue,socket,threading,time
import numpy as np
from wave_tcp import receive,Continuity,Frame,NO_TRIGGER
from reliable_tcp import hello,ack
from acquisition_part1 import EventCapture
class Pipeline:
    def __init__(self,owner):
        self.o=owner;self.raw=queue.Queue(8);self.analysis=queue.Queue(4);self.done=threading.Event();self.writer_done=threading.Event()
        self.received=0;self.committed=0;self.skipped=0;self.reconnects=0;self.failure=None;self.analysis_failure="";self.next_index=0;self.next_seq=0;self.run_id=0
        self.network=threading.Thread(target=self.read,name="waveform-receiver");self.writer=threading.Thread(target=self.write,name="tdms-writer")
    def start(self):self.writer.start();self.network.start()
    def put(self,q,item):
        while not self.o.stop_flag.is_set() and not self.writer_done.is_set():
            try:q.put(item,timeout=.1);return True
            except queue.Full:pass
        return False
    def connect(self):
        if self.o.settings.get("transport")=="JKI Waveforms":
            from jki_waveform_transport import JkiWaveformTransport
            return JkiWaveformTransport(self.o.host,self.o.settings.get("jki_local","PC"),self.o.settings.get("jki_remote","RT"))
        if self.o.settings.get("transport")=="Network Streams":
            from network_stream_transport import NetworkStreamsTransport
            return NetworkStreamsTransport(self.o.host,self.o.settings.get("ns_port"),self.o.settings.get("ns_data","data/writer"),self.o.settings.get("ns_ack","ack/reader"))
        return socket.create_connection((self.o.host,self.o.port),timeout=3)
    def read(self):
        o=self.o;reliable=o.settings.get("reliable",False);jki=o.settings.get("transport")=="JKI Waveforms";continuity=Continuity();deadline=None
        try:
            while not o.stop_flag.is_set() and not self.writer_done.is_set():
                try:
                    with self.connect() as sock:
                        if jki:continuity=Continuity()
                        with o.guard:o.sock=sock
                        if not jki:sock.settimeout(10 if reliable else 3)
                        if reliable and not jki:hello(sock,self.run_id,self.next_seq,self.next_index)
                        while not o.stop_flag.is_set() and not self.writer_done.is_set():
                            f=sock.receive_frame() if jki else receive(sock)
                            if reliable and (not f.run or self.run_id not in (0,f.run) or f.seq!=self.next_seq or f.first!=self.next_index):raise ValueError("Replay response does not match acknowledged sample index")
                            continuity.check(f);self.received+=1;deadline=None
                            token=threading.Event()
                            if not self.put(self.raw,(f,token)):return
                            if reliable and not jki:
                                # No ACK until writer has processed and durably checkpointed.
                                while not token.wait(.1):
                                    if self.writer_done.is_set():return
                                if self.failure:return
                                self.run_id=f.run;self.next_seq=f.seq+1;self.next_index=f.first+f.data.shape[1]
                                ack(sock,self.run_id,self.next_seq,self.next_index)
                except (OSError,EOFError) as exc:
                    if o.stop_flag.is_set() or self.writer_done.is_set():break
                    if not reliable and not jki:raise
                    if deadline is None:deadline=time.monotonic()+10
                    if time.monotonic()>=deadline:raise RuntimeError("Replay reconnect failed: "+str(exc))
                    self.reconnects+=1
                    if o.stop_flag.wait(.15):break
                finally:
                    with o.guard:o.sock=None
        except Exception as exc:self.failure=str(exc)
        finally:self.done.set()
    def write(self):
        o=self.o;gains=offsets=None
        try:
            while not self.done.is_set() or not self.raw.empty():
                try:raw,token=self.raw.get(timeout=.1)
                except queue.Empty:continue
                try:
                    c,b=raw.data.shape
                    if gains is None:
                        gains=np.ones((c,1),np.float32);offsets=np.zeros((c,1),np.float32)
                        if o.calibration:gains[:,0]=[v[0] for v in o.calibration[:c]];offsets[:,0]=[v[1] for v in o.calibration[:c]]
                        o.online.emit(c,raw.fs,b)
                    f=raw
                    if np.any(gains!=1) or np.any(offsets!=0):f=Frame(raw.run,raw.seq,raw.first,raw.trigger,raw.fs,raw.flags,np.ascontiguousarray(raw.data*gains+offsets,dtype=np.float32))
                    if not np.isfinite(f.data).all():raise ValueError("Nonfinite calibrated sample")
                    if f.trigger!=NO_TRIGGER:o.trigger=f.trigger;o.events.append((f.run,f.trigger,f.trigger/f.fs));o.events=o.events[-1000:]
                    manual=False
                    while True:
                        try:cmd,value=o.commands.get_nowait()
                        except queue.Empty:break
                        try:
                            if cmd=="arm":
                                if o.capture and o.capture.state in ("ARMED","CAPTURING"):raise ValueError("Recording already active")
                                o.capture=EventCapture(c=c,fs=f.fs,durable=o.settings.get("reliable",False),source=o.settings.get("transport","TCP VIB1"),**value);o.capture_status=o.capture.status()
                            elif cmd=="fire":manual=True
                            elif cmd=="cancel" and o.capture:o.capture.cancel();o.capture_status=o.capture.status()
                        except (ValueError,OSError) as exc:o.capture_status=("FAULT",0,0,str(exc))
                    if o.capture and o.capture.state in ("ARMED","CAPTURING"):
                        try:
                            event=o.capture.feed(raw,f.data,manual);o.capture_status=o.capture.status()
                            if o.capture.state=="FAULT":raise OSError(o.capture.reason)
                            if event is not None:
                                o.trigger=event;o.events.append((f.run,event,event/f.fs));o.events=o.events[-1000:]
                                if o.settings.get("analysis")=="Transient / SRS":f=Frame(f.run,f.seq,f.first,event,f.fs,f.flags|1,f.data)
                        except Exception as exc:
                            try:o.capture.fail(str(exc))
                            finally:o.capture_status=o.capture.status()
                            raise
                    self.committed+=1
                    # Recording is complete before DSP receives the block.
                    while True:
                        try:self.analysis.put_nowait(f);break
                        except queue.Full:
                            try:self.analysis.get_nowait();self.skipped+=1
                            except queue.Empty:pass
                except Exception as exc:
                    self.failure=str(exc);raise
                finally:token.set()
        except Exception as exc:self.failure=str(exc)
        finally:
            if o.capture and o.capture.state in ("ARMED","CAPTURING"):
                try:o.capture.cancel(self.failure or "Source stopped or disconnected")
                except Exception as exc:self.failure=str(exc)
                o.capture_status=o.capture.status()
            if o.capture_status[0]=="ARMING":o.capture_status=("FAULT",0,0,"Source stopped before arming")
            self.writer_done.set()
            if self.failure:
                with o.guard:sock=o.sock
                if sock:
                    try:sock.shutdown(socket.SHUT_RDWR)
                    except OSError:pass
    def join(self):
        # Never report stopped while a disk writer is still active.
        while self.network.is_alive() or self.writer.is_alive():
            self.network.join(.25);self.writer.join(.25)
