//! Multichannel overlapping streaming spectral analysis.
use crate::{Info, Statistics, statistics, OK, INVALID, FULL, CLOSED, NOT_READY, INTERNAL};
use rayon::prelude::*;
use rustfft::{Fft, FftPlanner, num_complex::Complex};
use std::{sync::{Arc, Mutex, mpsc::{self, SyncSender, TrySendError}}, thread::{self, JoinHandle}};

#[derive(Clone, Copy)]
struct Config { channels:usize, fs:f64, n:usize, hop:usize, max_block:usize, depth:usize,
    window:u32, averages:usize, mode:u32, reference:Option<usize> }
impl Config {
    fn valid(self)->bool {
        (1..=160).contains(&self.channels) && self.fs.is_finite() && self.fs>0.0 && self.fs<=1e6
        && (200..=32768).contains(&self.n) && self.n%2==0
        && self.hop<=self.n && self.hop>=self.n.div_ceil(10)
        && (1..=65536).contains(&self.max_block) && (1..=64).contains(&self.depth)
        && self.window<=4 && self.reference.map_or(true, |r| r<self.channels && self.mode!=2) && (1..=1000).contains(&self.averages) && self.mode<=2
        && self.channels.checked_mul(self.max_block).and_then(|v|v.checked_mul(self.depth+2))
          .and_then(|v|v.checked_mul(4)).is_some_and(|v|v<=512*1024*1024)
    }
}
#[repr(C)]
#[derive(Clone,Copy,Default)]
pub struct MultiInfo { pub stream:Info, pub segments:u64, pub window_first:u64,
    pub averaged:u32, pub reserved:u32 }
#[derive(Clone,Default)]
struct ResultData { info:MultiInfo, stats:Vec<Statistics>, amp:Vec<f64>, psd:Vec<f64>, cross:Vec<CrossBin>, auto_corr:Vec<f64>, cross_corr:Vec<f64> }
struct Channel { history:Vec<f32>, work:Vec<Complex<f64>>, scratch:Vec<Complex<f64>>,
    amp:Vec<f64>, psd:Vec<f64>, cross:Vec<Complex<f64>> }
impl Channel {
    fn new(n:usize,scratch:usize)->Self {
        Self {history:Vec::new(),work:vec![Complex::default();n],scratch:vec![Complex::default();scratch],
        amp:vec![0.;n/2+1],psd:vec![0.;n/2+1],cross:vec![Complex::default();n/2+1]}
    }
    fn calculate(&mut self,offset:usize,w:&[f64],fft:&dyn Fft<f64>,fs:f64,sw:f64,sw2:f64,
        mode:u32,count:usize,target:usize) {
        for (i,v) in self.work.iter_mut().enumerate() {
            *v=Complex::new(f64::from(self.history[offset+i])*w[i],0.);
        }
        fft.process_with_scratch(&mut self.work,&mut self.scratch);
        let n=w.len();
        for k in 0..=n/2 {
            let factor=if k==0 || k==n/2 {1.}else{2.};
            let a=factor*self.work[k].norm()/sw;
            let p=factor*self.work[k].norm_sqr()/(fs*sw2);
            if count==1 {self.amp[k]=a; self.psd[k]=p;}
            else { match mode {
                0=>{self.amp[k]+=(a-self.amp[k])/count as f64;self.psd[k]+=(p-self.psd[k])/count as f64;},
                1=>{let alpha=2./(target as f64+1.);self.amp[k]+=alpha*(a-self.amp[k]);self.psd[k]+=alpha*(p-self.psd[k]);},
                _=>{self.amp[k]=self.amp[k].max(a);self.psd[k]=self.psd[k].max(p);}
            }}
        }
    }
}
struct Block { first:u64, samples:usize, data:Vec<f32> }
struct Processor { cfg:Config, channels:Vec<Channel>, window:Vec<f64>, fft:Arc<dyn Fft<f64>>,
    sw:f64,sw2:f64, inverse:Arc<dyn Fft<f64>>, expected:Option<u64>, history_first:u64, result:ResultData }
