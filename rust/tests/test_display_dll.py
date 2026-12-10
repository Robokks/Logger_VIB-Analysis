"""Windows DLL: envelope extrema, peak picking, cursor and bounded waterfall."""
from python_dll_test import C,np,U32,U64,SZ,D,P,DP,FP,bind,unittest
class Envelope(C.Structure):
    _fields_=[(k,U64) for k in ("first_sample","end_sample_exclusive","min_sample","max_sample")]+[(k,D) for k in ("minimum","maximum","first","last","rms")]
class Peak(C.Structure):
    _fields_=[("bin",U64)]+[(k,D) for k in ("frequency_hz","amplitude","interpolated_hz","interpolated_amplitude")]
class Meta(C.Structure):
    _fields_=[("run_id",U64),("revision",U64),("window_first",U64),("timestamp_ns",C.c_int64)]
class Info(C.Structure):
    _fields_=[(k,U64) for k in ("stored","evicted","resets","rejected")]
envelope=bind("ve_display_envelope",C.c_int32,[U32,U32,U64,U32,FP,SZ,C.POINTER(Envelope),SZ])
peaks=bind("ve_display_peaks",C.c_int32,[DP,SZ,D,D,D,D,U32,U32,U32,C.POINTER(Peak),SZ])
cursor=bind("ve_display_cursor",C.c_int32,[DP,SZ,D,D,C.POINTER(Peak)])
create=bind("ve_waterfall_create",P,[U32,U32])
push=bind("ve_waterfall_push",C.c_int32,[P,C.POINTER(Meta),DP,SZ])
read=bind("ve_waterfall_read",C.c_int32,[P,C.POINTER(Info),C.POINTER(Meta),SZ,DP,SZ])
destroy=bind("ve_waterfall_destroy",None,[P])
def ptr(x):return x.ctypes.data_as(DP)
class TestDisplay(unittest.TestCase):
    def test_160_channel_envelope(self):
        rng=np.random.default_rng(150)
        c,n,b=160,5120,317
        x=rng.normal(size=(c,n)).astype(np.float32)
        x[0,123]=1000;x[1,400]=-2000
        v=(Envelope*(c*b))()
        self.assertEqual(envelope(c,n,1000,b,x.ctypes.data_as(FP),x.size,v,len(v)),0)
        a=np.ctypeslib.as_array(v).reshape(c,b)
        for i in range(b):
            l=i*n//b;r=(i+1)*n//b;q=x[:,l:r].astype(float)
            np.testing.assert_array_equal(a["minimum"][:,i],q.min(axis=1))
            np.testing.assert_array_equal(a["maximum"][:,i],q.max(axis=1))
            np.testing.assert_array_equal(a["min_sample"][:,i],1000+l+q.argmin(axis=1))
            np.testing.assert_array_equal(a["max_sample"][:,i],1000+l+q.argmax(axis=1))
            np.testing.assert_allclose(a["rms"][:,i],np.sqrt(np.mean(q*q,axis=1)),rtol=1e-12)
        self.assertEqual(a["maximum"][0].max(),1000)
        self.assertEqual(a["minimum"][1].min(),-2000)
        x[0,0]=np.nan
        self.assertEqual(envelope(c,n,1000,b,x.ctypes.data_as(FP),x.size,v,len(v)),-1)
    def test_peaks_and_manual_cursor(self):
        x=np.zeros(101);x[20:23]=[8.,10.,9.];x[50]=7.;x[70:73]=5.
        p=(Peak*10)()
        k=peaks(ptr(x),x.size,5.,50.,400.,4.,5,10,1,p,10)
        self.assertEqual(k,3)
        self.assertEqual([p[i].bin for i in range(k)],[21,50,71])
        self.assertAlmostEqual(p[0].interpolated_hz,(21+1/6)*5.)
        self.assertAlmostEqual(p[0].interpolated_amplitude,10+1/24.)
        one=Peak();self.assertEqual(cursor(ptr(x),x.size,5.,104.,C.byref(one)),0)
        self.assertEqual(one.bin,21);self.assertEqual(one.amplitude,10)
        self.assertEqual(cursor(ptr(x),x.size,5.,1000.,C.byref(one)),-1)
        self.assertEqual(peaks(ptr(x),x.size,5.,200.,300.,4.,1,10,0,p,10),1)
    def test_bounded_waterfall(self):
        h=create(9,3);self.assertTrue(h)
        try:
            for i in range(5):
                x=np.arange(9,dtype=float)+i
                m=Meta(1,2,100+i*512,100000+i*500)
                self.assertEqual(push(h,C.byref(m),ptr(x),x.size),0)
            info=Info();meta=(Meta*3)();v=np.empty((3,9))
            self.assertEqual(read(h,C.byref(info),None,0,None,0),3)
            self.assertEqual(read(h,C.byref(info),meta,3,ptr(v),v.size),3)
            self.assertEqual(info.evicted,2)
            np.testing.assert_array_equal(v,np.arange(9)+np.arange(2,5)[:,None])
            self.assertEqual([m.window_first for m in meta],[1124,1636,2148])
            self.assertEqual(push(h,C.byref(Meta(1,2,2148,0)),ptr(x),9),-1)
            self.assertEqual(push(h,C.byref(Meta(1,3,0,0)),ptr(x),9),0)
            self.assertEqual(read(h,C.byref(info),meta,3,ptr(v),v.size),1)
            self.assertEqual(info.resets,1);self.assertEqual(info.rejected,1)
        finally:destroy(h)
        self.assertFalse(create(65536,10000))
if __name__=="__main__":unittest.main(verbosity=2)
