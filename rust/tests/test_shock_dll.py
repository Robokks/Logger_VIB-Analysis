"""Compiled DLL SRS compared against independent matrix-exponential oracle."""
from python_dll_test import C,np,U32,U64,SZ,D,P,FP,DP,bind,unittest
from scipy.linalg import expm
class Info(C.Structure):
    _fields_=[(k,U64) for k in ("run_id","trigger_sample","first_sample","next_sample","accepted_samples")]+[("state",U32),("reserved",U32)]
class Bin(C.Structure):
    _fields_=[(k,D) for k in ("primary_positive","primary_negative","primary_maximax","residual_positive","residual_negative","residual_maximax","positive","negative","maximax")]
grid=bind("ve_shock_grid",C.c_int32,[D,D,U32,DP,SZ])
create=bind("ve_shock_create",P,[U32,D,D,U32,U32,DP,SZ])
begin=bind("ve_shock_begin",C.c_int32,[P,U64,U64,U64,DP,SZ])
push=bind("ve_shock_push",C.c_int32,[P,U64,U32,FP,SZ])
finish=bind("ve_shock_finish",C.c_int32,[P])
read=bind("ve_shock_read",C.c_int32,[P,C.POINTER(Info),C.POINTER(Bin),SZ])
destroy=bind("ve_shock_destroy",None,[P])
def submit(h,x,first):
    x=np.ascontiguousarray(x,dtype=np.float32)
    return push(h,first,x.shape[1],x.ctypes.data_as(FP),x.size)
def get(h,c,k):
    i=Info();b=(Bin*(c*k))()
    rc=read(h,C.byref(i),b,len(b))
    return rc,i,np.ctypeslib.as_array(b).copy().reshape(c,k)
def reference(x,fs,f,z,sub):
    # Exact FOH using independent augmented state expm: [x,v,u,du/dt].
    w=2*np.pi*f;a=z*w;dt=1/(fs*sub)
    m=np.array([[0,1,0,0],[-w*w,-2*a,-1,0],[0,0,0,1],[0,0,0,0]],float)
    tr=expm(m*dt);state=np.zeros(4);p=[0.]
    for u,v in zip(x[:-1],x[1:]):
        state[2:]=u,(v-u)*fs
        for _ in range(sub):
            state=tr@state;p.append(-w*w*state[0]-2*a*state[1])
    # Dense independent free response; 2000 steps per period, >= 12 decay times.
    steps=int(np.ceil(12/(a*(1/(f*2000)))))
    step=expm(m[:2,:2]/(f*2000));v=state[:2];r=[p[-1]]
    for _ in range(steps):
        v=step@v;r.append(-w*w*v[0]-2*a*v[1])
    return np.array([max(0,max(p)),max(0,-min(p)),max(0,max(r)),max(0,-min(r))])
class TestShock(unittest.TestCase):
    def test_grid(self):
        k=grid(10.,80.,24,None,0);self.assertEqual(k,73)
        f=np.empty(k)
        self.assertEqual(grid(10.,80.,24,f.ctypes.data_as(DP),k),k)
        np.testing.assert_allclose(f,10*2**(np.arange(k)/24))
        self.assertEqual(grid(10.,80.,2,None,0),-1)
    def test_streaming_and_residual(self):
        fs=102400.;sub=4;n=2049;f=np.array([100.,500.,2000.,10000.,20000.])
        t=np.arange(n)/fs
        pulse=np.where((t>=.003)&(t<=.004),10*np.sin(np.pi*(t-.003)/.001),0.)
        x=np.stack([pulse,-2*pulse]).astype(np.float32)
        for z in (.05,.5,.99):
            h=create(2,fs,z,sub,n,f.ctypes.data_as(DP),len(f))
            self.assertTrue(h)
            try:
                self.assertEqual(begin(h,71,200,200+307,None,0),0)
                self.assertEqual(submit(h,x[:,:700],200),0)
                rc,i,b=get(h,2,len(f));self.assertEqual(rc,0);self.assertEqual(i.state,1)
                self.assertTrue(np.isnan(b["residual_positive"]).all())
                self.assertEqual(submit(h,x[:,700:],900),0)
                self.assertEqual(finish(h),0)
                rc,i,b=get(h,2,len(f));self.assertEqual(rc,0);self.assertEqual(i.state,2)
                self.assertEqual(i.next_sample,200+n)
                self.assertEqual(i.trigger_sample,507)
                for k,hz in enumerate(f):
                    ref=reference(x[0].astype(float),fs,hz,z,sub)
                    actual=np.array([b[key][0,k] for key in ("primary_positive","primary_negative","residual_positive","residual_negative")])
                    np.testing.assert_allclose(actual,ref,rtol=4e-5,atol=2e-6)
                np.testing.assert_allclose(b["positive"][1],2*b["negative"][0],atol=1e-9)
                np.testing.assert_allclose(b["maximax"],np.maximum(b["positive"],b["negative"]))
            finally:destroy(h)
    def test_baseline_and_gap(self):
        f=np.array([1000.]);h=create(2,102400.,.05,2,100,f.ctypes.data_as(DP),1)
        self.assertTrue(h)
        try:
            base=np.array([2.,-3.])
            self.assertEqual(begin(h,1,0,20,base.ctypes.data_as(DP),2),0)
            x=np.repeat(base[:,None],100,axis=1)
            self.assertEqual(submit(h,x,0),0)
            self.assertEqual(finish(h),0)
            self.assertEqual(get(h,2,1)[2]["maximax"].max(),0.)
            self.assertEqual(begin(h,2,0,0,None,0),0)
            self.assertEqual(submit(h,x,1),-1)
            rc,i,b=get(h,2,1);self.assertEqual(rc,-4);self.assertEqual(i.state,3)
            self.assertEqual(begin(h,3,0,0,None,0),0)
            self.assertEqual(submit(h,x,0),0)
            self.assertEqual(finish(h),0)
        finally:destroy(h)
    def test_invalid_config(self):
        f=np.array([21000.])
        self.assertFalse(create(1,102400.,.05,4,100,f.ctypes.data_as(DP),1))
        f[0]=1000.
        self.assertFalse(create(1,102400.,1.,4,100,f.ctypes.data_as(DP),1))
if __name__=="__main__":unittest.main(verbosity=2)