impl Processor {
    fn new(cfg:Config)->Self {
        let mut planner=FftPlanner::new();
        let fft=planner.plan_fft_forward(cfg.n);
        let inverse=planner.plan_fft_inverse(cfg.n);
        let window:Vec<_>=(0..cfg.n).map(|i|{
            let p=2.*std::f64::consts::PI*i as f64/cfg.n as f64;
            match cfg.window { 0=>1.,1=>0.5-0.5*p.cos(),
                2=>0.42-0.5*p.cos()+0.08*(2.*p).cos(),
                3=>(-5.*i as f64/(cfg.n-1) as f64).exp(),
                _=>{let t=2.*i as f64/cfg.n as f64-1.; i0(8.6*(1.-t*t).max(0.).sqrt())/i0(8.6)} }
        }).collect();
        let sw=window.iter().sum(); let sw2=window.iter().map(|v|v*v).sum();
        let channels=(0..cfg.channels).map(|_|Channel::new(cfg.n,fft.get_inplace_scratch_len())).collect();
        Self{cfg,channels,window,fft,sw,sw2,inverse,expected:None,history_first:0,result:ResultData::default()}
    }
    fn process(&mut self,b:Block) {
        let info=&mut self.result.info;
        if b.data.iter().any(|v|!v.is_finite()) || self.expected.is_some_and(|v|b.first<v) {
            info.stream.invalid_blocks=info.stream.invalid_blocks.saturating_add(1);return;
        }
        if self.expected!=Some(b.first) {
            if let Some(e)=self.expected {
                info.stream.discontinuities+=1;info.stream.missing_samples=info.stream.missing_samples.saturating_add(b.first-e);
            }
            for c in &mut self.channels {c.history.clear();}
            self.history_first=b.first; info.averaged=0;info.stream.spectrum_valid=0;
        }
        self.expected=Some(b.first+b.samples as u64);
        info.stream.first_sample=b.first; info.stream.next_sample=self.expected.unwrap();info.stream.processed_blocks+=1;
        self.result.stats=b.data.par_chunks_exact(b.samples).map(statistics).collect();
        for (c,values) in self.channels.iter_mut().zip(b.data.chunks_exact(b.samples)) {c.history.extend_from_slice(values);}
        let available=self.channels[0].history.len();
        let mut offset=0;
        while available-offset>=self.cfg.n {
            let old=info.averaged as usize;
            let count=if self.cfg.mode==0 && old==self.cfg.averages {1}else{(old+1).min(self.cfg.averages)};
            // For average length=1 all modes reduce to the current spectrum.
            let (cfg,w,fft,sw,sw2)=(self.cfg,&self.window,&self.fft,self.sw,self.sw2);
            self.channels.par_iter_mut().for_each(|c|c.calculate(offset,w,fft.as_ref(),cfg.fs,sw,sw2,cfg.mode,count,cfg.averages));
            if let Some(r)=cfg.reference {
                let reference=self.channels[r].work[..=cfg.n/2].to_vec();
                self.channels.par_iter_mut().for_each(|c| {
                    for (k,&x) in reference.iter().enumerate() {
                        let factor=if k==0 || k==cfg.n/2 {1.}else{2.};
                        let value=x.conj()*c.work[k]*(factor/(cfg.fs*sw2));
                        if count==1 {c.cross[k]=value;}
                        else {
                            let alpha=if cfg.mode==0 {1./count as f64}else{2./(cfg.averages as f64+1.)};
                            let previous=c.cross[k];c.cross[k]=previous+(value-previous)*alpha;
                        }
                    }
                });
            }
            info.averaged=count as u32;info.segments+=1;info.window_first=self.history_first+offset as u64;
            info.stream.spectrum_valid=1;offset+=self.cfg.hop;
        }
        if offset>0 {
            for c in &mut self.channels {c.history.drain(..offset);}
            self.history_first+=offset as u64;
            self.result.amp=self.channels.iter().flat_map(|c|c.amp.iter().copied()).collect();
            self.result.psd=self.channels.iter().flat_map(|c|c.psd.iter().copied()).collect();
            if let Some(r)=self.cfg.reference {
                let reference=&self.channels[r].psd;
                let n=self.cfg.n;let fs=self.cfg.fs;let sw=self.sw;
                let inv=&self.inverse;
                let rows:Vec<_>=self.channels.par_iter().map(|c|{
                    let bins:Vec<_>=(0..=n/2).map(|k| {
                        let g=c.cross[k];let x=reference[k];let y=c.psd[k];
                        let h1=if x>0. {g/x}else{Complex::new(f64::NAN,f64::NAN)};
                        let h2=if g.norm_sqr()>0. {Complex::new(y,0.)/g.conj()}else{Complex::new(f64::NAN,f64::NAN)};
                        let coh=if x>0. && y>0. {(g.norm_sqr()/(x*y)).clamp(0.,1.)}else{f64::NAN};
                        let factor=if k==0||k==n/2{1.}else{2.};
                        let z=c.work[k]*(factor/sw);
                        CrossBin{csd_re:g.re,csd_im:g.im,h1_re:h1.re,h1_im:h1.im,h2_re:h2.re,h2_im:h2.im,
                            coherence:coh,phase_rad:if g.norm_sqr()>0. {h1.arg()}else{f64::NAN},spectrum_re:z.re,spectrum_im:z.im}
                    }).collect();
                    let auto:Vec<_>=c.psd.iter().map(|&p|Complex::new(p,0.)).collect();
                    (bins, correlation(&auto,n,fs,inv.as_ref()), correlation(&c.cross,n,fs,inv.as_ref()))
                }).collect();
                self.result.cross.clear();self.result.auto_corr.clear();self.result.cross_corr.clear();
                for (bins,a,b) in rows {self.result.cross.extend(bins);self.result.auto_corr.extend(a);self.result.cross_corr.extend(b);}
            }
        }
    }
}

