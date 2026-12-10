"""Load actual release DLL/shared library; independent NumPy oracle."""
import ctypes as C
import pathlib, sys, time, unittest
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
LIB = C.CDLL(str(ROOT / "target" / "release" / ("vibration_engine.dll" if sys.platform == "win32" else "libvibration_engine.so")))
U32, U64, SZ, D, P = C.c_uint32, C.c_uint64, C.c_size_t, C.c_double, C.c_void_p
FP, DP = C.POINTER(C.c_float), C.POINTER(D)
class Info(C.Structure):
    _fields_ = [(n,U64) for n in ("first_sample","next_sample","processed_blocks","missing_samples","discontinuities","invalid_blocks")] + [("spectrum_valid",U32),("reserved",U32)]
class MultiInfo(C.Structure):
    _fields_ = [("stream",Info),("segments",U64),("window_first",U64),("averaged",U32),("reserved",U32)]
class Stats(C.Structure):
    _fields_ = [(n,D) for n in ("mean","rms","minimum","maximum","peak")]

def bind(name, ret, args):
    f=getattr(LIB,name); f.restype=ret; f.argtypes=args; return f
create=bind("ve_multi_create",P,[U32,D,U32,U32,U32,U32,U32,U32,U32])
submit=bind("ve_multi_submit",C.c_int32,[P,U64,U32,FP,SZ])
read=bind("ve_multi_read",C.c_int32,[P,C.POINTER(MultiInfo),C.POINTER(Stats),SZ,DP,DP,SZ])
destroy=bind("ve_multi_destroy",None,[P])

class Engine:
    def __init__(self, channels,n,hop,block,window=1,avg=1,mode=0):
        self.c,self.n,self.b=channels,n,n//2+1
        self.h=create(channels,102400.,n,hop,block,4,window,avg,mode)
        assert self.h
    def __enter__(self): return self
    def __exit__(self,*exc): destroy(self.h)
    def push(self,first,x):
        x=np.ascontiguousarray(x,dtype=np.float32)
        assert x.shape[0]==self.c
        assert submit(self.h,first,x.shape[1],x.ctypes.data_as(FP),x.size)==0
    def result(self,blocks):
        a=np.empty((self.c,self.b)); p=np.empty_like(a)
        info=MultiInfo(); s=(Stats*self.c)()
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            rc=read(self.h,C.byref(info),s,self.c,a.ctypes.data_as(DP),p.ctypes.data_as(DP),a.size)
            if rc==0 and info.stream.processed_blocks>=blocks: return info,s,a,p
            assert rc in (0,-4)
            time.sleep(.002)
        raise AssertionError("DSP timeout")

