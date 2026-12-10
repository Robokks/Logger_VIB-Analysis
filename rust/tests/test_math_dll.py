"""Compiled Windows DLL mathematical functions vs NumPy and SciPy."""
from python_dll_test import C,np,U32,U64,SZ,D,P,DP,bind,unittest
from scipy.integrate import cumulative_trapezoid
class Info(C.Structure):
    _fields_=[(k,U64) for k in ("next_sample","processed_samples","gaps")]+[("state",U32),("reserved",U32)]
class Pair(C.Structure):
    _fields_=[("a",D),("b",D)]
PP=C.POINTER(Pair)
create=bind("ve_math_calculus_create",P,[U32,U32,D,U32])
reset=bind("ve_math_calculus_reset",C.c_int32,[P,U64,DP,SZ])
process=bind("ve_math_calculus_process",C.c_int32,[P,U64,U32,DP,SZ,DP,SZ])
info=bind("ve_math_calculus_info",C.c_int32,[P,C.POINTER(Info)])
destroy=bind("ve_math_calculus_destroy",None,[P])
binary=bind("ve_math_real_binary",C.c_int32,[U32,DP,DP,SZ,SZ,DP,SZ])
unary=bind("ve_math_real_unary",C.c_int32,[U32,DP,SZ,DP,SZ])
complex_binary=bind("ve_math_complex_binary",C.c_int32,[U32,U32,U32,U32,PP,PP,SZ,SZ,PP,SZ])
convert=bind("ve_math_complex_convert",C.c_int32,[U32,U32,PP,SZ,PP,SZ])
fit=bind("ve_math_polyfit",C.c_int32,[DP,DP,SZ,U32,DP,DP,DP,SZ,DP,DP,SZ])
smooth=bind("ve_math_smooth",C.c_int32,[DP,SZ,U32,DP,SZ])
despike=bind("ve_math_despike",C.c_int32,[DP,SZ,U32,D,DP,C.POINTER(C.c_uint8),SZ])
splice=bind("ve_math_splice",C.c_int32,[DP,SZ,SZ,SZ,DP,SZ,DP,SZ])
extract=bind("ve_math_extract",C.c_int32,[DP,SZ,SZ,SZ,DP,SZ])
def arr(x):return np.ascontiguousarray(x,dtype=np.float64)
def ptr(x):return x.ctypes.data_as(DP)
def push(h,x,first):
    x=arr(x);y=np.empty_like(x)
    return process(h,first,x.shape[1],ptr(x),x.size,ptr(y),y.size),y
