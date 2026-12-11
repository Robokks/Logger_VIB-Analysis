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
def validate_sine(lo,hi,band,mode,fs=None):
    if not np.isfinite(lo) or lo<=0:raise ValueError(f"Sine lower frequency {lo:g} Hz must be > 0")
    if not np.isfinite(hi) or hi<=lo:raise ValueError(f"Sine upper frequency {hi:g} Hz must exceed lower frequency {lo:g} Hz")
    if fs is not None and hi>=fs/4:raise ValueError(f"Sine upper frequency {hi:g} Hz must be < sample rate/4 ({fs/4:g} Hz at {fs:g} S/s)")
    if mode not in (0,1):raise ValueError("Sine bandwidth mode must be fixed Hz or proportional percent")
    if not np.isfinite(band) or band<=0:raise ValueError(f"Sine bandwidth {band:g} must be > 0")
    if mode==0 and band>=lo:raise ValueError(f"Sine fixed bandwidth {band:g} Hz must be < lower frequency {lo:g} Hz")
    if mode==1 and band>=100:raise ValueError(f"Sine proportional bandwidth {band:g}% must be < 100%")

def validate_srs(damping,lo,hi,div,fs=None,lp=0.,hp=0.):
    if not np.isfinite(damping) or not .01<=damping<=.99:raise ValueError(f"SRS damping {100*damping:g}% must be 1–99%")
    if not np.isfinite(lo) or lo<.1:raise ValueError(f"SRS lower frequency {lo:g} Hz must be >= 0.1 Hz")
    if not np.isfinite(hi) or hi<=lo:raise ValueError(f"SRS upper frequency {hi:g} Hz must exceed lower frequency {lo:g} Hz")
    upper=min(20000,fs/5) if fs is not None else 20000
    if hi>upper:raise ValueError(f"SRS upper frequency {hi:g} Hz exceeds {upper:g} Hz (20 kHz and sample rate/5 limit)")
    if div not in (1,3,6,12,24):raise ValueError("SRS octave division must be 1, 3, 6, 12 or 24")
    if int(np.floor(np.log2(hi/lo)*div))+1>512:raise ValueError("SRS frequency grid exceeds 512 bins; raise lower frequency, lower upper frequency or reduce octave division")
    if not np.isfinite(lp) or lp<0 or (fs is not None and lp>=fs/2):raise ValueError(f"SRS low-pass cutoff {lp:g} Hz must be zero (off) or below Nyquist")
    if not np.isfinite(hp) or hp<0 or (hp and not hp<lp):raise ValueError(f"SRS band-pass lower cutoff {hp:g} Hz must be zero (off) or below positive upper cutoff {lp:g} Hz")

