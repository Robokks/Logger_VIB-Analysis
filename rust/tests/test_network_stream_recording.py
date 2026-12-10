"""Network Streams adapter contract with stand-in string endpoints (not NI hardware)."""
import os,sys,pathlib,struct,threading,tempfile,unittest
os.environ.setdefault("QT_QPA_PLATFORM","windows")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from PySide6 import QtWidgets
from unittest.mock import patch
from network_stream_transport import NetworkStreamsTransport,decode_string
from wave_tcp import Frame,encode,NO_TRIGGER,receive
from reliable_tcp import HELLO,ACK
from dashboard import Receiver
from acquisition_part1 import defaults
from run_data import Run
from test_dashboard_review import wait
class FakeNW:
    STRING=object()
    class ProtocolError(Exception):pass
    class StreamClosed(ProtocolError):pass
    def __init__(self):
        self.seq=0;self.index=0;self.calls=0;self.hello=[];self.acks=[];self.forced=False
    def connect(self,*args,**kw):
        self.calls+=1;return Endpoint(self)
class Endpoint:
    def __init__(self,nw):self.nw=nw;self.pending=False
    def open_reader(self,*a,**k):assert k["buffer_size"]==1;return self
    def open_writer(self,*a,**k):assert k["buffer_size"]==1;return self
    def close(self):pass
    def write(self,data,timeout):
        tag,run,seq,index=HELLO.unpack(data)
        if tag==b"VHR1":
            self.nw.hello.append((run,seq,index));self.nw.seq=seq;self.nw.index=index;self.pending=False
        elif tag==b"VAK1":
            self.nw.acks.append((run,seq,index));self.nw.seq=seq;self.nw.index=index;self.pending=False
        else:raise AssertionError("Wrong tag")
    def read_raw(self,timeout):
        n=self.nw
        if n.seq==2 and not n.forced:n.forced=True;raise n.StreamClosed("simulated endpoint drop")
        assert not self.pending;self.pending=True
        x=np.stack([np.arange(n.index,n.index+10,dtype=np.float32),np.arange(n.index,n.index+10,dtype=np.float32)+1000])
        h,p=encode(Frame(7,n.seq,n.index,NO_TRIGGER,1000.,0,x));v=h+bytes(p)
        return struct.pack("<II",8+len(v)+(len(v)%2),len(v))+v+b"\x00"*(len(v)%2)
class NSAdapterTest(unittest.TestCase):
    def test_strict_flattened_length(self):
        with self.assertRaises(ValueError):decode_string(struct.pack("<II",100,1)+b"x\x00")
    def test_replay_pipeline_every_sample(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        fake=FakeNW()
        with tempfile.TemporaryDirectory() as tmp,patch("acquisition_pipeline.Pipeline.connect",lambda self:NetworkStreamsTransport("mock",nw=fake)):
            rx=Receiver("mock",0,200,0,1,1,0,settings={"reliable":True,"transport":"Network Streams"})
            try:
                rx.capture_command("arm",dict(rows=defaults(),folder=tmp,seconds=.1,mode="Manual",channel=0,threshold=0,storage="TDMS engineering"));rx.capture_command("fire");rx.start()
                self.assertTrue(wait(lambda:rx.capture_status[0] in ("COMPLETE","FAULT"),15),str(rx.capture_status));self.assertEqual(rx.capture_status[0],"COMPLETE",str(rx.capture_status))
                r=Run(rx.capture_status[3]);self.assertEqual(r.count,100);np.testing.assert_array_equal(r.extract("CH001")[1],np.arange(100));np.testing.assert_array_equal(r.extract("CH002")[1],np.arange(100)+1000)
                self.assertIn((7,2,20),fake.hello);self.assertGreaterEqual(rx.pipeline.reconnects,1);self.assertEqual(fake.acks[:10],[(7,i,10*i) for i in range(1,11)])
                del r
            finally:rx.stop();self.assertTrue(rx.wait(15000))
if __name__=="__main__":unittest.main(verbosity=2)
