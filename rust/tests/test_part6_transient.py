import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from offline_transient import transient_result,srs_products
class TransientOffline(unittest.TestCase):
    def test_srs(self):
        fs=102400.;x=np.zeros(10240);x[:100]=10*np.sin(np.arange(100)*np.pi/100)
        z=transient_result(x,fs,.05,100,20000,6)
        self.assertEqual(z[0].state,2);self.assertTrue(np.isfinite(z[2]["maximax"]).all());self.assertEqual(len(srs_products(z,fs)),10)
        self.assertTrue(np.all(z[2]["maximax"]>=z[2]["primary_maximax"]))
if __name__=="__main__":unittest.main(verbosity=2)