class TestDLL(unittest.TestCase):
    def test_multichannel_overlap_oracle(self):
        n,hop,c=1000,500,8
        rng=np.random.default_rng(472)
        x=rng.normal(size=(c,2500)).astype(np.float32)
        w=np.hanning(n+1)[:-1]
        factors=np.full(n//2+1,2.); factors[[0,-1]]=1
        specs=np.array([np.fft.rfft(x[:,i:i+n]*w,axis=1) for i in range(0,1501,hop)])
        expected_a=(abs(specs)*factors/w.sum()).mean(axis=0)
        expected_p=(abs(specs)**2*factors/(102400*(w*w).sum())).mean(axis=0)
        with Engine(c,n,hop,1000,avg=4) as e:
            for i,(start,end) in enumerate([(0,700),(700,1600),(1600,2500)],1):
                e.push(start,x[:,start:end]); info,s,a,p=e.result(i)
            self.assertEqual(info.segments,4)
            self.assertEqual(info.window_first,1500)
            np.testing.assert_allclose(a,expected_a,rtol=1e-10,atol=1e-12)
            np.testing.assert_allclose(p,expected_p,rtol=1e-10,atol=1e-13)
            np.testing.assert_allclose([v.rms for v in s],np.sqrt(np.mean(x[:,1600:] .astype(float)**2,axis=1)),rtol=1e-10)
            e.push(3000,x[:,:500]); info,*_=e.result(4)
            self.assertEqual(info.stream.missing_samples,500)
            self.assertEqual(info.stream.spectrum_valid,0)
            self.assertEqual(info.averaged,0)
    def test_128_160_channels(self):
        for c in (128,160):
            n=2048; block=5120
            bins=np.arange(c)%100+1
            x=(np.sin(2*np.pi*bins[:,None]*np.arange(block)/n)*(1+np.arange(c)[:,None]/100)).astype(np.float32)
            with Engine(c,n,n,block,window=0) as e:
                e.push(0,x); info,s,a,p=e.result(1)
                self.assertEqual(info.segments,2)
                np.testing.assert_array_equal(np.argmax(a[:,1:],axis=1)+1,bins)
                np.testing.assert_allclose(a[np.arange(c),bins],1+np.arange(c)/100,rtol=1e-6)
    def test_bad_config(self):
        self.assertFalse(create(161,102400.,1000,500,5120,4,1,4,0))
        self.assertFalse(create(2,102400.,1000,1,5120,4,1,4,0))

class CrossBin(C.Structure):
    _fields_ = [(name,D) for name in ("csd_re","csd_im","h1_re","h1_im","h2_re","h2_im","coherence","phase_rad","spectrum_re","spectrum_im")]
cross_create=bind("ve_cross_create",P,[U32,D,U32,U32,U32,U32,U32,U32,U32,U32])
cross_read=bind("ve_cross_read",C.c_int32,[P,C.POINTER(MultiInfo),C.POINTER(CrossBin),SZ,DP,DP,SZ])
def get_cross(h,c,n,blocks,expected_rc=0):
    deadline=time.monotonic()+15
    info=MultiInfo();bins=(CrossBin*(c*(n//2+1)))()
    auto=np.zeros((c,n));cross=np.zeros_like(auto)
    while time.monotonic()<deadline:
        rc=cross_read(h,C.byref(info),bins,len(bins),auto.ctypes.data_as(DP),cross.ctypes.data_as(DP),auto.size)
        if info.stream.processed_blocks>=blocks:
            assert rc==expected_rc,(rc,expected_rc)
            out=np.ctypeslib.as_array(bins).copy().reshape(c,n//2+1)
            return info,out,auto,cross
        assert rc in (0,-4),rc
        time.sleep(.002)
    raise AssertionError("Cross DSP timeout")

class TestCrossDLL(unittest.TestCase):
    def test_reference_density_frf_and_correlation(self):
        n=1024;fs=102400.;segments=12
        rng=np.random.default_rng(834)
        ref=rng.normal(size=(segments,n))
        x=np.stack([2.5*np.roll(ref,7,axis=1),ref,rng.normal(size=(segments,n)),np.zeros_like(ref)],axis=0)
        x=x.astype(np.float32)
        h=cross_create(4,fs,n,n,n,4,0,segments,0,1)
        self.assertTrue(h)
        try:
            for j in range(segments):
                b=np.ascontiguousarray(x[:,j,:])
                self.assertEqual(submit(h,j*n,n,b.ctypes.data_as(FP),b.size),0)
                info,out,a,c=get_cross(h,4,n,j+1)
            f=np.fft.rfft(x.astype(float),axis=-1)
            factors=np.full(n//2+1,2.); factors[[0,-1]]=1
            scale=factors/(fs*n)
            p=(abs(f)**2).mean(axis=1)*scale
            g=(f[1].conj()[None,:,:]*f).mean(axis=1)*scale
            observed=out["csd_re"]+1j*out["csd_im"]
            np.testing.assert_allclose(observed,g,rtol=1e-10,atol=1e-13)
            np.testing.assert_allclose(out["h1_re"][:3]+1j*out["h1_im"][:3],g[:3]/p[1],rtol=1e-10,atol=1e-11)
            np.testing.assert_allclose(out["h2_re"][:3]+1j*out["h2_im"][:3],p[:3]/g[:3].conj(),rtol=1e-10,atol=1e-10)
            np.testing.assert_allclose(out["coherence"][:3],abs(g[:3])**2/(p[1]*p[:3]),atol=1e-10)
            np.testing.assert_allclose(out["coherence"][0],1.,atol=1e-10)
            self.assertLess(out["coherence"][2].mean(),.2)
            self.assertTrue(np.isnan(out["coherence"][3]).all())
            self.assertTrue(np.isnan(out["h2_re"][3]).all())
            np.testing.assert_allclose(np.exp(1j*out["phase_rad"][0]),np.exp(-2j*np.pi*np.arange(n//2+1)*7/n),atol=1e-7)
            np.testing.assert_allclose(a,np.fft.irfft(p/factors,n=n,axis=-1)*fs,atol=1e-10)
            np.testing.assert_allclose(c,np.fft.irfft(g/factors,n=n,axis=-1)*fs,atol=1e-10)
            self.assertEqual(np.argmax(c[0]),7)
            b=np.ascontiguousarray(x[:,0,:n//2])
            self.assertEqual(submit(h,(segments+1)*n,n//2,b.ctypes.data_as(FP),b.size),0)
            info,*_=get_cross(h,4,n,segments+1,-4)
            self.assertEqual(info.stream.missing_samples,n)
        finally: destroy(h)
    def test_kaiser_window(self):
        n=1000; rng=np.random.default_rng(9);x=rng.normal(size=(2,n)).astype(np.float32)
        with Engine(2,n,n,n,window=4) as e:
            e.push(0,x);info,s,a,p=e.result(1)
            w=np.kaiser(n+1,8.6)[:-1];f=np.fft.rfft(x*w,axis=-1)
            factors=np.full(n//2+1,2.);factors[[0,-1]]=1
            np.testing.assert_allclose(a,abs(f)*factors/w.sum(),rtol=1e-10,atol=1e-12)
            np.testing.assert_allclose(p,abs(f)**2*factors/(102400*(w*w).sum()),rtol=1e-10,atol=1e-13)
    def test_invalid_reference_and_mode(self):
        self.assertFalse(cross_create(2,102400.,1000,500,1000,4,1,4,0,2))
        self.assertFalse(cross_create(2,102400.,1000,500,1000,4,1,4,2,0))

if __name__=="__main__": unittest.main(verbosity=2)
