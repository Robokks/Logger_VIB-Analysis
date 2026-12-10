import pathlib,sys,unittest,tempfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from math_workbench import operate,user_routine
class MathTest(unittest.TestCase):
    def test_arithmetic_complex(self):
        x=np.array([1+2j,3-1j]);np.testing.assert_array_equal(operate(x,10,"Multiply",value=2),x*2)
        np.testing.assert_array_equal(operate(x,10,"Add",b=x),2*x)
    def test_signal_edits(self):
        x=np.arange(10,dtype=float);a=x.copy()
        np.testing.assert_array_equal(operate(x,10,"Extract",start=3,count=2),[3,4])
        np.testing.assert_array_equal(operate(x,10,"Replace",b=np.array([99.,98.]),start=3,count=2)[3:5],[99,98])
        np.testing.assert_allclose(operate(x,10,"Polynomial fit",degree=1),x,atol=1e-10)
        np.testing.assert_array_equal(x,a)
    def test_filters_routine(self):
        x=np.sin(np.arange(1000)*.2);y=operate(x,1000,"Low-pass",lo=50,family="Bessel");self.assertEqual(len(y),len(x))
        with tempfile.TemporaryDirectory() as t:
            p=pathlib.Path(t)/"routine.py";p.write_text("import numpy as np,sys\nwith np.load(sys.argv[1]) as f: np.savez(sys.argv[2],signal=f['signal']*2)\n")
            np.testing.assert_allclose(user_routine(sys.executable,[str(p)],x,1000),x*2)
if __name__=="__main__":unittest.main(verbosity=2)
