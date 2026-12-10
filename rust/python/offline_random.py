"""Offline random spectral products using the native multichannel DLL."""
import ctypes as C
import numpy as np
from scipy.integrate import cumulative_trapezoid
from offline_sine import prepare_wave
from vibration import load_dll,MultiEngine,bind,U32,D,SZ,DP
class Band(C.Structure):_fields_=[(k,D) for k in ("lower","center","upper")]
class Value(C.Structure):_fields_=[(k,D) for k in ("power","rms","lo","hi","coverage")]
def random_result(x,fs,lines,averages,mode,overlap,window,target=0,lowpass=0,dll=None):
    x,fs=prepare_wave(x,fs,target,lowpass);n=int(lines)*2
    if not 100<=lines<=16384 or not 1<=averages<=1000 or not 0<=overlap<=90 or x.shape[1]<n:raise ValueError("Invalid FFT settings or short signal")
    lib=load_dll(dll);b=min(5120,x.shape[1]);hop=max((n+9)//10,round(n*(1-overlap/100)))
    with MultiEngine(lib,len(x),fs,n,hop=hop,max_block=b,window=window,averages=averages,mode=mode,reference=0 if mode!=2 else None) as eng:
        for i,start in enumerate(range(0,x.shape[1],b),1):
            if not eng.submit(start,x[:,start:start+b]):raise RuntimeError("DSP queue full")
            r=eng.wait(i,10.)
        if r["amplitude"] is None:raise ValueError("No complete FFT window")
        r["cross"]=eng.cross_snapshot() if mode!=2 else None
    r["fs"]=fs;r["wave"]=x;return r
def octave(lib,psd,fs,div,lo,hi):
    p=np.ascontiguousarray(psd,dtype=np.float64);n=(p.size-1)*2
    grid=bind(lib,"ve_octave_grid",C.c_int32,[D,D,U32,D,U32,C.POINTER(Band),SZ])
    count=grid(lo,hi,div,1000.,0,None,0)
    if count<=0:raise ValueError("Invalid octave range")
    bands=(Band*count)();rc=grid(lo,hi,div,1000.,0,bands,count)
    if rc<0:raise ValueError("Octave grid failed")
    out=(Value*count)();f=bind(lib,"ve_band_integrate",C.c_int32,[U32,D,U32,DP,SZ,C.POINTER(Band),SZ,C.POINTER(Value),SZ])
    if f(1,fs,n,p.ctypes.data_as(DP),p.size,bands,count,out,count)!=0:raise ValueError("Band integration failed")
    return np.array([v.center for v in bands]),np.array([v.rms for v in out])
def products(r,ch=1,division=3,dll=None):
    hz=r["frequency"];x=r["wave"][ch];fs=r["fs"];t=np.arange(len(x))/fs;psd=r["psd"][ch]
    p=[("FFT amplitude",hz,r["amplitude"][ch],""),("PSD",hz,psd,"unit²/Hz"),("Integral",t,cumulative_trapezoid(x,dx=1/fs,initial=0),""),("Derivative",t,np.r_[0,np.diff(x)*fs],"")]
    if hz[-1]>1:
        a,b=octave(load_dll(dll),psd,fs,division,max(1,hz[1]),hz[-1]);p.append(("Fractional octave RMS",a,b,""))
    if r["cross"] is not None:
        z=r["cross"]["bins"][ch];h=z["h1_re"]+1j*z["h1_im"];csd=z["csd_re"]+1j*z["csd_im"];lags=np.arange(r["cross"]["auto_correlation"].shape[1])/fs
        p.extend([("CSD",hz,csd,""),("Coherence",hz,z["coherence"],""),("FRF H1",hz,h,""),("Phase",hz,z["phase_rad"],"rad"),("Real spectrum",hz,z["spectrum_re"],""),("Imaginary spectrum",hz,z["spectrum_im"],""),("Auto correlation (circular)",lags,r["cross"]["auto_correlation"][ch],""),("Cross correlation (circular)",lags,r["cross"]["cross_correlation"][ch],"")])
    return p
