//! Multichannel overlapping streaming spectral analysis.
use crate::{Info, Statistics, statistics, OK, INVALID, FULL, CLOSED, NOT_READY, INTERNAL};
use rayon::prelude::*;
use rustfft::{Fft, FftPlanner, num_complex::Complex};
use std::{sync::{Arc, Mutex, mpsc::{self, SyncSender, TrySendError}}, thread::{self, JoinHandle}};

#[derive(Clone, Copy)]
struct Config { channels:usize, fs:f64, n:usize, hop:usize, max_block:usize, depth:usize,
    window:u32, averages:usize, mode:u32 }
impl Config {
    fn valid(self)->bool {
        (1..=160).contains(&self.channels) && self.fs.is_finite() && self.fs>0.0 && self.fs<=1e6
        && (200..=32768).contains(&self.n) && self.n%2==0
        && self.hop<=self.n && self.hop>=self.n.div_ceil(10)
        && (1..=65536).contains(&self.max_block) && (1..=64).contains(&self.depth)
        && self.window<=3 && (1..=1000).contains(&self.averages) && self.mode<=2
        && self.channels.checked_mul(self.max_block).and_then(|v|v.checked_mul(self.depth+2))
          .and_then(|v|v.checked_mul(4)).is_some_and(|v|v<=512*1024*1024)
    }
}
#[repr(C)]
#[derive(Clone,Copy,Default)]
pub struct MultiInfo { pub stream:Info, pub segments:u64, pub window_first:u64,
    pub averaged:u32, pub reserved:u32 }
#[derive(Clone,Default)]
struct ResultData { info:MultiInfo, stats:Vec<Statistics>, amp:Vec<f64>, psd:Vec<f64> }
struct Channel { history:Vec<f32>, work:Vec<Complex<f64>>, scratch:Vec<Complex<f64>>,
    amp:Vec<f64>, psd:Vec<f64> }
impl Channel {
    fn new(n:usize,scratch:usize)->Self {
        Self {history:Vec::new(),work:vec![Complex::default();n],scratch:vec![Complex::default();scratch],
        amp:vec![0.;n/2+1],psd:vec![0.;n/2+1]}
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
    sw:f64,sw2:f64, expected:Option<u64>, history_first:u64, result:ResultData }
impl Processor {
    fn new(cfg:Config)->Self {
        let fft=FftPlanner::new().plan_fft_forward(cfg.n);
        let window:Vec<_>=(0..cfg.n).map(|i|{
            let p=2.*std::f64::consts::PI*i as f64/cfg.n as f64;
            match cfg.window { 0=>1.,1=>0.5-0.5*p.cos(),
                2=>0.42-0.5*p.cos()+0.08*(2.*p).cos(),
                _=>(-5.*i as f64/(cfg.n-1) as f64).exp() }
        }).collect();
        let sw=window.iter().sum(); let sw2=window.iter().map(|v|v*v).sum();
        let channels=(0..cfg.channels).map(|_|Channel::new(cfg.n,fft.get_inplace_scratch_len())).collect();
        Self{cfg,channels,window,fft,sw,sw2,expected:None,history_first:0,result:ResultData::default()}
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
            info.averaged=count as u32;info.segments+=1;info.window_first=self.history_first+offset as u64;
            info.stream.spectrum_valid=1;offset+=self.cfg.hop;
        }
        if offset>0 {
            for c in &mut self.channels {c.history.drain(..offset);}
            self.history_first+=offset as u64;
            self.result.amp=self.channels.iter().flat_map(|c|c.amp.iter().copied()).collect();
            self.result.psd=self.channels.iter().flat_map(|c|c.psd.iter().copied()).collect();
        }
    }
}

pub struct MultiEngine { cfg:Config, tx:Option<SyncSender<Block>>, latest:Arc<Mutex<ResultData>>, worker:Option<JoinHandle<()>> }
impl Drop for MultiEngine { fn drop(&mut self) {self.tx.take();if let Some(w)=self.worker.take(){let _=w.join();}} }

#[no_mangle]
pub extern "C" fn ve_multi_create(channels:u32,fs:f64,fft_len:u32,hop:u32,max_block:u32,depth:u32,window:u32,averages:u32,mode:u32)->*mut MultiEngine {
    let cfg=Config{channels:channels as usize,fs,n:fft_len as usize,hop:hop as usize,max_block:max_block as usize,
        depth:depth as usize,window,averages:averages as usize,mode};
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
