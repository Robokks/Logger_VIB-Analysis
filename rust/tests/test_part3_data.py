import pathlib,sys,tempfile,unittest,json
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from acquisition_part1 import defaults,save
from run_data import Run,export_series,import_uff,calibrate_row
class RunDataTest(unittest.TestCase):
    def test_reopen_interrupted(self):
        with tempfile.TemporaryDirectory() as t:
            p=pathlib.Path(t);r=defaults();r[0][4]="2";save(p/"channels.csv",r)
            (p/"event.json").write_text(json.dumps({"format":"VIB-raw-1","sample_rate_hz":100,"channel_ids":["CH001","CH003"],"state":"CAPTURING","samples_per_channel":0}))
            y=np.arange(10,dtype="<f4").reshape(5,2);(p/"voltage.f32").write_bytes(y.tobytes()+b"x")
            run=Run(p);self.assertEqual(run.trailing,1);self.assertEqual(run.count,5);np.testing.assert_array_equal(run.extract("CH001")[1],y[:,0]*2)
            del run
    def test_formats(self):
        x=np.arange(32)/100;y=np.sin(2*np.pi*10*x);series=[("CH001",x,y,"g")]
        with tempfile.TemporaryDirectory() as t:
            p=pathlib.Path(t)
            for ext in ("csv","txt","mat","npz","58","58b"):
                f=p/("out."+ext);export_series(f,series);self.assertGreater(f.stat().st_size,20)
                if ext.startswith("58"):
                    a=import_uff(f)[0];np.testing.assert_allclose(a[1],x,atol=1e-6);np.testing.assert_allclose(a[2],y,atol=1e-6)
    def test_calibration(self):
        r,v,ok=calibrate_row(defaults()[0],1,2,.1);self.assertFalse(ok);self.assertEqual(r[6],"0")
if __name__=="__main__":unittest.main(verbosity=2)
