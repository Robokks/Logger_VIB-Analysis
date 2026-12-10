"""Compiled Windows DLL filter validation against SciPy independently designed SOS."""
from python_dll_test import C,np,U32,U64,SZ,D,P,FP,DP,bind,unittest
from scipy import signal
class Sos(C.Structure):
    _fields_=[(k,D) for k in ("b0","b1","b2","a1","a2")]
class Info(C.Structure):
    _fields_=[(k,U64) for k in ("next_sample","processed_samples","gaps")]+[("state",U32),("reserved",U32)]
design=bind("ve_filter_design",C.c_int32,[U32,U32,U32,D,D,D,C.POINTER(Sos),SZ])
create=bind("ve_filter_create",P,[U32,U32,U32,U32,U32,D,D,D])
reset=bind("ve_filter_reset",C.c_int32,[P,U64])
process=bind("ve_filter_process",C.c_int32,[P,U64,U32,FP,SZ,DP,SZ])
info=bind("ve_filter_info",C.c_int32,[P,C.POINTER(Info)])
destroy=bind("ve_filter_destroy",None,[P])
def coeff(f,k,n,fs,lo,hi):
    count=design(f,k,n,fs,lo,hi,None,0)
    assert count>0,count
    a=(Sos*count)()
    assert design(f,k,n,fs,lo,hi,a,count)==count
    return np.array([[v.b0,v.b1,v.b2,1.,v.a1,v.a2] for v in a])
def oracle(f,k,n,fs,lo,hi):
    kind=["lowpass","highpass","bandpass","bandstop"][k]
    wn=lo if k<2 else [lo,hi]
    if f==0:return signal.butter(n,wn,btype=kind,fs=fs,output="sos")
    return signal.bessel(n,wn,btype=kind,fs=fs,output="sos",norm="mag")
def push(h,x,first):
    x=np.ascontiguousarray(x,dtype=np.float32);y=np.empty(x.shape)
    rc=process(h,first,x.shape[1],x.ctypes.data_as(FP),x.size,y.ctypes.data_as(DP),y.size)
    return rc,y
class TestFilters(unittest.TestCase):
    def test_frequency_response_all_types_orders(self):
        fs=102400.;lo=1000.;hi=4000.
        freq=np.unique(np.r_[np.linspace(0,fs/2,513),lo,hi,np.geomspace(1,fs/2,512)])
        for f in (0,1):
            for k in range(4):
                for n in (1,2,3,4,8,12):
                    with self.subTest(family=f,kind=k,order=n):
                        a=coeff(f,k,n,fs,lo,hi);b=oracle(f,k,n,fs,lo,hi)
                        _,ha=signal.sosfreqz(a,worN=freq,fs=fs)
                        _,hb=signal.sosfreqz(b,worN=freq,fs=fs)
                        np.testing.assert_allclose(ha,hb,rtol=2e-7,atol=1e-9)
    def test_streaming_continuity_against_scipy(self):
        rng=np.random.default_rng(314);fs=102400.;lo=1200.;hi=6000.
        x=rng.normal(size=(8,4096)).astype(np.float32);x[0]=0;x[0,0]=1;x[1]=1
        for f in (0,1):
            for k in range(4):
                h=create(8,2048,f,k,5,fs,lo,hi)
                self.assertTrue(h)
                try:
                    self.assertEqual(reset(h,100),0)
                    chunks=[]
                    for a,b in [(0,1000),(1000,2048),(2048,4096)]:
                        rc,y=push(h,x[:,a:b],100+a);self.assertEqual(rc,0);chunks.append(y)
                    expected=signal.sosfilt(oracle(f,k,5,fs,lo,hi),x.astype(float),axis=1)
                    np.testing.assert_allclose(np.concatenate(chunks,axis=1),expected,rtol=1e-7,atol=1e-9)
                    i=Info();self.assertEqual(info(h,C.byref(i)),0)
                    self.assertEqual(i.next_sample,4196);self.assertEqual(i.processed_samples,4096)
                    self.assertEqual(push(h,x[:,:10],4197)[0],-1)
                    self.assertEqual(info(h,C.byref(i)),0);self.assertEqual(i.state,2);self.assertEqual(i.gaps,1)
                    self.assertEqual(reset(h,0),0)
                    rc,y=push(h,x[:,:100],0);self.assertEqual(rc,0)
                    np.testing.assert_allclose(y,expected[:,:100],rtol=1e-7,atol=1e-9)
                finally:destroy(h)
    def test_160_channels(self):
        c=160;fs=102400.;lo=5000.;n=5120
        x=np.random.default_rng(111).normal(size=(c,n)).astype(np.float32)
        h=create(c,n,0,0,4,fs,lo,0.)
        self.assertTrue(h)
        try:
            self.assertEqual(reset(h,0),0)
            rc,y=push(h,x,0);self.assertEqual(rc,0)
            np.testing.assert_allclose(y,signal.sosfilt(oracle(0,0,4,fs,lo,0.),x,axis=1),rtol=1e-7,atol=1e-9)
        finally:destroy(h)
    def test_invalid_and_nan(self):
        self.assertEqual(design(0,2,4,102400.,1000.,900.,None,0),-1)
        self.assertEqual(design(1,0,13,102400.,1000.,0.,None,0),-1)
        self.assertEqual(design(0,0,4,102400.,51200.,0.,None,0),-1)
        self.assertFalse(create(161,10,0,0,4,102400.,1000.,0.))
        h=create(1,10,0,0,4,102400.,1000.,0.)
        self.assertTrue(h)
        try:
            self.assertEqual(reset(h,0),0)
            x=np.zeros((1,10),dtype=np.float32);x[0,2]=np.nan
            self.assertEqual(push(h,x,0)[0],-1)
            i=Info();self.assertEqual(info(h,C.byref(i)),0);self.assertEqual(i.state,2)
        finally:destroy(h)
if __name__=="__main__":unittest.main(verbosity=2)
