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
if __name__=="__main__": unittest.main(verbosity=2)
