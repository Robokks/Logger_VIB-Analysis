"""User-entered datalog file name: validation, folder and data file naming, readback."""
import json,os,pathlib,sys,tempfile,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from acquisition_part1 import EventCapture,defaults,safe_name
from run_data import Run
from wave_tcp import Frame,NO_TRIGGER


def frame(first,x):
    return Frame(1,first//x.shape[1],first,NO_TRIGGER,100.,0,x)


class TestSafeName(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(safe_name(""),"");self.assertEqual(safe_name("   "),"");self.assertEqual(safe_name(None),"")
        self.assertEqual(safe_name(" Sine test 01 "),"Sine test 01")
        self.assertEqual(safe_name("run.tdms"),"run");self.assertEqual(safe_name("RUN.F32"),"RUN")
        self.assertEqual(safe_name("a.b-c_d"),"a.b-c_d")

    def test_invalid(self):
        for bad in ("a/b","a\\b","a:b","a*b","a?b",'a"b',"a<b","a|b","name.","CON","nul.txt","com1","x"*81,"bad\x01"):
            with self.subTest(bad=bad),self.assertRaises(ValueError):safe_name(bad)


class TestCaptureName(unittest.TestCase):
    def capture(self,tmp,storage,name):
        e=EventCapture(defaults(),2,100.,tmp,.05,"Manual",0,0,storage=storage,name=name)
        x=np.arange(10,dtype=np.float32).reshape(2,5)
        e.feed(frame(0,x),x,manual=True)
        self.assertEqual(e.state,"COMPLETE")
        return e,x

    def test_named_raw_recording(self):
        with tempfile.TemporaryDirectory() as tmp:
            e,x=self.capture(tmp,"Raw voltage","My run")
            self.assertEqual(e.path,pathlib.Path(tmp).resolve()/"My run")
            self.assertTrue((e.path/"My run.f32").is_file());self.assertFalse((e.path/"voltage.f32").exists())
            self.assertEqual(json.loads((e.path/"event.json").read_text())["data"],"My run.f32")
            with Run(e.path) as r:self.assertEqual(r.count,5)

    def test_named_tdms_recording_reads_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            e,x=self.capture(tmp,"TDMS engineering","Sine_01.tdms")
            self.assertEqual(e.path.name,"Sine_01");self.assertTrue((e.path/"Sine_01.tdms").is_file())
            self.assertFalse((e.path/"waveform.tdms").exists())
            with Run(e.path) as r:
                self.assertEqual(r.count,5);np.testing.assert_array_equal(r.extract("CH002")[1],x[1])

    def test_existing_name_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            first,_=self.capture(tmp,"Raw voltage","same");second,_=self.capture(tmp,"Raw voltage","same")
            self.assertEqual((first.path.name,second.path.name),("same","same_2"))
            self.assertTrue((second.path/"same_2.f32").is_file());self.assertTrue((first.path/"same.f32").is_file())

    def test_no_name_keeps_default_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            e,_=self.capture(tmp,"Raw voltage","")
            self.assertTrue(e.path.name.startswith("capture_"));self.assertTrue((e.path/"voltage.f32").is_file())
            with Run(e.path) as r:self.assertEqual(r.count,5)

    def test_invalid_name_rejected_before_recording(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):EventCapture(defaults(),2,100.,tmp,.05,"Manual",0,0,name="a/b")
            self.assertEqual(list(pathlib.Path(tmp).iterdir()),[])

    def test_reader_rejects_data_file_outside_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            e,_=self.capture(tmp,"Raw voltage","ok");meta=json.loads((e.path/"event.json").read_text());meta["data"]="../ok.f32"
            (e.path/"event.json").write_text(json.dumps(meta))
            with self.assertRaises(ValueError):Run(e.path)


class TestDatalogGui(unittest.TestCase):
    def test_name_box_names_the_recording(self):
        import threading,time
        from unittest import mock
        from PySide6 import QtWidgets,QtTest
        from dashboard import Dashboard
        from wave_tcp import Server
        def wait(done,seconds=20):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                QtTest.QTest.qWait(50)
                if done():return True
            return False
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        server=Server(port=0,channels=4,signal_mode="Broadband random");t=threading.Thread(target=server.serve,daemon=True);t.start();w=Dashboard();w.show()
        try:
            self.assertTrue(server.ready.wait(10))
            with tempfile.TemporaryDirectory() as tmp:
                w.event_folder.setText(tmp);w.event_storage.setCurrentText("TDMS engineering");w.port.setValue(server.port)
                self.assertEqual(w.log_name.placeholderText(),"Datalog file name")
                self.assertFalse(hasattr(w,"subbrand_label"))
                w.connect_btn.click();self.assertTrue(wait(lambda:w.frame is not None),w.note.text());self.assertTrue(wait(lambda:w.log_name.isVisibleTo(w)))
                w.log_name.setText("bad/name")
                with mock.patch.object(QtWidgets.QMessageBox,"warning") as warning:w.log_start.click()
                self.assertTrue(warning.called);self.assertEqual(w.worker.capture_status[0],"PREVIEW");self.assertEqual(list(pathlib.Path(tmp).iterdir()),[])
                w.log_name.setText("Bench A")
                w.log_start.click();self.assertTrue(wait(lambda:w.worker.capture_status[0]=="CAPTURING",10),str(w.worker.capture_status))
                self.assertFalse(w.log_name.isVisibleTo(w))
                w.stop_datalog();self.assertTrue(wait(lambda:w.worker.capture_status[0] not in ("CAPTURING","ARMED"),10));self.assertTrue(wait(lambda:w.log_start.isVisibleTo(w)))
                self.assertTrue((pathlib.Path(tmp)/"Bench A"/"Bench A.tdms").is_file(),list(pathlib.Path(tmp).rglob("*")))
                with Run(pathlib.Path(tmp)/"Bench A") as r:self.assertGreater(r.count,0)
        finally:
            w.close();server.stop()


if __name__=="__main__":unittest.main()
