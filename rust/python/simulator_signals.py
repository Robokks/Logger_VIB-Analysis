"""Deterministic synthetic signals, no hardware dependency. Fixed tones remain native."""
import numpy as np
MODES=("Fixed tones","Swept sine","Broadband random","Shock / transient")
class Signals:
    def __init__(self,channels,fs,mode):
        if mode not in MODES:raise ValueError("Invalid waveform mode")
        self.c=channels;self.fs=fs;self.mode=mode
        self.gain=(1+np.arange(channels,dtype=np.float64)*.01)[:,None]
        self.phase=(.015*np.arange(channels))[:,None]
    def block(self,first,n):
        t=(first+np.arange(n,dtype=np.float64))/self.fs
        if self.mode=="Swept sine":
            # Continuous triangular frequency sweep 600–1800 Hz over 4 s.
            u=np.mod(t,4.);fphase=600*u+300*np.minimum(u,2.)**2+np.maximum(u-2.,0.)*1200-300*np.maximum(u-2.,0.)**2
            phase=2*np.pi*fphase
            return np.asarray(self.gain*np.sin(phase+self.phase),dtype=np.float32)
        if self.mode=="Broadband random":
            # Deterministic block seed; correlated reference plus independent noise.
            rng=np.random.default_rng(np.random.SeedSequence([first & 0xffffffff,first>>32,12345]))
            ref=rng.standard_normal(n,dtype=np.float32)
            x=self.gain*ref+.08*rng.standard_normal((self.c,n),dtype=np.float32);x[0]=ref
            return np.asarray(x,dtype=np.float32)
        # Repeated half-sine pulse at 0.1 s in each 1 s cycle, otherwise zero.
        u=np.mod(t,1.)-.1;mask=(u>=0)&(u<.002)
        x=np.zeros(n,np.float64);x[mask]=10*np.sin(np.pi*u[mask]/.002)
        return np.asarray(self.gain*x,dtype=np.float32)