pub struct MultiEngine { cfg:Config, tx:Option<SyncSender<Block>>, latest:Arc<Mutex<ResultData>>, worker:Option<JoinHandle<()>> }
impl Drop for MultiEngine { fn drop(&mut self) {self.tx.take();if let Some(w)=self.worker.take(){let _=w.join();}} }

#[no_mangle]
pub extern "C" fn ve_multi_create(channels:u32,fs:f64,fft_len:u32,hop:u32,max_block:u32,depth:u32,window:u32,averages:u32,mode:u32)->*mut MultiEngine {
        create_engine(channels,fs,fft_len,hop,max_block,depth,window,averages,mode,None)
}
#[no_mangle]
pub extern "C" fn ve_cross_create(channels:u32,fs:f64,fft_len:u32,hop:u32,max_block:u32,depth:u32,window:u32,averages:u32,mode:u32,reference:u32)->*mut MultiEngine {
    create_engine(channels,fs,fft_len,hop,max_block,depth,window,averages,mode,Some(reference as usize))
}
fn create_engine(channels:u32,fs:f64,fft_len:u32,hop:u32,max_block:u32,depth:u32,window:u32,averages:u32,mode:u32,reference:Option<usize>)->*mut MultiEngine {
    let cfg=Config{channels:channels as usize,fs,n:fft_len as usize,hop:hop as usize,max_block:max_block as usize,
        depth:depth as usize,window,averages:averages as usize,mode,reference};
    if !cfg.valid(){return std::ptr::null_mut();}
    let (tx,rx)=mpsc::sync_channel::<Block>(cfg.depth);
    let latest=Arc::new(Mutex::new(ResultData::default()));
    let out=Arc::clone(&latest);
    let worker=thread::Builder::new().name("multi-dsp".into()).spawn(move||{
        let mut p=Processor::new(cfg);
        while let Ok(b)=rx.recv(){p.process(b);match out.lock(){Ok(mut v)=>*v=p.result.clone(),Err(_)=>break,}}
    });
    match worker {Ok(w)=>Box::into_raw(Box::new(MultiEngine{cfg,tx:Some(tx),latest,worker:Some(w)})),Err(_)=>std::ptr::null_mut()}
}
/// # Safety
/// Handle and input must be valid; buffer holds len aligned float32 values.
#[no_mangle]
pub unsafe extern "C" fn ve_multi_submit(h:*const MultiEngine,first:u64,samples:u32,data:*const f32,len:usize)->i32 {
    let Some(e)=h.as_ref() else{return INVALID;};
    let n=samples as usize;
    if data.is_null() || n==0 || n>e.cfg.max_block || e.cfg.channels.checked_mul(n)!=Some(len) || first.checked_add(n as u64).is_none(){return INVALID;}
    let b=Block{first,samples:n,data:std::slice::from_raw_parts(data,len).to_vec()};
    match e.tx.as_ref().unwrap().try_send(b){Ok(())=>OK,Err(TrySendError::Full(_))=>FULL,Err(TrySendError::Disconnected(_))=>CLOSED}
}
/// Progress only, without copying result arrays.
/// # Safety
/// Live handle and writable info pointer.
#[no_mangle]
pub unsafe extern "C" fn ve_multi_info(h:*const MultiEngine,info:*mut MultiInfo)->i32 {
    let Some(e)=h.as_ref() else{return INVALID;};
    if info.is_null(){return INVALID;}
    let Ok(s)=e.latest.lock()else{return INTERNAL;};
    info.write(s.info);OK
}
/// # Safety
/// All output pointers are valid, aligned and nonoverlapping; caps count elements.
#[no_mangle]
pub unsafe extern "C" fn ve_multi_read(h:*const MultiEngine,info:*mut MultiInfo,stats:*mut Statistics,stats_cap:usize,
    amp:*mut f64,psd:*mut f64,cap:usize)->i32 {
    let Some(e)=h.as_ref() else{return INVALID;};
    if info.is_null()||stats.is_null()||amp.is_null()||psd.is_null()||stats_cap<e.cfg.channels||cap<e.cfg.channels*(e.cfg.n/2+1){return INVALID;}
    let Ok(s)=e.latest.lock()else{return INTERNAL;};
    info.write(s.info);
    if s.info.stream.processed_blocks==0{return NOT_READY;}
    std::ptr::copy_nonoverlapping(s.stats.as_ptr(),stats,s.stats.len());
    if s.info.stream.spectrum_valid!=0 {
        std::ptr::copy_nonoverlapping(s.amp.as_ptr(),amp,s.amp.len());
        std::ptr::copy_nonoverlapping(s.psd.as_ptr(),psd,s.psd.len());
    }
    OK
}
/// # Safety
/// Call once after all API calls finish.
#[no_mangle]
pub unsafe extern "C" fn ve_multi_destroy(h:*mut MultiEngine){if !h.is_null(){drop(Box::from_raw(h));}}

