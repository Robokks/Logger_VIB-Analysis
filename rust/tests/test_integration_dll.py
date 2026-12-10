import pathlib,sys,unittest,ctypes as C
import numpy as np
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
from vibration import load_dll,Simulator,MultiEngine,Info,MultiInfo,Stats,SimBlock,SimChannel,CrossBin
class TestIntegration(unittest.TestCase):
    def test_layout_lifecycle(self):
        self.assertEqual([C.sizeof(x) for x in (Info,MultiInfo,Stats,SimBlock,SimChannel,CrossBin)],[56,80,40,64,48,80])
        lib=load_dll()
        for _ in range(10):
            with Simulator(lib,2,102400.,5120) as s, MultiEngine(lib,2,102400.,2048) as e:
                x,m=s.generate();self.assertTrue(e.submit(m.first_sample,x))
                r=e.wait(1);self.assertEqual(r["info"].stream.next_sample,5120)
                np.testing.assert_allclose(r["amplitude"][:,20],1.,rtol=1e-6)
            s.close();e.close()
            with self.assertRaises(RuntimeError):s.generate()
            with self.assertRaises(RuntimeError):e.snapshot()
    def test_reference_wrapper(self):
        lib=load_dll()
        with Simulator(lib,2) as s, MultiEngine(lib,2,102400.,2048,reference=0,window=0) as e:
            s.configure(0,frequency=1000.)
            s.configure(1,frequency=1000.,peak=2.,phase=.3)
            x,m=s.generate();self.assertTrue(e.submit(0,x));e.wait(1)
            r=e.cross_snapshot();self.assertIsNotNone(r);b=r["bins"][1,20]
            self.assertAlmostEqual(abs(b["h1_re"]+1j*b["h1_im"]),2.,places=5)
            self.assertAlmostEqual(b["phase_rad"],.3,places=5)
            with self.assertRaises(ValueError):e.submit(0,np.zeros((3,5120)))
            with self.assertRaises(ValueError):e.submit(-1,x)
        with self.assertRaises(ValueError):MultiEngine(lib,161,102400.)
if __name__=="__main__":unittest.main(verbosity=2)
