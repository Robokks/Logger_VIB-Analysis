"""TDMS committed samples, corruption detection, replay under backpressure and 128-channel GUI modes."""
import os,sys,pathlib,tempfile,threading,time,unittest,socket,subprocess,json
os.environ.setdefault("QT_QPA_PLATFORM","windows")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from PySide6 import QtWidgets,QtTest
from unittest.mock import patch
from dashboard import Dashboard,Receiver
from acquisition_part1 import EventCapture,defaults
from wave_tcp import Server,Frame,NO_TRIGGER,Continuity,encode,receive
from simulator_signals import Signals
from run_data import Run
from nptdms import TdmsFile
from test_dashboard_review import wait
FS=102400.
class Recording(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    def test_tdms_properties_and_crash_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows=defaults();rows[1][6]="0";rows[2][1]="Sensor C";rows[2][2]="-Z";rows[2][3]="m/s²";rows[2][4]="2";rows[2][5]="1"
            e=EventCapture(rows,3,1000,tmp,.1,"Manual",0,0,storage="TDMS engineering")
            x=np.arange(150,dtype=np.float32).reshape(3,50);y=x.copy();y[2]=2*x[2]+1
            e.feed(Frame(1,0,0,NO_TRIGGER,1000.,0,x),y,True);e.cancel()
            with TdmsFile.open(e.path/"waveform.tdms") as f:
                ch=f["Waveforms"]["CH003"];self.assertEqual(ch.properties["user_name"],"Sensor C");self.assertEqual(ch.properties["direction"],"-Z");self.assertEqual(ch.properties["unit_string"],"m/s²");self.assertAlmostEqual(ch.properties["wf_increment"],.001)
                np.testing.assert_array_equal(ch[:],y[2]);self.assertEqual([c.name for c in f["Waveforms"].channels()],["CH001","CH003"])
            with Run(e.path/"waveform.tdms") as r:
                self.assertEqual(r.state,"INCOMPLETE");np.testing.assert_array_equal(r.extract("CH003")[1],y[2])
            with (e.path/"waveform.tdms").open("ab") as f:f.write(b"TDSm incomplete tail")
            original=(e.path/"waveform.tdms").stat().st_size
            with Run(e.path) as r:
                self.assertGreater(r.trailing,0);np.testing.assert_array_equal(r.extract("CH003")[1],y[2]);self.assertEqual((e.path/"waveform.tdms").stat().st_size,original)
    def test_failed_segment_never_advances_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            e=EventCapture(defaults(),2,1000,tmp,.2,"Manual",0,0,storage="TDMS engineering",durable=True)
            x=np.arange(100,dtype=np.float32).reshape(2,50)
            e.feed(Frame(1,0,0,NO_TRIGGER,1000.,0,x),x,True);before=e.committed_bytes
            def broken(data):
                e.file.write(b"TDSm partial segment");raise OSError("Simulated disk write failure")
            with patch.object(e.tdms,"write",side_effect=broken):
                with self.assertRaises(OSError):e.feed(Frame(1,1,50,NO_TRIGGER,1000.,0,x),x)
            e.fail("Simulated disk write failure")
            self.assertEqual(e.committed_bytes,before);self.assertEqual(e.committed_count,50)
            with Run(e.path) as run:
                self.assertEqual(run.state,"FAULT");self.assertEqual(run.count,50);np.testing.assert_array_equal(run.extract("CH002")[1],x[1])
    def test_tdms_abrupt_process_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            script="import os,sys,numpy as np; from acquisition_part1 import EventCapture,defaults; from wave_tcp import Frame,NO_TRIGGER; e=EventCapture(defaults(),2,1000,sys.argv[1],1,'Manual',0,0,storage='TDMS engineering'); x=np.arange(200,dtype=np.float32).reshape(2,100); e.feed(Frame(1,0,0,NO_TRIGGER,1000.,0,x),x,True); os._exit(9)"
            env=dict(os.environ);env["PYTHONPATH"]=str(pathlib.Path(__file__).resolve().parents[1]/"python")
            self.assertEqual(subprocess.run([sys.executable,"-c",script,tmp],env=env,timeout=20).returncode,9)
            with Run(next(pathlib.Path(tmp).glob("capture_*"))) as r:
                self.assertEqual(r.count,100);np.testing.assert_array_equal(r.extract("CH002")[1],np.arange(100,200))
    def test_final_checkpoint_failure_not_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            e=EventCapture(defaults(),2,1000,tmp,.1,"Manual",0,0,storage="TDMS engineering",durable=True)
            x=np.arange(100,dtype=np.float32).reshape(2,50)
            e.feed(Frame(1,0,0,NO_TRIGGER,1000.,0,x),x,True)
            with patch.object(e,"checkpoint",side_effect=OSError("Simulated checkpoint failure")):
                with self.assertRaisesRegex(OSError,"checkpoint"):e.feed(Frame(1,1,50,NO_TRIGGER,1000.,0,x),x)
            self.assertEqual(e.state,"FAULT")
            with Run(e.path) as run:
                self.assertEqual(run.count,50);self.assertNotEqual(run.state,"COMPLETE")
    def test_crc_and_sequence_fail_loudly(self):
        f=Frame(1,0,0,NO_TRIGGER,1000.,0,np.ones((2,4),np.float32));h,p=encode(f)
        a,b=socket.socketpair()
        with a,b:
            bad=bytearray(p);bad[-1]^=1;a.sendall(h+bad)
            with self.assertRaisesRegex(ValueError,"CRC"):receive(b)
        c=Continuity();c.check(f)
        with self.assertRaisesRegex(ValueError,"discontinuity"):c.check(Frame(1,2,8,NO_TRIGGER,1000.,0,f.data))
    def test_tcp_gap_stops_with_committed_prefix(self):
        from reliable_tcp import HELLO,ACK,unpack
        for crc_bad in (False,True):
            with self.subTest(crc=crc_bad),tempfile.TemporaryDirectory() as tmp,socket.socket() as listener:
                listener.bind(("127.0.0.1",0));listener.listen(1);listener.settimeout(5);errors=[];acks=[]
                x=np.arange(20,dtype=np.float32).reshape(2,10)
                def sender():
                    try:
                        with listener.accept()[0] as client:
                            client.settimeout(5)
                            self.assertEqual(unpack(client,HELLO,b"VHR1"),(0,0,0))
                            h,p=encode(Frame(7,0,0,NO_TRIGGER,1000.,0,x));client.sendall(h);client.sendall(p)
                            acks.append(unpack(client,ACK,b"VAK1"))
                            h,p=encode(Frame(7,1 if crc_bad else 2,10 if crc_bad else 20,NO_TRIGGER,1000.,0,x))
                            client.sendall(h);payload=bytearray(p)
                            if crc_bad:payload[-1]^=1
                            client.sendall(payload)
                            try:self.assertEqual(client.recv(28),b"","Faulty frame must never be ACKed")
                            except ConnectionResetError:pass
                    except Exception as exc:errors.append(exc)
                thread=threading.Thread(target=sender,daemon=True);thread.start()
                rx=Receiver("127.0.0.1",listener.getsockname()[1],200,0,1,1,0,settings={"reliable":True})
                try:
                    rx.capture_command("arm",dict(rows=defaults(),folder=tmp,seconds=.1,mode="Manual",channel=0,threshold=0,storage="TDMS engineering"));rx.capture_command("fire");rx.start()
                    self.assertTrue(rx.wait(15000));thread.join(8);self.assertFalse(thread.is_alive());self.assertFalse(errors,errors);self.assertEqual(acks,[(7,1,10)])
                    self.assertIn("CRC" if crc_bad else "sample index",rx.pipeline.failure)
                    with Run(rx.capture_status[3]) as run:
                        self.assertEqual(run.state,"INCOMPLETE");self.assertEqual(run.count,10);np.testing.assert_array_equal(run.extract("CH001")[1],x[0])
                finally:rx.stop();rx.wait(15000)
    def test_slow_disk_slow_dsp_reconnect_every_sample(self):
        from tdms_recording import TdmsSegments
        from vibration import MultiEngine
        write=TdmsSegments.write;dsp=MultiEngine.wait
        def slow_write(self,data):time.sleep(.065);return write(self,data)
        def slow_dsp(self,*a,**k):time.sleep(.28);return dsp(self,*a,**k)
        for partial in (True,False):
            with self.subTest(partial=partial),tempfile.TemporaryDirectory() as tmp,patch.object(TdmsSegments,"write",slow_write),patch.object(MultiEngine,"wait",slow_dsp):
                server=Server(port=0,channels=128,signal_mode="Broadband random",reliable=True,disconnect_at=5,disconnect_partial=partial)
                thread=threading.Thread(target=server.serve,daemon=True);thread.start()
                rx=Receiver("127.0.0.1",0,2048,0,1,1,0,settings={"reliable":True})
                rows=defaults();rows[2][4]="2";rows[2][5]=".5"
                rx.calibration=[(float(x[4])/float(x[7]),float(x[5])) for x in rows]
                try:
                    self.assertTrue(server.ready.wait(10));rx.port=server.port
                    rx.capture_command("arm",dict(rows=rows,folder=tmp,seconds=.8,mode="Manual",channel=0,threshold=0,storage="TDMS engineering"));rx.capture_command("fire");rx.start()
                    self.assertTrue(wait(lambda:rx.capture_status[0] in ("COMPLETE","FAULT"),30),str(rx.capture_status));self.assertEqual(rx.capture_status[0],"COMPLETE",str(rx.capture_status))
                    with Run(rx.capture_status[3]) as r:
                        self.assertEqual(r.count,81920);self.assertEqual(len(r.ids),128);self.assertEqual(r.meta["first_sample"],0)
                        oracle=Signals(128,FS,"Broadband random")
                        with TdmsFile.open(r.path/"waveform.tdms") as f:
                            actual=f["Waveforms"]
                            for i in range(16):
                                expect=oracle.block(i*5120,5120);expect[2]=expect[2]*np.float32(2)+np.float32(.5)
                                for j,ch in enumerate(r.ids):np.testing.assert_array_equal(actual[ch][i*5120:(i+1)*5120],expect[j])
                        self.assertGreaterEqual(rx.pipeline.reconnects,1);self.assertGreater(rx.pipeline.skipped,0);self.assertIsNone(rx.pipeline.failure)
                        self.assertGreaterEqual(server.replays,1);self.assertLessEqual(rx.pipeline.raw.qsize(),8);self.assertGreaterEqual(server.replay.high_water,2);self.assertLessEqual(server.replay.high_water,8)
                        print(f"128-channel replay: {r.count*128:,} samples identical, partial={partial}, analysis skips={rx.pipeline.skipped}, reconnects={rx.pipeline.reconnects}",flush=True)
                finally:
                    rx.stop();self.assertTrue(rx.wait(15000));server.stop();thread.join(12)
    def test_real_128_channel_modes(self):
        for signal,mode,key,page in [("Fixed tones","Live / FFT","amplitude",0),("Swept sine","Swept sine","sine",2),("Broadband random","Random / FRF","cross",1),("Shock / transient","Transient / SRS","shock",3)]:
            with self.subTest(mode=mode):
                s=Server(port=0,channels=128,signal_mode=signal,reliable=True);thread=threading.Thread(target=s.serve,daemon=True);thread.start()
                w=Dashboard();w.resize(1280,800);w.show()
                try:
                    self.assertTrue(s.ready.wait(10));w.port.setValue(s.port);w.reliable.setChecked(True);w.analysis.setCurrentText(mode)
                    if key=="cross":w.avg.setValue(4)
                    if key=="shock":w.shock_all.setChecked(True);w.shock_lo.setValue(1000);w.shock_hi.setValue(2000);w.div.setCurrentText("1");w.duration.setValue(.05)
                    w.connect_btn.click();w.nav.setCurrentIndex(page)
                    def ready():
                        if w.frame is None:return False
                        q=w.frame[1].get(key)
                        return q is not None and (key!="shock" or q[0].state==2) and (key!="cross" or q["info"].segments>=4)
                    self.assertTrue(wait(ready,25),w.note.text()+" "+w.transport_health.text())
                    f,r,*_=w.frame;self.assertEqual(f.data.shape,(128,5120));self.assertEqual(len(r["stats"]),128);self.assertEqual(r["amplitude"].shape,(128,1025))
                    self.assertIsNone(w.worker.pipeline.failure)
                    if key=="amplitude":
                        hz=r["frequency"];np.testing.assert_allclose(hz[np.argmax(r["amplitude"],axis=1)],1000+50*(np.arange(128)%20));np.testing.assert_allclose(np.max(r["amplitude"],axis=1),1+np.arange(128)*.01,rtol=1e-5)
                    elif key=="sine":
                        info,rows=r["sine"];self.assertEqual(len(rows),128);self.assertAlmostEqual(info.frequency_hz,600+600*info.center_sample/FS,delta=2);self.assertAlmostEqual(rows[-1]["transmissibility"],2.27,delta=.04)
                    elif key=="cross":
                        q=r["cross"];self.assertEqual(q["bins"].shape,(128,1025));self.assertGreater(np.median(q["bins"][-1]["coherence"]),.9)
                    else:
                        q=r["shock_all"];self.assertEqual(q.shape,(128,2));self.assertTrue(np.isfinite(q["maximax"]).all());np.testing.assert_allclose(q[-1]["maximax"],q[0]["maximax"]*2.27,rtol=.001)
                    self.assertEqual(w.channels,128);self.assertEqual(w.state.text(),"CONNECTED")
                    print(f"{mode}: 128-channel TCP -> native DSP -> real Qt, received={w.worker.pipeline.received}, skipped={w.worker.pipeline.skipped}",flush=True)
                    out=pathlib.Path("ui-screenshots");out.mkdir(exist_ok=True);w.grab().save(str(out/f"128-mode-{page}.png"))
                finally:w.close();s.stop();thread.join(12)
if __name__=="__main__":unittest.main(verbosity=2)
