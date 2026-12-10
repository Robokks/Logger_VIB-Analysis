"""Independent generated linear chirps and constant tone tests against compiled DLL."""
from python_dll_test import C, np, U32,U64,SZ,D,P,FP,bind,unittest
class Info(C.Structure):
    _fields_=[(k,U64) for k in ("run_id","first_sample","next_sample","gaps")]+[(k,D) for k in ("center_sample","frequency_hz","sweep_hz_per_s","bandwidth_hz")]+[("valid",U32),("reserved",U32)]
class Row(C.Structure):
    _fields_=[(k,D) for k in ("fundamental_peak","fundamental_rms","broadband_rms","phase_rad","transmissibility","dc")]
create=bind("ve_sine_create",P,[U32,U32,D,U32,U32,D,D,D,U32,D])
push=bind("ve_sine_push",C.c_int32,[P,U64,U64,U32,FP,SZ])
read=bind("ve_sine_read",C.c_int32,[P,C.POINTER(Info),C.POINTER(Row),SZ])
destroy=bind("ve_sine_destroy",None,[P])
def submit(h,x,first,run=1):
    x=np.ascontiguousarray(x,dtype=np.float32)
    return push(h,run,first,x.shape[1],x.ctypes.data_as(FP),x.size)
def result(h,c):
    info=Info(); rows=(Row*c)()
    rc=read(h,C.byref(info),rows,c)
    return rc,info,rows
class TestSine(unittest.TestCase):
    def test_up_down_sweep(self):
        fs=102400.;n=10240;step=5120
        for rate in (1200.,-1200.):
            for mode,band in ((0,40.),(1,4.)):
                h=create(4,1,fs,n,step,500.,1800.,band,mode,.05)
                self.assertTrue(h)
                try:
                    for k in range(6):
                        t=np.arange(k*step,(k+1)*step)/fs
                        phi=2*np.pi*(1100*t+.5*rate*t*t)
                        x=np.stack([2.5*np.sin(phi+.45)+.25*np.sin(3*phi),np.sin(phi),.5*np.sin(phi-.8)+.1,np.zeros_like(t)])
                        rc=submit(h,x,k*step)
                        if k==0:
                            self.assertEqual(rc,-4);continue
                        self.assertEqual(rc,0)
                        rc,i,r=result(h,4);self.assertEqual(rc,0)
                        center=(k*step+step-1-(n-1)/2)/fs
                        self.assertAlmostEqual(i.center_sample,center*fs)
                        self.assertLess(abs(i.frequency_hz-(1100+rate*center)),.5)
                        self.assertLess(abs(i.sweep_hz_per_s-rate),15.)
                        self.assertAlmostEqual(r[0].fundamental_peak,2.5,delta=.02)
                        self.assertAlmostEqual(r[0].phase_rad,.45,delta=.02)
                        self.assertAlmostEqual(r[0].transmissibility,2.5,delta=.02)
                        self.assertAlmostEqual(r[2].fundamental_rms,.5/np.sqrt(2),delta=.01)
                        self.assertAlmostEqual(r[2].phase_rad,-.8,delta=.02)
                        self.assertAlmostEqual(r[2].dc,.1,delta=.01)
                        self.assertEqual(r[3].fundamental_peak,0.)
                        self.assertAlmostEqual(i.bandwidth_hz,band if mode==0 else i.frequency_hz*band/100.)
                    self.assertEqual(submit(h,np.zeros((4,step)),7*step),-4)
                    self.assertEqual(result(h,4)[1].gaps,1)
                    self.assertEqual(submit(h,np.zeros((4,step)),0,run=2),-4)
                    self.assertEqual(result(h,4)[1].valid,0)
                finally: destroy(h)
    def test_broadband_and_reference_loss(self):
        fs=102400.;n=10240;t=np.arange(n)/fs
        phi=2*np.pi*1000*t
        x=np.stack([np.sin(phi),3*np.sin(phi+.4)+.7*np.sin(2*phi)+.2])
        h=create(2,0,fs,n,n,500.,1500.,40.,0,.05)
        self.assertTrue(h)
        try:
            self.assertEqual(submit(h,x,0),0)
            rc,i,r=result(h,2)
            self.assertEqual(rc,0)
            self.assertAlmostEqual(r[1].broadband_rms,np.sqrt(np.mean(x[1]**2)),delta=1e-6)
            self.assertAlmostEqual(r[1].fundamental_peak,3,delta=.01)
            self.assertEqual(submit(h,np.zeros_like(x),n),-4)
            self.assertEqual(result(h,2)[0],-4)
        finally: destroy(h)
    def test_invalid(self):
        self.assertFalse(create(2,2,102400.,10240,5120,500.,1500.,40.,0,.05))
        self.assertFalse(create(2,0,102400.,10240,5120,500.,1500.,100.,1,.05))
if __name__=="__main__":unittest.main(verbosity=2)
