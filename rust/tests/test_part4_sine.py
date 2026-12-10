import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from offline_sine import sine_result,concat_sine,prepare_wave
class SineOffline(unittest.TestCase):
    def test_five_runs(self):
        fs=102400.;t=np.arange(30720)/fs;x=np.stack([np.sin(2*np.pi*1000*t),2*np.sin(2*np.pi*1000*t+.3)])
        f,a=sine_result(x,fs,500,2000,40);np.testing.assert_allclose(f,1000,atol=1);np.testing.assert_allclose(a[:,1]["fundamental_peak"],2,atol=.03)
        np.testing.assert_allclose(a[:,1]["phase_rad"],.3,atol=.03)
        ff,aa=concat_sine([(f,a)]*5);self.assertEqual(len(ff),len(f)*5)
        y,rate=prepare_wave(x,fs,51200,3000);self.assertEqual(rate,51200);self.assertEqual(y.shape[1],15360)
if __name__=="__main__":unittest.main(verbosity=2)