class Sine(Handle):
    def __init__(self,lib,c,fs,b,ref,lo,hi,band,mode):
        super().__init__(lib);validate_sine(lo,hi,band,mode,fs);self.c=c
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
    """Selected or all-channel SRS, with a bounded post-trigger capture; no pretrigger."""
    def __init__(self,lib,fs,b,ch,damping,lo,hi,div,duration,lp=0.,hp=0.,dc=False,trend=False,channels=1):
        super().__init__(lib);validate_srs(damping,lo,hi,div,fs,lp,hp);self.ch=ch;self.channels=channels;self.all_result=None;self.full_raw=[];self.fs=fs;self.total=max(2,round(duration*fs));self.remaining=0;self.event=None
        self.freq=lo*2.**(np.arange(int(np.floor(np.log2(hi/lo)*div))+1)/div)
        self._destroy=bind(lib,"ve_shock_destroy",None,[P])
        self._begin=bind(lib,"ve_shock_begin",C.c_int32,[P,U64,U64,U64,DP,SZ])
        self._push=bind(lib,"ve_shock_push",C.c_int32,[P,U64,U32,FP,SZ])
        self._finish=bind(lib,"ve_shock_finish",C.c_int32,[P])
        self._read=bind(lib,"ve_shock_read",C.c_int32,[P,C.POINTER(ShockInfo),C.POINTER(ShockBin),SZ])
        self._h=bind(lib,"ve_shock_create",P,[U32,D,D,U32,U32,DP,SZ])(channels,fs,damping,2,b,self.freq.ctypes.data_as(DP),self.freq.size)
        if not self._h:raise ValueError("Invalid shock configuration")
        self.raw=[];self.all_raw=[];self.processed_all=None;self.keep_all=channels>1 and self.total*channels*4<=128*1024**2;self.b=b;self.lp=lp;self.hp=hp;self.dc=dc;self.trend=trend;self.preprocess=bool(lp or hp or dc or trend);self.processed=None
        if self.preprocess and self.total*channels*4>128*1024**2:raise ValueError("All-channel SRS preprocessing exceeds 128 MiB input limit; shorten duration")
        if lp and not 0<lp<fs/2:raise ValueError("Invalid SRS low-pass cutoff")
        if hp and not 0<hp<lp:raise ValueError("Invalid SRS band-pass cutoff")
    def abort(self):
        """Discard a capture that lost samples so that the next trigger can start."""
        zero=np.zeros(self.channels,np.float32)
        self._push(self._require(),2**63,1,zero.ctypes.data_as(FP),zero.size) # wrong index invalidates the event
        self.remaining=0;self.event=None;self.raw=[];self.full_raw=[];self.all_raw=[];self.processed_all=None;self.all_result=None
    def waves(self):
        """Captured waveform of every channel, or None when only one channel is kept."""
        if not self.keep_all:return None
        if self.preprocess:return self.processed_all
        if len(self.all_raw)>1:self.all_raw=[np.concatenate(self.all_raw,axis=1)]
        return self.all_raw[0] if self.all_raw else None
    def process(self,f):
        if self.remaining==0 and f.flags&1:
            self.event=f.trigger;self.remaining=self.total;self.raw=[];self.full_raw=[];self.processed=None;self.all_result=None;self.all_raw=[];self.processed_all=None
            check(self._begin(self._require(),f.run,f.trigger,f.trigger,None,0),"SRS begin")
        if self.remaining:
            start=max(0,self.event-f.first);n=min(self.remaining,f.data.shape[1]-start)
            if n>0:
                x=np.ascontiguousarray(f.data[:,start:start+n] if self.channels>1 else f.data[self.ch:self.ch+1,start:start+n],dtype=np.float32)
                if not self.preprocess:check(self._push(self._require(),f.first+start,n,x.ctypes.data_as(FP),x.size),"SRS push")
                else:self.full_raw.append(x.copy())
                self.raw.append(x[self.ch if self.channels>1 else 0].copy());self.remaining-=n
                if self.keep_all and not self.preprocess:self.all_raw.append(x.copy())
                if self.remaining==0:
                    if self.preprocess:
                        from scipy.signal import butter,sosfilt,detrend
                        y=np.concatenate(self.full_raw,axis=1).astype(np.float64);self.full_raw.clear()
                        if self.trend:y=detrend(y,axis=1)
                        elif self.dc:y-=y.mean(axis=1,keepdims=True)
                        if self.lp:
                            cutoff=[self.hp,self.lp] if self.hp else self.lp
                            y=sosfilt(butter(4,cutoff,btype="bandpass" if self.hp else "lowpass",fs=self.fs,output="sos"),y)
                        self.processed=np.ascontiguousarray(y[self.ch if self.channels>1 else 0],dtype=np.float32)
                        if self.keep_all:self.processed_all=y.astype(np.float32)
                        for j in range(0,y.shape[1],self.b):
                            q=np.ascontiguousarray(y[:,j:j+self.b],dtype=np.float32)
                            check(self._push(self._require(),self.event+j,q.shape[1],q.ctypes.data_as(FP),q.size),"SRS processed push")
                    check(self._finish(self._require()),"SRS finish")
        if self.event is None or (self.preprocess and self.remaining):return None
        info=ShockInfo();r=(ShockBin*(self.freq.size*self.channels))()
        rc=self._read(self._require(),C.byref(info),r,len(r))
        if rc==-4:return None
        check(rc,"SRS read")
        self.all_result=np.ctypeslib.as_array(r).copy().reshape(self.channels,-1)
        return info,self.freq.copy(),self.all_result[self.ch if self.channels>1 else 0].copy(),self.processed.copy() if self.processed is not None else np.concatenate(self.raw)
