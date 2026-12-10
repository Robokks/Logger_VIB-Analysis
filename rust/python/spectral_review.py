"""Offline one-sided window energy statistics (RMS per spectral bin)."""
import numpy as np
from scipy.signal import get_window
def window_spectra(y,fs,n,overlap=50,window=1,limit=None):
    y=np.asarray(y,dtype=float)
    if y.ndim!=1 or not np.isfinite(y).all() or not 2<=n<=32768 or n%2 or n>len(y) or fs<=0 or not 0<=overlap<=90:raise ValueError("Invalid spectrum settings or insufficient recorded data")
    hop=max((n+9)//10,round(n*(1-overlap/100)));starts=range(0,len(y)-n+1,hop)
    w=np.exp(-5*np.arange(n)/(n-1)) if window==3 else get_window({0:"boxcar",1:"hann",2:"blackman",4:("kaiser",8.6)}[window],n,fftbins=True)
    hz=np.fft.rfftfreq(n,1/fs);norm=n*np.dot(w,w);stride=max(1,(len(starts)+limit-1)//limit) if limit else 1
    for start in starts[::stride]:
        z=np.abs(np.fft.rfft(y[start:start+n]*w))**2/norm;z[1:-1]*=2
        yield (start+n/2)/fs,hz,z
def band_rms(power,hz,lo,hi):
    hz=np.asarray(hz);power=np.asarray(power)
    if len(hz)<2 or power.shape!=hz.shape or not 0<=lo<hi<=hz[-1]:raise ValueError("RMS band must be within DC and Nyquist")
    df=hz[1]-hz[0];a=np.maximum(0,hz-df/2);b=np.minimum(hz[-1],hz+df/2);fraction=np.maximum(0,np.minimum(b,hi)-np.maximum(a,lo))/(b-a)
    return float(np.sqrt(np.dot(power,fraction)))
def spectral_statistics(y,fs,n,overlap,window,lo,hi):
    total=minimum=maximum=None;count=0
    for _,hz,p in window_spectra(y,fs,n,overlap,window):
        if total is None:total=p.copy();minimum=p.copy();maximum=p.copy()
        else:total+=p;np.minimum(minimum,p,out=minimum);np.maximum(maximum,p,out=maximum)
        count+=1
    mean=total/count
    return hz,np.sqrt(mean),np.sqrt(minimum),np.sqrt(maximum),band_rms(mean,hz,lo,hi),count
def waterfall_data(y,fs,n,overlap,window,start=0):
    rows=list(window_spectra(y,fs,n,overlap,window,limit=256))
    t=np.array([q[0]+start for q in rows]);h=rows[0][1];p=np.stack([q[2] for q in rows])
    return t,h,10*np.log10(np.maximum(p,1e-30))