#[repr(C)]
#[derive(Clone,Copy,Default)]
pub struct CrossBin {
    pub csd_re:f64,pub csd_im:f64,pub h1_re:f64,pub h1_im:f64,pub h2_re:f64,pub h2_im:f64,
    pub coherence:f64,pub phase_rad:f64,pub spectrum_re:f64,pub spectrum_im:f64
}
fn i0(x:f64)->f64 {
    let mut sum=1.;let mut term=1.;
    for k in 1..=40 {term*=x*x/(4.*(k*k) as f64);sum+=term;if term<sum*1e-16{break;}}
    sum
}
/// Circular correlation from one-sided density. Positive lag corresponds to delayed response.
fn correlation(one:&[Complex<f64>],n:usize,fs:f64,inv:&dyn Fft<f64>)->Vec<f64> {
    let mut v=vec![Complex::default();n];
    v[0]=one[0];v[n/2]=one[n/2];
    for k in 1..n/2 {v[k]=one[k]*0.5;v[n-k]=v[k].conj();}
    inv.process(&mut v);
    v.iter().map(|z|z.re*fs/n as f64).collect()
}
/// Coherent cross-spectrum snapshot; all outputs must be aligned, writable and disjoint.
/// Returns NOT_READY until a complete contiguous segment exists. Undefined ratios are NaN.
#[no_mangle]
pub unsafe extern "C" fn ve_cross_read(h:*const MultiEngine,info:*mut MultiInfo,bins:*mut CrossBin,cap:usize,
    auto:*mut f64,cross:*mut f64,corr_cap:usize)->i32 {
    let Some(e)=h.as_ref()else{return INVALID;};
    if e.cfg.reference.is_none()||info.is_null()||bins.is_null()||auto.is_null()||cross.is_null()
        ||cap<e.cfg.channels*(e.cfg.n/2+1)||corr_cap<e.cfg.channels*e.cfg.n{return INVALID;}
    let Ok(s)=e.latest.lock()else{return INTERNAL;};
    info.write(s.info);
    if s.info.stream.spectrum_valid==0{return NOT_READY;}
    std::ptr::copy_nonoverlapping(s.cross.as_ptr(),bins,s.cross.len());
    std::ptr::copy_nonoverlapping(s.auto_corr.as_ptr(),auto,s.auto_corr.len());
    std::ptr::copy_nonoverlapping(s.cross_corr.as_ptr(),cross,s.cross_corr.len());
    OK
}
