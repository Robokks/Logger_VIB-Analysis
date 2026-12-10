import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from offline_random import random_result,products
class RandomOffline(unittest.TestCase):
    def test_random(self):
        fs=102400.;t=np.arange(20480)/fs;x=np.stack([np.sin(2*np.pi*1000*t),2*np.sin(2*np.pi*1000*t+.2)])
        r=random_result(x,fs,1024,1,0,50,1)
        self.assertEqual(r["amplitude"][1].argmax(),20)
        self.assertAlmostEqual(r["cross"]["bins"][1,20]["coherence"],1.,places=5)
        p={name:(a,b) for name,a,b,_ in products(r)}
        self.assertIn("Fractional octave RMS",p);self.assertAlmostEqual(abs(p["FRF H1"][1][20]),2.,places=5)
        self.assertIn("Cross correlation (circular)",p)
if __name__=="__main__":unittest.main(verbosity=2)
