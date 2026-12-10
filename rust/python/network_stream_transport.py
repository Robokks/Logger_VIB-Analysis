"""Experimental nwstreams adapter for the same durable VIB1 protocol.

One binary LabVIEW String element per entire VIB1 frame, one reverse String
per VHR1/VAK1. Credit window = 1. No native NI SDK or LabVIEW code required
on workstation, but real endpoint qualification remains necessary.
"""
import struct,threading
from wave_tcp import HEADER,MAX_BYTES
def decode_string(flat):
    if len(flat)<8:raise ValueError("Short Network Streams element")
    total,n=struct.unpack_from("<II",flat)
    if total!=len(flat) or total!=8+n+(n%2) or n>HEADER.size+MAX_BYTES:raise ValueError("Network Streams element length/count mismatch")
    return memoryview(flat)[8:8+n]
class NetworkStreamsTransport:
    def __init__(self,host,port=None,data_url="data/writer",ack_url="ack/reader",nw=None):
        if nw is None:
            try:import nwstreams as nw
            except ImportError as exc:raise RuntimeError("Install optional nwstreams 0.4.1 adapter; see RELIABLE_RECORDING.md") from exc
        self.nw=nw;self.session=None;self.closed=False;self.lock=threading.Lock();self.pending=memoryview(b"");self.timeout=2.
        try:
            self.session=nw.connect(host,port=port or None,timeout=3.)
            self.reader=self.session.open_reader(data_url,"vib/data/reader",nw.STRING,buffer_size=1,timeout=3.)
            self.writer=self.session.open_writer(ack_url,"vib/ack/writer",nw.STRING,buffer_size=1,timeout=3.)
        except Exception as exc:
            self.close()
            if isinstance(exc,(OSError,nw.ProtocolError)):raise OSError(str(exc)) from exc
            raise
    def settimeout(self,seconds):self.timeout=min(seconds,2.)
    def recv_into(self,target):
        if self.closed:return 0
        if not self.pending:
            try:flat=self.reader.read_raw(timeout=self.timeout)
            except self.nw.StreamClosed as exc:raise EOFError(str(exc)) from exc
            data=decode_string(flat)
            if len(data)<HEADER.size:raise ValueError("Short VIB1 Network Streams frame")
            h=HEADER.unpack_from(data)
            if len(data)!=HEADER.size+h[-2]:raise ValueError("Network Streams requires one whole VIB1 frame per element")
            self.pending=data
        n=min(len(target),len(self.pending));target[:n]=self.pending[:n];self.pending=self.pending[n:];return n
    def sendall(self,data):
        if self.closed:raise EOFError("Network Streams disconnected")
        if len(data)!=28:raise ValueError("Invalid reverse control message")
        try:self.writer.write(bytes(data),timeout=self.timeout)
        except self.nw.StreamClosed as exc:raise EOFError(str(exc)) from exc
    def shutdown(self,*args):self.close()
    def close(self):
        with self.lock:
            if self.closed:return
            self.closed=True;session=self.session;self.session=None
        if session:
            try:session.close()
            except (OSError,self.nw.ProtocolError):pass
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
