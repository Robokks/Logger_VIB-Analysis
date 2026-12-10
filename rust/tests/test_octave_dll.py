"""Windows DLL band-power validation using independent NumPy reference."""
from python_dll_test import C,np,U32,SZ,D,DP,bind,unittest,Engine
class Band(C.Structure):
    _fields_=[(k,D) for k in ("lower_hz","center_hz","upper_hz")]
class Value(C.Structure):
    _fields_=[(k,D) for k in ("power","rms","effective_lower_hz","effective_upper_hz","coverage")]
grid=bind("ve_octave_grid",C.c_int32,[D,D,U32,D,U32,C.POINTER(Band),SZ])
integrate=bind("ve_band_integrate",C.c_int32,[U32,D,U32,DP,SZ,C.POINTER(Band),SZ,C.POINTER(Value),SZ])
def bands(lo,hi,div,base=0):
    n=grid(lo,hi,div,1000.,base,None,0)
    assert n>0,n
    out=(Band*n)()
    assert grid(lo,hi,div,1000.,base,out,n)==n
    return out
def calc(p,fs,n,b):
    p=np.ascontiguousarray(p,dtype=np.float64)
    c=p.shape[0];v=(Value*(c*len(b)))()
    rc=integrate(c,fs,n,p.ctypes.data_as(DP),p.size,b,len(b),v,len(v))
    assert rc==0,rc
    return np.ctypeslib.as_array(v).copy().reshape(c,len(b))
def oracle(p,fs,n,b):
    df=fs/n;f=np.arange(n//2+1)*df
    low=np.maximum(0,f-df/2);high=np.minimum(fs/2,f+df/2)
    return np.stack([p@(df*np.maximum(0,np.minimum(high,v.upper_hz)-np.maximum(low,v.lower_hz))/(high-low)) for v in b],axis=1)
class TestOctave(unittest.TestCase):
    def test_grid(self):
        for div in (1,3,6,12,24):
            for base in (0,1):
                b=bands(10.,20000.,div,base)
                centers=np.array([v.center_hz for v in b])
                ratio=2 if base==0 else 10**.3
                np.testing.assert_allclose(centers[1:]/centers[:-1],ratio**(1/div),rtol=1e-12)
                self.assertTrue(any(abs(x-1000)<1e-10 for x in centers))
                self.assertLessEqual(b[0].lower_hz,10.)
                self.assertGreaterEqual(b[-1].upper_hz,20000.)
                np.testing.assert_allclose([v.upper_hz for v in b[:-1]],[v.lower_hz for v in b[1:]],rtol=1e-12)
    def test_fractional_bands_and_clipping(self):
        rng=np.random.default_rng(112)
        n=2048;fs=102400.;p=rng.random((8,n//2+1))
        b=(Band*5)(Band(0,250,500),Band(325,500,800),Band(50000,52000,54000),Band(60000,65000,70000),Band(0,25600,51200))
        v=calc(p,fs,n,b)
        np.testing.assert_allclose(v["power"],oracle(p,fs,n,b),rtol=1e-12,atol=1e-10)
        np.testing.assert_allclose(v["rms"]**2,v["power"],rtol=1e-12)
        np.testing.assert_allclose(v["coverage"][0],[1.,1.,.3,0.,1.])
        np.testing.assert_allclose(v["power"][:,-1],p.sum(axis=1)*fs/n,rtol=1e-12)
    def test_actual_streaming_psd_128_channels(self):
        fs=102400.;n=2048;c=128;t=np.arange(n)/fs
        # Bin-centered 1kHz, 4kHz, DC and Nyquist exercise one-sided endpoint handling.
        a=(1+np.arange(c)/100.)[:,None]
        x=a*(2*np.sin(2*np.pi*1000*t)+.6*np.cos(2*np.pi*4000*t)+.4+.2*(-1.)**np.arange(n))
        with Engine(c,n,n,n,window=0) as e:
            e.push(0,x);info,stats,amp,p=e.result(1)
            self.assertEqual(info.stream.spectrum_valid,1)
            b=(Band*5)(Band(0,100,500),Band(500,1000,1500),Band(3000,4000,5000),Band(50000,51000,51200),Band(0,25600,51200))
            v=calc(p,fs,n,b)
            expected=a[:,0]**2
            np.testing.assert_allclose(v["power"][:,0],expected*.16,rtol=1e-6)
            np.testing.assert_allclose(v["power"][:,1],expected*2.,rtol=1e-6)
            np.testing.assert_allclose(v["power"][:,2],expected*.18,rtol=1e-6)
            np.testing.assert_allclose(v["power"][:,3],expected*.04,rtol=1e-6)
            np.testing.assert_allclose(v["rms"][:,-1],[s.rms for s in stats],rtol=1e-8)
            ob=bands(10.,20000.,24)
            ov=calc(p,fs,n,ob)
            np.testing.assert_allclose(ov["power"],oracle(p,fs,n,ob),rtol=1e-9,atol=1e-12)
    def test_invalid(self):
        self.assertEqual(grid(0.,100.,3,1000.,0,None,0),-1)
        self.assertEqual(grid(10.,100.,25,1000.,0,None,0),-1)
        p=np.ones((1,101));p[0,3]=-1
        b=(Band*1)(Band(0,50,100));v=(Value*1)()
        self.assertEqual(integrate(1,1000.,200,p.ctypes.data_as(DP),p.size,b,1,v,1),-1)
        p[0,3]=np.nan
        self.assertEqual(integrate(1,1000.,200,p.ctypes.data_as(DP),p.size,b,1,v,1),-1)
if __name__=="__main__":unittest.main(verbosity=2)
