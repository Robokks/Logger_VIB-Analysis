import pathlib,sys,tempfile,unittest,json
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from acquisition_part1 import defaults,save
from run_data import Run,export_series,import_uff,calibrate_row,diagnose,isolate_rows
class RunDataTest(unittest.TestCase):
    def test_reopen_interrupted(self):
        with tempfile.TemporaryDirectory() as t:
            p=pathlib.Path(t);r=defaults();r[0][4]="2";save(p/"channels.csv",r)
            (p/"event.json").write_text(json.dumps({"format":"VIB-raw-1","sample_rate_hz":100,"channel_ids":["CH001","CH003"],"state":"CAPTURING","samples_per_channel":0}))
            y=np.arange(10,dtype="<f4").reshape(5,2);(p/"voltage.f32").write_bytes(y.tobytes()+b"x")
            with Run(p) as run:
                self.assertEqual(run.trailing,1);self.assertEqual(run.count,5);np.testing.assert_array_equal(run.extract("CH001")[1],y[:,0]*2)
    def test_formats(self):
        x=np.arange(32)/100;y=np.sin(2*np.pi*10*x);series=[("CH001",x,y,"g")]
        with tempfile.TemporaryDirectory() as t:
            p=pathlib.Path(t)
            for ext in ("csv","txt","mat","npz","58","58b"):
                f=p/("out."+ext);export_series(f,series);self.assertGreater(f.stat().st_size,20)
                if ext.startswith("58"):
                    a=import_uff(f)[0];np.testing.assert_allclose(a[1],x,atol=1e-6);np.testing.assert_allclose(a[2],y,atol=1e-6)
    def test_abrupt_process_exit(self):
        import subprocess,os
        with tempfile.TemporaryDirectory() as tmp:
            script="import os,sys,numpy as np; from acquisition_part1 import EventCapture,defaults; from wave_tcp import Frame,NO_TRIGGER; e=EventCapture(defaults(),2,1000,sys.argv[1],1,'Manual',0,0); x=np.arange(200,dtype=np.float32).reshape(2,100); e.feed(Frame(1,0,0,NO_TRIGGER,1000.,0,x),x,True); os._exit(9)"
            env=dict(os.environ);env["PYTHONPATH"]=str(pathlib.Path(__file__).resolve().parents[1]/"python")
            proc=subprocess.run([sys.executable,"-c",script,tmp],env=env,timeout=20)
            self.assertEqual(proc.returncode,9)
            with Run(next(pathlib.Path(tmp).glob("capture_*"))) as r:
                self.assertEqual(r.count,100);self.assertEqual(r.state,"CAPTURING");self.assertEqual(r.uncheckpointed,100)
                np.testing.assert_array_equal(r.extract("CH002")[1],np.arange(100,200))
    def test_software_diagnostics(self):
        data=np.array([[0,0],[0,11],[0,1],[0,np.nan]])
        self.assertEqual([r[0] for r in diagnose(data,10,.001)],["FLATLINE SUSPECT","CLIPPING SUSPECT","SIGNAL PRESENT","NONFINITE"])
        r=isolate_rows(defaults(),["CH001","CH016"]);self.assertEqual(r[0][6],"0");self.assertEqual(r[15][6],"0");self.assertEqual(r[1][6],"1")
    def test_binary_uff_multiple_and_overwrite(self):
        x=np.arange(32)/100;y=np.sin(2*np.pi*10*x)
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)/"binary.58b";p.write_bytes(b"old file")
            export_series(p,[("A",x,y,"g"),("B",x,y*2,"g")])
            self.assertIn(b"58b",p.read_bytes()[:100])
            sets=import_uff(p);self.assertEqual(len(sets),2)
            np.testing.assert_allclose(sets[1][2],y*2,atol=1e-6)
    def test_calibration(self):
        r,v,ok=calibrate_row(defaults()[0],1,2,.1);self.assertFalse(ok);self.assertEqual(r[6],"0")
if __name__=="__main__":unittest.main(verbosity=2)
