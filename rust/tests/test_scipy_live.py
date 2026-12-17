import unittest
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'python'))
from scipy_live import Engine, Sine, Shock, NS, np

class TestLive(unittest.TestCase):
    def test_transfer(self):
        n=4096
        x=np.sin(2*np.pi*1000*np.arange(n)/32768)
        data=np.array([x,2*x],dtype='f')
        e=Engine(None,2,32768,n,n,n,1,8,1,0)
        e.submit(0,data)
        r=e.wait(1,1)
        self.assertAlmostEqual(r['amplitude'][0,125],1,places=5)
        z=e.cross_snapshot()['bins'][1,125]
        self.assertAlmostEqual(z.h1_re,2,places=5)
        self.assertAlmostEqual(z.coherence,1,places=5)
        sine=Sine(None,2,32768,n,0,500,2000,40,0)
        i,rows=sine.process(NS(data=data,fs=32768,first=0,run=1))
        self.assertAlmostEqual(i.frequency_hz,1000,places=2)
        self.assertAlmostEqual(rows[1].transmissibility,2,places=5)

    def test_shock(self):
        s=Shock(None,32768,1024,0,.05,100,5000,6,.0625,0,0,False,False,2)
        data=np.zeros((2,1024))
        data[:,100:120]=np.array([[1],[2]])
        f=NS(data=data,first=0,trigger=0,flags=1)
        self.assertIsNone(s.process(f))
        f.flags=0
        f.first=1024
        f.data=np.zeros_like(data)
        info,hz,bins,x=s.process(f)
        self.assertEqual(info.accepted_samples,2048)
        self.assertGreater(bins['maximax'].max(),1)
        np.testing.assert_allclose(s.all_result[1]['maximax'],2*bins['maximax'])

if __name__=='__main__':unittest.main()
