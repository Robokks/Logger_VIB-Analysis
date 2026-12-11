"""Windows x64 Python bindings for the native vibration DLL. No mock fallback."""
import ctypes as C
import os,pathlib,threading,time
import numpy as np
U32,U64,SZ,D,P=C.c_uint32,C.c_uint64,C.c_size_t,C.c_double,C.c_void_p
FP,DP=C.POINTER(C.c_float),C.POINTER(D)
class Info(C.Structure):
    _fields_=[(k,U64) for k in ("first_sample","next_sample","processed_blocks","missing_samples","discontinuities","invalid_blocks")]+[("spectrum_valid",U32),("reserved",U32)]
class MultiInfo(C.Structure):
    _fields_=[("stream",Info),("segments",U64),("window_first",U64),("averaged",U32),("reserved",U32)]
class Stats(C.Structure):
    _fields_=[(k,D) for k in ("mean","rms","minimum","maximum","peak")]
class CrossBin(C.Structure):
    _fields_=[(k,D) for k in ("csd_re","csd_im","h1_re","h1_im","h2_re","h2_im","coherence","phase_rad","spectrum_re","spectrum_im")]
class SimChannel(C.Structure):
    _fields_=[(k,D) for k in ("frequency_hz","peak","phase_rad","dc","noise_peak","harmonic_peak")]
class SimBlock(C.Structure):
    _fields_=[(k,U64) for k in ("run_id","first_sample","next_sample","dropped_samples","trigger_sample")]+[("sample_rate",D)]+[(k,U32) for k in ("channels","samples","flags","reserved")]
def bind(lib,name,ret,args):
    f=getattr(lib,name);f.restype=ret;f.argtypes=args;return f
def load_dll(path=None):
    if os.name!="nt" or C.sizeof(P)!=8:raise RuntimeError("Windows x64 Python required")
    path=path or os.environ.get("VE_DLL_PATH") or pathlib.Path(__file__).resolve().parents[1]/"target/release/vibration_engine.dll"
    lib=C.CDLL(str(pathlib.Path(path).resolve()))
    if bind(lib,"ve_abi_version",U32,[])()!=1:raise RuntimeError("Unsupported DLL ABI")
    return lib
def check(rc,op):
    if rc!=0:raise RuntimeError(f"{op}: native error {rc}")
def integer(v,lo,hi,name):
    if not isinstance(v,(int,np.integer)) or not lo<=int(v)<=hi:raise ValueError(name)
    return int(v)
def sample_index(v):
    return integer(v,0,2**64-1,"sample index")
class Handle:
    def __init__(self,lib):
        self.lib=lib;self._h=None;self._lock=threading.RLock()
    def _require(self):
        if not self._h:raise RuntimeError("Handle is closed")
        return self._h
    def close(self):
        with self._lock:
            if self._h:
                h=self._h;self._h=None;self._destroy(h)
    def __enter__(self):
        self._require();return self
    def __exit__(self,*exc):self.close()
