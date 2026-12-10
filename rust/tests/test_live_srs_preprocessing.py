import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from wave_tcp import Frame,NO_TRIGGER
from vibration import load_dll
from analysis_modes import Shock
from offline_transient import transient_result
class Preprocess(unittest.TestCase):
    def test_live_and_offline_agree(self):
        fs=102400.;x=np.full(10240,2.,np.float32);x[:100]+=np.sin(np.arange(100)*np.pi/100)*10
        with Shock(load_dll(),fs,5120,0,.05,100,10000,6,.1,5000,0,True,False) as sh:
            self.assertIsNone(sh.process(Frame(1,0,0,0,fs,1,x[None,:5120])))
            r=sh.process(Frame(1,1,5120,NO_TRIGGER,fs,0,x[None,5120:]))
        q=transient_result(x,fs,.05,100,10000,6,5000,0,True)
        self.assertEqual(r[0].state,2);np.testing.assert_allclose(r[3],q[3],rtol=1e-5,atol=1e-6);np.testing.assert_allclose(r[2]["maximax"],q[2]["maximax"],rtol=1e-5,atol=1e-6)
if __name__=="__main__":unittest.main(verbosity=2)
