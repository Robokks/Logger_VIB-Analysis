"""Optional NumPy/SciPy backend for the four live workstation pages."""
from types import SimpleNamespace as NS
import numpy as np
from scipy import signal, fft
from analysis_modes import validate_sine, validate_srs

class Context:
    def __enter__(self): return self
    def close(self): pass
    def __exit__(self,*args): self.close()

def ratio(y,x):
    return np.divide(y,x,out=np.zeros_like(y),where=np.abs(x)>1e-30)

class Engine(Context):
    def __init__(self,lib,c,fs,n,hop,max_block,window,averages,mode,reference):
        self.fs,self.n,self.hop,self.ref=fs,n,hop,reference
        self.avg,self.mode=averages,mode
        self.w=signal.get_window(['boxcar','hann','blackman',('exponential',None,n/6),('kaiser',8)][window],n).astype('f')
        self.scale=np.full(n//2+1,2.,dtype='f')
        self.scale[[0,-1]]=1
        self.end=None
        self.gaps=0
        self.buf=np.empty((c,0),'f')
        self.k=0
        self.cross=None
        self.a=self.p=None

    def submit(self,first,x):
        if self.end is not None and first!=self.end:
            self.gaps+=max(0,first-self.end)
            self.buf=self.buf[:,:0]
            self.k=0
            self.a=self.p=self.cross=None
        self.end=first+x.shape[1]
        self.x=x
        self.buf=np.concatenate((self.buf,x),axis=1)
        while self.buf.shape[1]>=self.n:
            self.first=self.end-self.buf.shape[1]
            z=fft.rfft(self.buf[:,:self.n]*self.w)
            self.buf=self.buf[:,self.hop:]
            scale=self.scale/(self.fs*np.dot(self.w,self.w))
            mag=np.abs(z)
            p=mag**2*scale
            a=mag*self.scale/self.w.sum()
            if self.mode==0 and self.k==self.avg:self.k=0
            self.k+=1
            def blend(old,new):
                if self.k==1:return new
                if self.mode==2:return np.maximum(old,new)
                return old+(new-old)/min(self.k,self.avg)
            self.a=blend(self.a,a)
            self.p=blend(self.p,p)
            if self.ref is not None:
                self.z=z*self.scale/self.w.sum()
                self.csd=blend(getattr(self,'csd',None),z*z[self.ref].conj()*scale)
        return True

    def wait(self,count,timeout):
        x=self.x
        stats=[dict(rms=r,minimum=l,maximum=h,peak=max(-l,h)) for r,l,h in zip(
            np.sqrt(np.mean(x*x,axis=1)),x.min(1),x.max(1))]
        s=NS(next_sample=self.end,invalid_blocks=0,processed_blocks=count,missing_samples=self.gaps)
        return dict(info=NS(stream=s,window_first=getattr(self,'first',0)),stats=stats,
            frequency=fft.rfftfreq(self.n,1/self.fs),amplitude=self.a,psd=self.p)

    def cross_snapshot(self):
        if self.p is None:return None
        p=self.p
        q=p[self.ref]
        c=self.csd
        h=ratio(c,q)
        h2=ratio(p.astype(c.dtype),c.conj())
        rows=np.rec.fromarrays([h.real,h.imag,h2.real,h2.imag,c.real,c.imag,np.angle(h),
            self.z.real,self.z.imag,ratio(abs(c)**2,p*q).clip(0,1)],
            names='h1_re,h1_im,h2_re,h2_im,csd_re,csd_im,phase_rad,spectrum_re,spectrum_im,coherence')
        def corr(v):return fft.irfft(v/self.scale)*self.fs
        return dict(bins=rows,auto_correlation=corr(p),cross_correlation=corr(c))

class Sine(Context):
    def __init__(self,lib,c,fs,b,ref,lo,hi,band,mode):
        validate_sine(lo,hi,band,mode,fs)
        self.ref,self.lo,self.hi,self.band,self.mode=ref,lo,hi,band,mode
        self.last=None

    def process(self,f):
        x=f.data
        n=x.shape[1]
        t=(np.arange(n)-(n-1)/2)/f.fs
        ref=x[self.ref]
        if np.std(ref)<1e-9:return None
        hz=fft.rfftfreq(n*4,1/f.fs)
        spec=abs(fft.rfft((ref-ref.mean())*np.hanning(n),n*4))
        k=spec.argmax()
        if not 0<k<len(spec)-1:return None
        l,m,r=np.log(spec[k-1:k+2]+1e-30)
        freq=(k+.5*(l-r)/(l-2*m+r))*hz[1]
        if not self.lo<=freq<=self.hi:return None
        bw=self.band*freq/100 if self.mode else self.band
        rate=0 if self.last is None else (freq-self.last)*f.fs/n
        self.last=freq
        w=np.exp(-.5*(t*np.pi*bw)**2)
        phase=2*np.pi*(freq*t+.5*rate*t*t)
        z=np.sum(x*(w*np.exp(-1j*phase)),axis=1)*2/w.sum()
        a=abs(z)
        if a[self.ref]<1e-10:return None
        rows=np.rec.fromarrays([a,a/np.sqrt(2),np.sqrt(np.mean(x*x,axis=1)),np.angle(z/z[self.ref]),
            a/a[self.ref],x.mean(1)],names='fundamental_peak,fundamental_rms,broadband_rms,phase_rad,transmissibility,dc')
        return NS(run_id=f.run,next_sample=f.first+n,center_sample=f.first+(n-1)/2,frequency_hz=freq,
            sweep_hz_per_s=rate,bandwidth_hz=bw),rows

class Shock(Context):
    def __init__(self,lib,fs,b,ch,damping,lo,hi,div,duration,lp,hp,dc,trend,channels):
        validate_srs(damping,lo,hi,div,fs,lp,hp)
        self.freq=lo*2**(np.arange(int(np.log2(hi/lo)*div)+1)/div)
        self.d,self.fs,self.ch=damping,fs,ch
        self.total=round(duration*fs)
        self.lp,self.hp,self.dc,self.trend=lp,hp,dc,trend
        self.result=self.all_result=self.x=None
        self.abort()
    def abort(self):
        self.remaining=0
        self.parts=[]
    def waves(self):return self.x
    def process(self,f):
        if not self.remaining:
            if not f.flags&1:return self.result
            self.event=f.trigger
            self.remaining=self.total
            self.parts=[]
        start=max(0,self.event-f.first)
        x=f.data[:,start:start+self.remaining]
        self.parts.append(x.copy())
        self.remaining-=x.shape[1]
        if self.remaining:return None
        x=np.concatenate(self.parts,axis=1).astype(float)
        if self.trend:x=signal.detrend(x)
        elif self.dc:x-=x.mean(1,keepdims=True)
        if self.lp:
            sos=signal.butter(4,[self.hp,self.lp] if self.hp else self.lp,
                'bandpass' if self.hp else 'lowpass',fs=self.fs,output='sos')
            x=signal.sosfilt(sos,x)
        self.x=x
        names='primary_positive primary_negative primary_maximax residual_positive residual_negative residual_maximax positive negative maximax'
        out=np.empty((len(x),len(self.freq)),dtype=[(k,float) for k in names.split()])
        for j,hz in enumerate(self.freq):
            w=2*np.pi*hz
            # Absolute acceleration response with piecewise linear base acceleration.
            b,a,_=signal.cont2discrete(([2*self.d*w,w*w],[1,2*self.d*w,w*w]),1/self.fs,method='foh')
            y,state=signal.lfilter(b[0],a,x,zi=np.zeros((len(x),2)))
            tail=signal.lfilter(b[0],a,np.zeros((len(x),int(np.ceil(self.fs/hz/np.sqrt(1-self.d**2)))+2)),zi=state)[0]
            def peaks(v):return np.maximum(0,v.max(1)),np.minimum(0,v.min(1))
            p,m=peaks(y)
            r,s=peaks(tail)
            u,v=np.maximum(p,r),np.minimum(m,s)
            for key,val in zip(names.split(),(p,-m,np.maximum(p,-m),r,-s,np.maximum(r,-s),u,-v,np.maximum(u,-v))):
                out[key][:,j]=val
        self.all_result=out
        info=NS(state=2,trigger_sample=self.event,accepted_samples=self.total)
        self.result=info,self.freq,out[self.ch],x[self.ch]
        return self.result

def octave(lib,p,fs,division,lo,hi):
    hz=np.linspace(0,fs/2,len(p))
    centers=1000*2**(np.arange(np.ceil(division*np.log2(lo/1000)),np.floor(division*np.log2(hi/1000))+1)/division)
    edge=2**(.5/division)
    return centers,np.sqrt([p[(hz>=c/edge)&(hz<c*edge)].sum()*hz[1] for c in centers])