class MultiEngine(Handle):
    def __init__(self,lib,channels,fs,fft_len=2048,hop=None,max_block=5120,depth=8,window=1,averages=1,mode=0,reference=None):
        super().__init__(lib)
        self.channels=integer(channels,1,160,"channels")
        self.n=integer(fft_len,200,32768,"fft_len");self.fs=float(fs)
        self.max_block=integer(max_block,1,65536,"max_block")
        hop=self.n if hop is None else integer(hop,1,self.n,"hop")
        depth=integer(depth,1,64,"depth");window=integer(window,0,4,"window")
        averages=integer(averages,1,1000,"averages");mode=integer(mode,0,2,"mode")
        if mode==2:averages=max(averages,2) # native target 1 would just return the latest window
        self.reference=None if reference is None else integer(reference,0,self.channels-1,"reference")
        args=[U32,D,U32,U32,U32,U32,U32,U32,U32]
        values=[self.channels,self.fs,self.n,hop,self.max_block,depth,window,averages,mode]
        self._submit=bind(lib,"ve_multi_submit",C.c_int32,[P,U64,U32,FP,SZ])
        self._read=bind(lib,"ve_multi_read",C.c_int32,[P,C.POINTER(MultiInfo),C.POINTER(Stats),SZ,DP,DP,SZ])
        self._destroy=bind(lib,"ve_multi_destroy",None,[P])
        self._info=bind(lib,"ve_multi_info",C.c_int32,[P,C.POINTER(MultiInfo)])
        self._cross=bind(lib,"ve_cross_read",C.c_int32,[P,C.POINTER(MultiInfo),C.POINTER(CrossBin),SZ,DP,DP,SZ]) if self.reference is not None else None
        if self.reference is not None:
            create=bind(lib,"ve_cross_create",P,args+[U32]);values.append(self.reference)
        else:create=bind(lib,"ve_multi_create",P,args)
        self._h=create(*values)
        if not self._h:raise ValueError("Native configuration rejected")
    def submit(self,first,data):
        first=sample_index(first);x=np.ascontiguousarray(data,dtype=np.float32)
        if x.ndim!=2 or x.shape[0]!=self.channels or not 1<=x.shape[1]<=self.max_block:raise ValueError("Expected channel-major [channels,samples]")
        if not np.isfinite(x).all():raise ValueError("Nonfinite waveform")
        with self._lock:
            rc=self._submit(self._require(),first,x.shape[1],x.ctypes.data_as(FP),x.size)
        if rc==-2:return False
        check(rc,"submit");return True
    def snapshot(self):
        with self._lock:
            h=self._require();i=MultiInfo();s=(Stats*self.channels)()
            a=np.empty((self.channels,self.n//2+1));p=np.empty_like(a)
            rc=self._read(h,C.byref(i),s,len(s),a.ctypes.data_as(DP),p.ctypes.data_as(DP),a.size)
            if rc==-4:return None
            check(rc,"snapshot")
            result={"info":i,"stats":np.ctypeslib.as_array(s).copy(),"frequency":np.arange(self.n//2+1)*self.fs/self.n,
                    "amplitude":a if i.stream.spectrum_valid else None,"psd":p if i.stream.spectrum_valid else None}
            return result
    def cross_snapshot(self):
        if self._cross is None:raise RuntimeError("Reference channel not configured")
        with self._lock:
            i=MultiInfo();b=(CrossBin*(self.channels*(self.n//2+1)))()
            a=np.empty((self.channels,self.n));c=np.empty_like(a)
            rc=self._cross(self._require(),C.byref(i),b,len(b),a.ctypes.data_as(DP),c.ctypes.data_as(DP),a.size)
            if rc==-4:return None
            check(rc,"cross snapshot")
            return {"info":i,"bins":np.ctypeslib.as_array(b).copy().reshape(self.channels,-1),"auto_correlation":a,"cross_correlation":c}
    def wait(self,blocks,timeout=5.):
        deadline=time.monotonic()+timeout
        i=MultiInfo()
        while time.monotonic()<deadline:
            with self._lock:check(self._info(self._require(),C.byref(i)),"status")
            if i.stream.processed_blocks>=blocks:
                r=self.snapshot()
                if r is not None:return r
            time.sleep(.002)
        raise TimeoutError("DSP result deadline")
class Simulator(Handle):
    def __init__(self,lib,channels=128,fs=102400.,max_block=5120,seed=1):
        super().__init__(lib);self.channels=integer(channels,1,160,"channels")
        self.max_block=integer(max_block,1,65536,"max_block")
        self._channel=bind(lib,"ve_sim_channel",C.c_int32,[P,U32,C.POINTER(SimChannel)])
        self._reset=bind(lib,"ve_sim_reset",C.c_int32,[P,U64,U64])
        self._arm=bind(lib,"ve_sim_arm",C.c_int32,[P,U32,D,U32])
        self._skip=bind(lib,"ve_sim_skip",C.c_int32,[P,U64])
        self._generate=bind(lib,"ve_sim_generate",C.c_int32,[P,U32,C.c_int32,FP,SZ,C.POINTER(SimBlock)])
        self._destroy=bind(lib,"ve_sim_destroy",None,[P])
        self._h=bind(lib,"ve_sim_create",P,[U32,D,U32,U64])(self.channels,float(fs),self.max_block,sample_index(seed))
        if not self._h:raise ValueError("Native simulator configuration rejected")
    def configure(self,ch,frequency=1000.,peak=1.,phase=0.,dc=0.,noise=0.,harmonic=0.):
        ch=integer(ch,0,self.channels-1,"channel");c=SimChannel(frequency,peak,phase,dc,noise,harmonic)
        with self._lock:check(self._channel(self._require(),ch,C.byref(c)),"configure")
    def reset(self,run=1,first=0):
        with self._lock:check(self._reset(self._require(),sample_index(run),sample_index(first)),"reset")
    def arm(self,ch,threshold,falling=False):
        with self._lock:check(self._arm(self._require(),integer(ch,0,self.channels-1,"channel"),float(threshold),int(bool(falling))),"arm")
    def skip(self,n):
        with self._lock:check(self._skip(self._require(),sample_index(n)),"skip")
    def generate(self,n=5120,fault_channel=-1):
        n=integer(n,1,self.max_block,"samples");fault=integer(fault_channel,-1,self.channels-1,"fault channel")
        x=np.empty((self.channels,n),dtype=np.float32);m=SimBlock()
        with self._lock:check(self._generate(self._require(),n,fault,x.ctypes.data_as(FP),x.size,C.byref(m)),"generate")
        return x,m
