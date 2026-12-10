"""Offline tracked sine re-analysis using the Windows Rust DLL."""
import numpy as np
from scipy.signal import butter,sosfilt,resample_poly
from fractions import Fraction
from analysis_modes import Sine
from vibration import load_dll
from wave_tcp import Frame,NO_TRIGGER
def prepare_wave(x,fs,target=0,lowpass=0):
    x=np.asarray(x,dtype=np.float64)
    if x.ndim!=2 or not np.isfinite(x).all() or fs<=0:raise ValueError("Invalid input waveform")
    if lowpass:
        if not 0<lowpass<fs/2:raise ValueError("Invalid low-pass cutoff")
        x=sosfilt(butter(4,lowpass,fs=fs,output="sos"),x,axis=1)
    if target and target!=fs:
        if not 0<target<=fs:raise ValueError("Analysis sample rate must not exceed source rate")
        ratio=Fraction(target/fs).limit_denominator(10000);x=resample_poly(x,ratio.numerator,ratio.denominator,axis=1);fs=fs*ratio.numerator/ratio.denominator
    return np.ascontiguousarray(x,dtype=np.float32),fs
def sine_result(x,fs,lo,hi,band,mode=0,target=0,lowpass=0,dll=None):
    x,fs=prepare_wave(x,fs,target,lowpass);b=max(1,min(5120,round(fs*.05)));records=[]
    with Sine(load_dll(dll),len(x),fs,b,0,lo,hi,band,mode) as s:
        for start in range(0,x.shape[1],b):
            block=np.ascontiguousarray(x[:,start:start+b]);r=s.process(Frame(1,start//b,start,NO_TRIGGER,fs,0,block))
            if r is not None:
                info,rows=r
                records.append((info.frequency_hz,info.sweep_hz_per_s,info.bandwidth_hz,rows.copy()))
    if not records:raise ValueError("No valid reference tracking window; check signal and frequency range")
    f=np.array([r[0] for r in records]);out=np.stack([r[3] for r in records])
    return f,out
def concat_sine(runs):
    if not runs:raise ValueError("Select at least one run")
    return np.concatenate([r[0] for r in runs]),np.concatenate([r[1] for r in runs],axis=0)
