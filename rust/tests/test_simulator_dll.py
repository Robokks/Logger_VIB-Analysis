from python_dll_test import C,np,U32,U64,SZ,D,P,FP,bind,unittest,Engine
class Channel(C.Structure):
    _fields_=[(k,D) for k in ("frequency_hz","peak","phase_rad","dc","noise_peak","harmonic_peak")]
class Meta(C.Structure):
    _fields_=[(k,U64) for k in ("run_id","first_sample","next_sample","dropped_samples","trigger_sample")]+[("sample_rate",D)]+[(k,U32) for k in ("channels","samples","flags","reserved")]
create=bind("ve_sim_create",P,[U32,D,U32,U64])
channel=bind("ve_sim_channel",C.c_int32,[P,U32,C.POINTER(Channel)])
reset=bind("ve_sim_reset",C.c_int32,[P,U64,U64])
arm=bind("ve_sim_arm",C.c_int32,[P,U32,D,U32])
skip=bind("ve_sim_skip",C.c_int32,[P,U64])
generate=bind("ve_sim_generate",C.c_int32,[P,U32,C.c_int32,FP,SZ,C.POINTER(Meta)])
destroy=bind("ve_sim_destroy",None,[P])
def get(h,c,n,fault=-1):
    y=np.empty((c,n),dtype=np.float32);m=Meta()
    assert generate(h,n,fault,y.ctypes.data_as(FP),y.size,C.byref(m))==0
    return y,m
class TestSimulator(unittest.TestCase):
    def test_128_160_tone_oracle_and_fft(self):
        fs=102400.;n=5120
        for c in (128,160):
            h=create(c,fs,n,9);self.assertTrue(h)
            try:
                for i in range(c):
                    self.assertEqual(channel(h,i,C.byref(Channel(1000.,1+i/100.,i/100.,.1,0.,.2))),0)
                self.assertEqual(reset(h,44,0),0)
                x,m=get(h,c,n);self.assertEqual(m.run_id,44);self.assertEqual(m.next_sample,n)
                t=np.arange(n)/fs;phase=2*np.pi*1000*t+np.arange(c)[:,None]/100.
                ref=.1+(1+np.arange(c)[:,None]/100.)*np.sin(phase)+.2*np.sin(2*phase)
                np.testing.assert_allclose(x,ref,rtol=1e-6,atol=2e-7)
                with Engine(c,n,n,n,window=0) as e:
                    e.push(0,x);info,stats,a,p=e.result(1)
                    self.assertEqual(info.stream.spectrum_valid,1)
                    np.testing.assert_allclose(a[:,50],1+np.arange(c)/100.,rtol=1e-6)
                    np.testing.assert_allclose(a[:,100],.2,rtol=1e-6)
            finally:destroy(h)
    def test_trigger_gap_corruption(self):
        h=create(2,1000.,100,1);self.assertTrue(h)
        try:
            self.assertEqual(channel(h,0,C.byref(Channel(10.,1.,0.,0.,0.,0.))),0)
            self.assertEqual(reset(h,7,0),0);self.assertEqual(arm(h,0,.5,0),0)
            a,m=get(h,2,5);self.assertEqual(m.flags,0)
            b,m=get(h,2,30);self.assertEqual(m.flags,1);self.assertEqual(m.trigger_sample,9)
            self.assertEqual(skip(h,10),0)
            z,m=get(h,2,10,1);self.assertEqual(m.first_sample,45);self.assertEqual(m.flags,6)
            self.assertEqual(m.dropped_samples,10);self.assertTrue(np.isnan(z[1,0]))
            self.assertEqual(m.trigger_sample,2**64-1)
            self.assertEqual(reset(h,8,0),0);self.assertEqual(arm(h,0,-.5,1),0)
            z,m=get(h,2,100);self.assertEqual(m.trigger_sample,59)
        finally:destroy(h)
    def test_seed_and_block_partition(self):
        h=create(1,102400.,5120,92);self.assertTrue(h)
        try:
            self.assertEqual(channel(h,0,C.byref(Channel(1234.,2.,.2,.1,.3,0.))),0)
            reset(h,1,0);x,m=get(h,1,5120)
            reset(h,1,0);a,_=get(h,1,1000);b,_=get(h,1,4120)
            np.testing.assert_allclose(np.concatenate([a,b],axis=1),x,rtol=1e-6,atol=2e-7)
            self.assertEqual(channel(h,0,C.byref(Channel(60000.,1.,0.,0.,0.,0.))),-1)
        finally:destroy(h)
if __name__=="__main__":unittest.main(verbosity=2)