class TestMath(unittest.TestCase):
    def test_calculus_streaming(self):
        fs=102400.;n=5120;c=160;t=np.arange(n)/fs
        x=arr((1+np.arange(c)[:,None]/100.)*np.sin(2*np.pi*1000*t))
        initial=arr(np.column_stack((np.arange(c)*.001,np.arange(c)*.002)))
        integ=cumulative_trapezoid(x,dx=1/fs,axis=1,initial=0)+initial[:,0,None]
        double=cumulative_trapezoid(integ,dx=1/fs,axis=1,initial=0)+initial[:,1,None]
        diff=np.concatenate([np.zeros((c,1)),np.diff(x,axis=1)*fs],axis=1)
        for mode,expected in enumerate([integ,double,diff]):
            h=create(c,3000,fs,mode);self.assertTrue(h)
            try:
                self.assertEqual(reset(h,100,ptr(initial),initial.size),0)
                ys=[]
                for a,b in [(0,1000),(1000,3000),(3000,n)]:
                    rc,y=push(h,x[:,a:b],100+a);self.assertEqual(rc,0);ys.append(y)
                np.testing.assert_allclose(np.concatenate(ys,axis=1),expected,rtol=1e-10,atol=1e-10)
                i=Info();self.assertEqual(info(h,C.byref(i)),0);self.assertEqual(i.next_sample,n+100)
                self.assertEqual(push(h,x[:,:10],n+101)[0],-1)
                self.assertEqual(info(h,C.byref(i)),0);self.assertEqual(i.gaps,1);self.assertEqual(i.state,2)
                self.assertEqual(reset(h,0,None,0),0)
                bad=x[:,:10].copy();bad[0,0]=np.nan
                self.assertEqual(push(h,bad,0)[0],-1)
            finally:destroy(h)
    def test_real_arithmetic_and_domains(self):
        a=arr([.2,.4,.8]);b=arr([2.]);y=np.zeros(3)
        for op,ref in enumerate([np.add,np.subtract,np.multiply,np.divide,np.power]):
            self.assertEqual(binary(op,ptr(a),ptr(b),3,1,ptr(y),3),0)
            np.testing.assert_allclose(y,ref(a,b),rtol=1e-12)
        for op,ref in enumerate([np.abs,np.sqrt,np.log,np.log10,np.exp,np.sin,np.cos,np.tan,np.arcsin,np.arccos,np.arctan,np.sinh,np.cosh,np.tanh,np.arcsinh,np.arccosh,np.arctanh]):
            x=a+1 if op==15 else a
            self.assertEqual(unary(op,ptr(x),3,ptr(y),3),0)
            np.testing.assert_allclose(y,ref(x),rtol=1e-12)
        y.fill(7.);z=arr([0.])
        self.assertEqual(binary(3,ptr(a),ptr(z),3,1,ptr(y),3),-1)
        np.testing.assert_array_equal(y,7.)
        self.assertEqual(unary(1,ptr(-a),3,ptr(y),3),-1)
    def test_complex_formats(self):
        x=np.array([1+2j,3-4j,-2+.5j]);z=np.array([2-.7j])
        a=(Pair*3)(*[Pair(v.real,v.imag) for v in x]);b=(Pair*1)(Pair(abs(z[0]),np.angle(z[0])))
        y=(Pair*3)()
        for op,ref in enumerate([np.add,np.subtract,np.multiply,np.divide]):
            self.assertEqual(complex_binary(op,0,1,1,a,b,3,1,y,3),0)
            actual=np.array([v.a*np.exp(1j*v.b) for v in y])
            np.testing.assert_allclose(actual,ref(x,z),rtol=1e-12,atol=1e-12)
        self.assertEqual(convert(0,1,a,3,y,3),0)
        np.testing.assert_allclose([v.a for v in y],abs(x))
        np.testing.assert_allclose([v.b for v in y],np.angle(x))
    def test_polynomial_and_detrend(self):
        rng=np.random.default_rng(8);x=arr(1e9+np.arange(200)*.01)
        t=(x-x.mean())/(x.max()-x.min())
        y=arr(3+2*t-.3*t*t+0.001*rng.normal(size=x.size))
        for degree in (0,1,2,8):
            a=D();b=D();c=np.empty(degree+1);f=np.empty(x.size);r=np.empty_like(f)
            self.assertEqual(fit(ptr(x),ptr(y),x.size,degree,C.byref(a),C.byref(b),ptr(c),c.size,ptr(f),ptr(r),r.size),0)
            tx=(x-a.value)/b.value
            expected=np.polynomial.polynomial.polyfit(tx,y,degree)
            np.testing.assert_allclose(c,expected,rtol=1e-8,atol=1e-9)
            np.testing.assert_allclose(f,np.polynomial.polynomial.polyval(tx,expected),atol=1e-10)
            np.testing.assert_allclose(r,y-f,atol=1e-12)
        same=arr(np.ones(x.size))
        self.assertEqual(fit(ptr(same),ptr(y),x.size,8,C.byref(a),C.byref(b),ptr(c),c.size,ptr(f),ptr(r),r.size),-1)
    def test_smooth_spike_editing(self):
        x=arr(np.arange(21.));x[10]=1000.;original=x.copy();y=np.empty_like(x)
        self.assertEqual(smooth(ptr(x),x.size,5,ptr(y),y.size),0)
        np.testing.assert_allclose(y,[x[max(0,i-2):i+3].mean() for i in range(x.size)])
        mask=np.empty(x.size,dtype=np.uint8)
        self.assertEqual(despike(ptr(x),x.size,5,20.,ptr(y),mask.ctypes.data_as(C.POINTER(C.c_uint8)),y.size),0)
        self.assertEqual(mask.sum(),1);self.assertEqual(mask[10],1)
        self.assertEqual(y[10],11.)
        insert=arr([90,91,92]);n=splice(ptr(x),x.size,4,2,ptr(insert),insert.size,None,0)
        self.assertEqual(n,22);out=np.empty(n)
        self.assertEqual(splice(ptr(x),x.size,4,2,ptr(insert),insert.size,ptr(out),n),n)
        np.testing.assert_array_equal(out,np.r_[x[:4],insert,x[6:]])
        v=np.empty(4);self.assertEqual(extract(ptr(x),x.size,5,4,ptr(v),4),0)
        np.testing.assert_array_equal(v,x[5:9])
        np.testing.assert_array_equal(x,original)
if __name__=="__main__":unittest.main(verbosity=2)
