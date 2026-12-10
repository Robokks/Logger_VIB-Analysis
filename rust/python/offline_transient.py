"""Offline transient and SRS processing with native shock engine."""
import numpy as np
from scipy.signal import butter,sosfilt,detrend
from offline_sine import prepare_wave
from analysis_modes import Shock,validate_srs
from vibration import load_dll
from wave_tcp import Frame,NO_TRIGGER
def transient_result(x,fs,damping,lo,hi,division,lowpass=0,highpass=0,remove_dc=False,remove_trend=False,dll=None):
    x=np.asarray(x,dtype=np.float64)
    if x.ndim!=1 or len(x)<2 or not np.isfinite(x).all():raise ValueError("Invalid transient waveform: at least two finite samples required")
    validate_srs(damping,lo,hi,division,fs,lowpass,highpass)
    if remove_trend:x=detrend(x)
    elif remove_dc:x=x-x.mean()
    if highpass:
        if not 0<highpass<lowpass<fs/2:raise ValueError("Band-pass requires 0 < lower < upper < Nyquist")
        x=sosfilt(butter(4,[highpass,lowpass],btype="bandpass",fs=fs,output="sos"),x)
    elif lowpass:
        if not 0<lowpass<fs/2:raise ValueError("Invalid low-pass")
        x=sosfilt(butter(4,lowpass,fs=fs,output="sos"),x)
    b=min(5120,len(x));last=None
    with Shock(load_dll(dll),fs,b,0,damping,lo,hi,division,len(x)/fs) as sh:
        for i in range(0,len(x),b):
            block=np.ascontiguousarray(x[None,i:i+b],dtype=np.float32)
            last=sh.process(Frame(1,i//b,i,0 if i==0 else NO_TRIGGER,fs,1 if i==0 else 0,block))
    if last is None or last[0].state!=2:raise ValueError("Incomplete SRS")
    return last
def srs_products(result,fs):
    info,hz,bins,raw=result
    return [("Event waveform",np.arange(len(raw))/fs,raw,"")]+[(k,hz,bins[k],"") for k in bins.dtype.names]
