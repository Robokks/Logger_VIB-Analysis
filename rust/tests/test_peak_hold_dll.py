"""Regression: Peak hold with the default Averages=1 must keep the maximum."""
import pathlib,sys,unittest
import numpy as np
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
from vibration import load_dll,MultiEngine

class PeakHold(unittest.TestCase):
    def test_holds_with_one_average(self):
        t=np.arange(200)/1000.;tone=np.sin(2*np.pi*50*t)[None,:]
        with MultiEngine(load_dll(),1,1000.,200,max_block=200,averages=1,mode=2) as e:
            e.submit(0,5*tone);e.wait(1)
            e.submit(200,.1*tone);r=e.wait(2)
        self.assertAlmostEqual(float(r["amplitude"][0].max()),5.,places=2)

if __name__=="__main__":unittest.main()
