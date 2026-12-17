import os,sys,pathlib,tempfile,threading,unittest,json
os.environ.setdefault("QT_QPA_PLATFORM","windows")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from PySide6 import QtWidgets,QtCore
from acquisition_part1 import *
from channel_setup import print_setup
from wave_tcp import Frame,Server,NO_TRIGGER,receive,Continuity,FS
import socket,time,struct
from dashboard import Dashboard
from test_dashboard_review import wait,capture
class Part1(unittest.TestCase):
    def test_setup(self):
        r=defaults();r[0][4]="2";r[0][7]="0.5";r[1][6]="0";r[0][2]="-z"
        with tempfile.TemporaryDirectory() as t:
            for ext in ("csv","txt","xlsx"):
                p=pathlib.Path(t)/("setup."+ext);save(p,r);self.assertEqual(load(p),validate(r))
        r[0][7]="0"
        with self.assertRaises(ValueError):validate(r)
    def test_crossings(self):
        for mode,threshold,a,b in [("Positive",2,[0,1],[3,4]),("Negative",-2,[0,-1],[-3,-4]),("Transient",5,[0,1],[-10,0])]:
            tr=Trigger(mode,threshold);self.assertIsNone(tr.find(a));self.assertEqual(tr.find(b),0)
        tr=Trigger("Manual",0);self.assertIsNone(tr.find([0,1]));self.assertEqual(tr.find([0,1],True),0)
    def test_mask_and_exact_trigger(self):
        r=defaults();r[1][6]="0"
        with tempfile.TemporaryDirectory() as t:
            e=EventCapture(r,3,100,t,.06,"Positive",0,2)
            x=np.array([[0,1,3,4],[5,6,7,8],[9,10,11,12]],np.float32)
            self.assertEqual(e.feed(Frame(1,0,0,NO_TRIGGER,100.,0,x),x),2)
            e.feed(Frame(1,1,4,NO_TRIGGER,100.,0,x+10),x+10)
            self.assertEqual(e.state,"COMPLETE");self.assertEqual(e.count,6)
            np.testing.assert_array_equal(np.fromfile(e.path/"voltage.f32",dtype="<f4").reshape(-1,2).T,np.concatenate([x[[0,2],2:],(x+10)[[0,2]]],axis=1))
            self.assertEqual(load(e.path/"channels.csv"),r)
            meta=json.loads((e.path/"event.json").read_text());self.assertEqual(meta["channel_ids"],["CH001","CH003"]);self.assertEqual(meta["first_sample"],2)
    def test_short_128_channel_tcp_recording(self):
        self.assertEqual(struct.calcsize("P"),8)
        server=Server(port=0,channels=128);thread=threading.Thread(target=server.serve,daemon=True);thread.start()
        try:
            self.assertTrue(server.ready.wait(10));self.assertIsNone(server.error)
            with tempfile.TemporaryDirectory() as tmp,socket.create_connection(("127.0.0.1",server.port),timeout=5) as sock:
                e=EventCapture(defaults(),128,FS,tmp,1,"Manual",0,0);continuity=Continuity()
                while e.state!="COMPLETE":
                    f=receive(sock);continuity.check(f);e.feed(f,f.data,True)
                self.assertEqual(e.count,102400);self.assertEqual((e.path/"voltage.f32").stat().st_size,52428800)
                self.assertEqual(json.loads((e.path/"event.json").read_text())["state"],"COMPLETE")
                print("128-channel short TCP disk recording: 52,428,800 bytes")
                b=EventCapture(defaults(),128,FS,tmp,2,"Manual",0,0);f=receive(sock);continuity.check(f);b.feed(f,f.data,True);b.cancel()
                meta=json.loads((b.path/"event.json").read_text());self.assertEqual(meta["state"],"INCOMPLETE");self.assertEqual(meta["samples_per_channel"],5120)
                self.assertEqual((b.path/"voltage.f32").stat().st_size,128*5120*4)
        finally:server.stop();thread.join(5)
    def test_long_duration_configuration_only(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp,patch("acquisition_part1.shutil.disk_usage") as du:
            du.return_value.free=10**13
            for seconds in (600,3600):
                e=EventCapture(defaults(),128,102400.,tmp,seconds,"Manual",0,0)
                self.assertEqual(e.target,seconds*102400);self.assertEqual(e.bytes_required,seconds*102400*128*4);self.assertIsNone(e.file)
                e.cancel()
    def test_datalog_start_stop(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        s=Server(port=0,channels=4);t=threading.Thread(target=s.serve,daemon=True);t.start();w=Dashboard();w.show()
        try:
            self.assertTrue(s.ready.wait(10))
            with tempfile.TemporaryDirectory() as tmp:
                w.event_folder.setText(tmp);w.event_storage.setCurrentText("TDMS engineering");w.event_seconds.setValue(60);w.port.setValue(s.port)
                self.assertFalse(w.log_start.isVisibleTo(w));w.connect_btn.click()
                self.assertTrue(wait(lambda:w.frame is not None),w.note.text());self.assertTrue(wait(lambda:w.log_start.isVisibleTo(w)))
                w.log_start.click();self.assertTrue(wait(lambda:w.worker.capture_status[0]=="CAPTURING",10),str(w.worker.capture_status))
                self.assertTrue(wait(lambda:w.log_stop.isVisibleTo(w) and "LOGGING" in w.log_state.text()));self.assertFalse(w.log_start.isVisibleTo(w))
                w.stop_datalog();self.assertTrue(wait(lambda:w.worker.capture_status[0] not in ("CAPTURING","ARMED"),10));self.assertTrue(wait(lambda:w.log_start.isVisibleTo(w)))
                self.assertTrue(any(pathlib.Path(tmp).rglob("*.tdms")),list(pathlib.Path(tmp).rglob("*")))
        finally:
            w.close();s.stop() if hasattr(s,"stop") else None
    def test_enable_disable_options(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        s=Server(port=0,channels=8);t=threading.Thread(target=s.serve,daemon=True);t.start();w=Dashboard();w.show()
        try:
            self.assertTrue(s.ready.wait(10));w.port.setValue(s.port);w.connect_btn.click();self.assertTrue(wait(lambda:w.frame is not None))
            w.quick_select(4);self.assertEqual(w.selected(),[0,2,4,6]);w.quick_select(1);self.assertEqual(w.selected(),[0,1,2,3])
            from display_workbench import Waterfall
            wf=Waterfall(w);wf.show();wf.pick.setCurrentIndex(3);self.assertTrue(wait(lambda:"CH003" in wf.label.text()));wf.enabled.setChecked(False);n=len(wf.rows);time.sleep(.6);app.processEvents();self.assertEqual(n,len(wf.rows));wf.close()
        finally:
            w.close()
    def test_real_gui(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        s=Server(port=0,channels=4);t=threading.Thread(target=s.serve,daemon=True);t.start();w=Dashboard();w.show()
        try:
            self.assertTrue(s.ready.wait(10));w.nav.setCurrentIndex(5);w.config.setCurrentCell(0,4);w.config.paste("2\t0\t1\t0.5");w.config.item(1,6).setCheckState(QtCore.Qt.CheckState.Unchecked)
            with tempfile.TemporaryDirectory() as tmp:
                pdf=pathlib.Path(tmp)/"setup.pdf";self.assertTrue(print_setup(w.channel_rows(),pdf=pdf));self.assertGreater(pdf.stat().st_size,1000)
                w.event_folder.setText(tmp);w.event_storage.setCurrentText("Raw voltage");w.event_seconds.setValue(.2);w.port.setValue(s.port);w.connect_btn.click()
                self.assertTrue(wait(lambda:w.displayed is not None and w.displayed[1]["amplitude"] is not None),w.note.text())
                self.assertAlmostEqual(w.displayed[1]["stats"]["rms"][0],4/np.sqrt(2),delta=.03)
                w.menus.actions["verify"].trigger();self.assertEqual(w.selected(),[0,1,2,3]);self.assertEqual(w.grid_domain.currentText(),"Time waveform")
                w.layout_mode.setCurrentText("Overlay");self.assertGreater(len(w.wave_line.getData()[0]),0);self.assertGreater(len(w.spec_line.getData()[0]),0)
                w.nav.setCurrentIndex(4);w.arm_btn.click();self.assertTrue(wait(lambda:w.worker.capture_status[0]=="ARMED"))
                self.assertTrue(wait(lambda:w.menus.actions["fire_event"].isEnabled()),"Manual trigger action did not enable after arming")
                w.menus.actions["fire_event"].trigger();self.assertTrue(wait(lambda:w.worker.capture_status[0]=="COMPLETE",10),str(w.worker.capture_status))
                p=pathlib.Path(w.worker.capture_status[3]);meta=json.loads((p/"event.json").read_text());self.assertEqual(meta["channel_ids"],["CH001","CH003","CH004"]);self.assertEqual((p/"voltage.f32").stat().st_size,3*20480*4)
                self.assertTrue(wait(lambda:w.arm_btn.isEnabled() and w.event_mode.isEnabled()));w.event_mode.setCurrentText("Transient");w.event_threshold.setValue(10);w.arm_btn.click();self.assertTrue(wait(lambda:w.worker.capture_status[0]=="ARMED"))
                s.impulse.set();self.assertTrue(wait(lambda:w.worker.capture_status[0]=="COMPLETE",10),str(w.worker.capture_status))
                capture(w,"part1-event");w.nav.setCurrentIndex(5);capture(w,"part1-channel-setup")
                w.disconnect_btn.click();self.assertTrue(wait(lambda:not w.worker.isRunning(),8))
        finally:w.close();s.stop();t.join(5)
if __name__=="__main__":unittest.main(verbosity=2)
