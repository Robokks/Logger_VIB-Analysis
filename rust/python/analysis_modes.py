"""Optional streaming analysis modes. All DSP is performed in the native DLL."""
import ctypes as C
import numpy as np
from vibration import U32,U64,SZ,D,P,FP,DP,bind,check,Handle
class SineInfo(C.Structure):
    _fields_=[(k,U64) for k in ("run_id","first_sample","next_sample","gaps")]+[(k,D) for k in ("center_sample","frequency_hz","sweep_hz_per_s","bandwidth_hz")]+[("valid",U32),("reserved",U32)]
class SineRow(C.Structure):
    _fields_=[(k,D) for k in ("fundamental_peak","fundamental_rms","broadband_rms","phase_rad","transmissibility","dc")]
class ShockInfo(C.Structure):
    _fields_=[(k,U64) for k in ("run_id","trigger_sample","first_sample","next_sample","accepted_samples")]+[("state",U32),("reserved",U32)]
class ShockBin(C.Structure):
    _fields_=[(k,D) for k in ("primary_positive","primary_negative","primary_maximax","residual_positive","residual_negative","residual_maximax","positive","negative","maximax")]
class Sine(Handle):
    def __init__(self,lib,c,fs,b,ref,lo,hi,band,mode):
        super().__init__(lib);self.c=c
        self._destroy=bind(lib,"ve_sine_destroy",None,[P])
        self._push=bind(lib,"ve_sine_push",C.c_int32,[P,U64,U64,U32,FP,SZ])
        self._read=bind(lib,"ve_sine_read",C.c_int32,[P,C.POINTER(SineInfo),C.POINTER(SineRow),SZ])
        n=max(2*b,round(fs*.1))
        self._h=bind(lib,"ve_sine_create",P,[U32,U32,D,U32,U32,D,D,D,U32,D])(c,ref,fs,n,b,lo,hi,band,mode,.01)
        if not self._h:raise ValueError("Invalid sine tracking configuration")
    def process(self,f):
        x=np.ascontiguousarray(f.data,dtype=np.float32)
        rc=self._push(self._require(),f.run,f.first,x.shape[1],x.ctypes.data_as(FP),x.size)
        if rc==-4:return None
        check(rc,"sine push");i=SineInfo();r=(SineRow*self.c)()
        check(self._read(self._require(),C.byref(i),r,self.c),"sine read")
        return i,np.ctypeslib.as_array(r).copy()
class Shock(Handle):
    """One selected channel, post-trigger capture only. Explicitly no pretrigger."""
    def __init__(self,lib,fs,b,ch,damping,lo,hi,div,duration,lp=0.,hp=0.,dc=False,trend=False):
        super().__init__(lib);self.ch=ch;self.fs=fs;self.total=max(2,round(duration*fs));self.remaining=0;self.event=None
        self.freq=lo*2.**(np.arange(int(np.floor(np.log2(hi/lo)*div))+1)/div)
        self._destroy=bind(lib,"ve_shock_destroy",None,[P])
        self._begin=bind(lib,"ve_shock_begin",C.c_int32,[P,U64,U64,U64,DP,SZ])
        self._push=bind(lib,"ve_shock_push",C.c_int32,[P,U64,U32,FP,SZ])
        self._finish=bind(lib,"ve_shock_finish",C.c_int32,[P])
        self._read=bind(lib,"ve_shock_read",C.c_int32,[P,C.POINTER(ShockInfo),C.POINTER(ShockBin),SZ])
        self._h=bind(lib,"ve_shock_create",P,[U32,D,D,U32,U32,DP,SZ])(1,fs,damping,2,b,self.freq.ctypes.data_as(DP),self.freq.size)
        if not self._h:raise ValueError("Invalid shock configuration")
        self.raw=[];self.b=b;self.lp=lp;self.hp=hp;self.dc=dc;self.trend=trend;self.preprocess=bool(lp or hp or dc or trend);self.processed=None
        if lp and not 0<lp<fs/2:raise ValueError("Invalid SRS low-pass cutoff")
        if hp and not 0<hp<lp:raise ValueError("Invalid SRS band-pass cutoff")
    def process(self,f):
        if self.remaining==0 and f.flags&1:
            self.event=f.trigger;self.remaining=self.total;self.raw=[];self.processed=None
            check(self._begin(self._require(),f.run,f.trigger,f.trigger,None,0),"SRS begin")
        if self.remaining:
            start=max(0,self.event-f.first);n=min(self.remaining,f.data.shape[1]-start)
            if n>0:
                x=np.ascontiguousarray(f.data[self.ch,start:start+n],dtype=np.float32)
                if not self.preprocess:check(self._push(self._require(),f.first+start,n,x.ctypes.data_as(FP),x.size),"SRS push")
                self.raw.append(x.copy());self.remaining-=n
                if self.remaining==0:
                    if self.preprocess:
                        from scipy.signal import butter,sosfilt,detrend
                        y=np.concatenate(self.raw).astype(np.float64)
                        if self.trend:y=detrend(y)
                        elif self.dc:y-=y.mean()
                        if self.lp:
                            cutoff=[self.hp,self.lp] if self.hp else self.lp
                            y=sosfilt(butter(4,cutoff,btype="bandpass" if self.hp else "lowpass",fs=self.fs,output="sos"),y)
                        self.processed=np.ascontiguousarray(y,dtype=np.float32)
                        for j in range(0,len(y),self.b):
                            q=self.processed[j:j+self.b]
                            check(self._push(self._require(),self.event+j,len(q),q.ctypes.data_as(FP),q.size),"SRS processed push")
                    check(self._finish(self._require()),"SRS finish")
        if self.event is None or (self.preprocess and self.remaining):return None
        info=ShockInfo();r=(ShockBin*self.freq.size)()
        rc=self._read(self._require(),C.byref(info),r,self.freq.size)
        if rc==-4:return None
        check(rc,"SRS read")
        return info,self.freq.copy(),np.ctypeslib.as_array(r).copy(),self.processed.copy() if self.processed is not None else np.concatenate(self.raw)
