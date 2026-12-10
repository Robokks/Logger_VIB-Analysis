import os,sys,pathlib,tempfile,threading,unittest,json
os.environ.setdefault("QT_QPA_PLATFORM","windows")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from PySide6 import QtWidgets,QtCore
from acquisition_part1 import *
from channel_setup import print_setup
from wave_tcp import Frame,Server,NO_TRIGGER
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
            np.testing.assert_array_equal(np.load(e.path/"voltage.npy"),np.concatenate([x[[0,2],2:],(x+10)[[0,2]]],axis=1))
            self.assertEqual(load(e.path/"channels.csv"),r)
            meta=json.loads((e.path/"event.json").read_text());self.assertEqual(meta["channel_ids"],["CH001","CH003"]);self.assertEqual(meta["first_sample"],2)
    def test_real_gui(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        s=Server(port=0,channels=4);t=threading.Thread(target=s.serve,daemon=True);t.start();w=Dashboard();w.show()
        try:
            self.assertTrue(s.ready.wait(10));w.nav.setCurrentIndex(5);w.config.setCurrentCell(0,4);w.config.paste("2\t0\t1\t0.5");w.config.item(1,6).setCheckState(QtCore.Qt.CheckState.Unchecked)
            with tempfile.TemporaryDirectory() as tmp:
                pdf=pathlib.Path(tmp)/"setup.pdf";self.assertTrue(print_setup(w.channel_rows(),pdf=pdf));self.assertGreater(pdf.stat().st_size,1000)
                w.event_folder.setText(tmp);w.port.setValue(s.port);w.connect_btn.click()
                self.assertTrue(wait(lambda:w.displayed is not None and w.displayed[1]["amplitude"] is not None),w.note.text())
                self.assertAlmostEqual(w.displayed[1]["stats"]["rms"][0],4/np.sqrt(2),delta=.03)
                w.menus.actions["verify"].trigger();self.assertEqual(w.selected(),[0,1,2,3]);self.assertEqual(w.grid_domain.currentText(),"Time waveform")
                w.layout_mode.setCurrentText("Overlay");self.assertGreater(len(w.wave_line.getData()[0]),0);self.assertGreater(len(w.spec_line.getData()[0]),0)
                w.nav.setCurrentIndex(4);w.arm_btn.click();self.assertTrue(wait(lambda:w.worker.capture_status[0]=="ARMED"))
                w.menus.actions["fire_event"].trigger();self.assertTrue(wait(lambda:w.worker.capture_status[0]=="COMPLETE",10),str(w.worker.capture_status))
                p=pathlib.Path(w.worker.capture_status[3]);meta=json.loads((p/"event.json").read_text());self.assertEqual(meta["channel_ids"],["CH001","CH003","CH004"]);self.assertEqual(np.load(p/"voltage.npy").shape,(3,20480))
                w.event_mode.setCurrentText("Transient");w.event_threshold.setValue(10);w.arm_btn.click();self.assertTrue(wait(lambda:w.worker.capture_status[0]=="ARMED"))
                s.impulse.set();self.assertTrue(wait(lambda:w.worker.capture_status[0]=="COMPLETE",10),str(w.worker.capture_status))
                capture(w,"part1-event");w.nav.setCurrentIndex(5);capture(w,"part1-channel-setup")
                w.disconnect_btn.click();self.assertTrue(wait(lambda:not w.worker.isRunning(),8))
        finally:w.close();s.stop();t.join(5)
if __name__=="__main__":unittest.main(verbosity=2)
