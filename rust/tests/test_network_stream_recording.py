"""Deterministic Network Streams stand-in: actual adapter, pipeline and TDMS.
No Qt event pumping, DSP timing, or sleep-based trigger/disconnect scheduling.
Real NI endpoints are NOT exercised.
"""
import os,sys,pathlib,struct,threading,tempfile,unittest,time,queue,socket,faulthandler
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from network_stream_transport import NetworkStreamsTransport,decode_string
from wave_tcp import Frame,encode,NO_TRIGGER
from reliable_tcp import HELLO
from acquisition_part1 import defaults
from acquisition_pipeline import Pipeline
from run_data import Run
class FakeNW:
    STRING=object()
    class ProtocolError(Exception):pass
    class StreamClosed(ProtocolError):pass
    def __init__(self,drop_at=3):
        self.seq=0;self.index=0;self.hello=[];self.acks=[];self.forced=False;self.drop_at=drop_at
        self.first_ack=threading.Event();self.release=threading.Event();self.finished=threading.Event();self.stop=threading.Event()
    def connect(self,*args,**kw):return Endpoint(self)
class Endpoint:
    def __init__(self,nw):self.nw=nw;self.pending=False
    def open_reader(self,*a,**k):assert k["buffer_size"]==1;return self
    def open_writer(self,*a,**k):assert k["buffer_size"]==1;return self
    def close(self):pass
    def write(self,data,timeout):
        tag,run,seq,index=HELLO.unpack(data);n=self.nw
        if tag==b"VHR1":
            n.hello.append((run,seq,index));n.seq=seq;n.index=index;self.pending=False
        elif tag==b"VAK1":
            assert self.pending and (run,seq,index)==(7,n.seq+1,n.index+10)
            n.acks.append((run,seq,index));n.seq=seq;n.index=index;self.pending=False
            if seq==1:n.first_ack.set()
            if seq==31:n.finished.set()
        else:raise AssertionError("Wrong tag")
    def read_raw(self,timeout):
        n=self.nw
        if n.seq==1 and not n.release.wait(10):raise TimeoutError("test trigger gate timed out")
        if n.seq>=31:
            if not n.stop.wait(10):raise TimeoutError("test completion gate timed out")
            raise n.StreamClosed("test finished")
        if n.seq==n.drop_at and not n.forced:n.forced=True;raise n.StreamClosed("simulated endpoint drop")
        assert not self.pending;self.pending=True
        x=np.stack([np.arange(n.index,n.index+10,dtype=np.float32),np.arange(n.index,n.index+10,dtype=np.float32)+1000])
        h,p=encode(Frame(7,n.seq,n.index,NO_TRIGGER,1000.,0,x));v=h+bytes(p)
        return struct.pack("<II",8+len(v)+(len(v)%2),len(v))+v+b"\x00"*(len(v)%2)
class NSAdapterTest(unittest.TestCase):
    def test_strict_flattened_length(self):
        with self.assertRaises(ValueError):decode_string(struct.pack("<II",100,1)+b"x\x00")
    def test_replay_pipeline_every_sample(self):
        for drop_at in (3,12,25):
            with self.subTest(drop_at=drop_at),tempfile.TemporaryDirectory() as tmp:
                fake=FakeNW(drop_at)
                o=SimpleNamespace(host="mock",port=0,settings={"reliable":True,"transport":"Network Streams"},stop_flag=threading.Event(),guard=threading.Lock(),sock=None,calibration=None,online=SimpleNamespace(emit=lambda *args:None),trigger=None,events=[],commands=queue.Queue(8),capture=None,capture_status=("ARMING",0,0,""))
                o.commands.put(("arm",dict(rows=defaults(),folder=tmp,seconds=.3,mode="Manual",channel=0,threshold=0,storage="TDMS engineering")))
                pipe=Pipeline(o)
                with patch.object(pipe,"connect",lambda:NetworkStreamsTransport("mock",nw=fake)):
                    pipe.start()
                    try:
                        def diagnostic():return f"{o.capture_status} received={pipe.received} writer={pipe.committed} failure={pipe.failure} acks={len(fake.acks)}"
                        self.assertTrue(fake.first_ack.wait(10),diagnostic());self.assertEqual(o.capture_status[0],"ARMED",diagnostic())
                        o.commands.put(("fire",None));fake.release.set()
                        if not fake.finished.wait(30):
                            faulthandler.dump_traceback()
                            self.fail(diagnostic())
                        self.assertEqual(o.capture_status[0],"COMPLETE",diagnostic())
                        run=Run(o.capture_status[3])
                        try:
                            self.assertEqual(run.count,300);self.assertEqual(run.meta["first_sample"],10)
                            np.testing.assert_array_equal(run.extract("CH001")[1],np.arange(10,310))
                            np.testing.assert_array_equal(run.extract("CH002")[1],np.arange(10,310)+1000)
                            self.assertTrue(fake.forced);self.assertIn((7,drop_at,10*drop_at),fake.hello)
                            self.assertEqual(fake.acks,[(7,i,10*i) for i in range(1,32)])
                            self.assertEqual(pipe.reconnects,1);self.assertIsNone(pipe.failure)
                        finally:run.close()
                    finally:
                        o.stop_flag.set();fake.release.set();fake.stop.set()
                        pipe.network.join(10);pipe.writer.join(10)
                        self.assertFalse(pipe.network.is_alive(),"receiver not stopped");self.assertFalse(pipe.writer.is_alive(),"writer not stopped")
if __name__=="__main__":unittest.main(verbosity=2)
