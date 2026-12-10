//! Deterministic synthetic waveform source. Not an acquisition controller.
use crate::{OK,INVALID};
use rayon::prelude::*;
use std::f64::consts::TAU;
#[repr(C)]
#[derive(Clone,Copy,Default,Debug)]
pub struct SimChannel {
 pub frequency_hz:f64,pub peak:f64,pub phase_rad:f64,pub dc:f64,pub noise_peak:f64,pub harmonic_peak:f64,
}
#[repr(C)]
#[derive(Clone,Copy,Default,Debug)]
pub struct SimBlock {
 pub run_id:u64,pub first_sample:u64,pub next_sample:u64,pub dropped_samples:u64,pub trigger_sample:u64,
 pub sample_rate:f64,pub channels:u32,pub samples:u32,pub flags:u32,pub reserved:u32,
}
pub struct Simulator {
 channels:Vec<SimChannel>,fs:f64,max_block:usize,seed:u64,run:u64,next:u64,skipped:u64,
 trigger_channel:usize,threshold:f64,polarity:u32,armed:bool,previous:Option<f32>,gap:bool,
}
fn hash(mut x:u64)->u64{
 x=x.wrapping_add(0x9e3779b97f4a7c15);x=(x^(x>>30)).wrapping_mul(0xbf58476d1ce4e5b9);
 x=(x^(x>>27)).wrapping_mul(0x94d049bb133111eb);x^(x>>31)
}
fn valid(c:SimChannel,fs:f64)->bool{
 [c.frequency_hz,c.peak,c.phase_rad,c.dc,c.noise_peak,c.harmonic_peak].iter().all(|x|x.is_finite()&&x.abs()<=1e20)
 &&c.frequency_hz>=0.&&c.frequency_hz<fs/2.&&c.peak>=0.&&c.noise_peak>=0.
 &&(c.harmonic_peak==0.||c.frequency_hz<fs/4.)
}
#[no_mangle]
pub extern "C" fn ve_sim_create(channels:u32,fs:f64,max_block:u32,seed:u64)->*mut Simulator{
 if !(1..=160).contains(&channels)||!fs.is_finite()||!(1. ..=1e6).contains(&fs)||!(1..=65536).contains(&max_block){return std::ptr::null_mut();}
 let c=SimChannel{frequency_hz:(fs/16.).min(1000.),peak:1.,..Default::default()};
 Box::into_raw(Box::new(Simulator{channels:vec![c;channels as usize],fs,max_block:max_block as usize,seed,run:0,next:0,skipped:0,trigger_channel:0,threshold:0.,polarity:0,armed:false,previous:None,gap:false}))
}
#[no_mangle]
pub unsafe extern "C" fn ve_sim_channel(h:*mut Simulator,ch:u32,c:*const SimChannel)->i32{
 let Some(e)=h.as_mut()else{return INVALID;};let Some(c)=c.as_ref()else{return INVALID;};
 if ch as usize>=e.channels.len()||!valid(*c,e.fs){return INVALID;}
 e.channels[ch as usize]=*c;e.previous=None;OK
}
#[no_mangle]
pub unsafe extern "C" fn ve_sim_reset(h:*mut Simulator,run:u64,first:u64)->i32{
 let Some(e)=h.as_mut()else{return INVALID;};e.run=run;e.next=first;e.skipped=0;e.previous=None;e.armed=false;e.gap=false;OK
}
#[no_mangle]
pub unsafe extern "C" fn ve_sim_arm(h:*mut Simulator,ch:u32,threshold:f64,polarity:u32)->i32{
 let Some(e)=h.as_mut()else{return INVALID;};if ch as usize>=e.channels.len()||!threshold.is_finite()||polarity>1{return INVALID;}
 e.trigger_channel=ch as usize;e.threshold=threshold;e.polarity=polarity;e.armed=true;e.previous=None;OK
}
#[no_mangle]
pub unsafe extern "C" fn ve_sim_skip(h:*mut Simulator,samples:u64)->i32{
 let Some(e)=h.as_mut()else{return INVALID;};if samples==0{return INVALID;}
 let Some(n)=e.next.checked_add(samples)else{return INVALID;};e.next=n;e.skipped=e.skipped.saturating_add(samples);e.previous=None;e.gap=true;OK
}
/// Serialized handle; output channel-major, cap in float elements. fault_channel=-1 normal,
/// otherwise inject one NaN at first sample of that channel. Flags: 1 trigger,2 gap,4 corruption.
#[no_mangle]
pub unsafe extern "C" fn ve_sim_generate(h:*mut Simulator,samples:u32,fault_channel:i32,out:*mut f32,cap:usize,meta:*mut SimBlock)->i32{
 let Some(e)=h.as_mut()else{return INVALID;};let n=samples as usize;let c=e.channels.len();
 if n==0||n>e.max_block||out.is_null()||meta.is_null()||cap<c*n||fault_channel< -1||fault_channel>=c as i32{return INVALID;}
 let Some(next)=e.next.checked_add(n as u64)else{return INVALID;};let first=e.next;let fs=e.fs;let seed=e.seed;
 let y=std::slice::from_raw_parts_mut(out,c*n);
 y.par_chunks_mut(n).zip(e.channels.par_iter()).enumerate().for_each(|(ch,(row,k))|{
  // Anchor each block to the absolute sample index. Recurrence avoids per-sample trig.
  let step=TAU*k.frequency_hz/fs;let (ds,dc)=step.sin_cos();
  let theta=(step*first as f64+k.phase_rad).rem_euclid(TAU);let (mut s,mut co)=theta.sin_cos();
  for (i,v) in row.iter_mut().enumerate(){
   let noise=if k.noise_peak==0.{0.}else{
    let z=hash(seed^hash(ch as u64)^hash(first+i as u64));
    ((z>>11) as f64*(2./9007199254740992.)-1.)*k.noise_peak
   };
   *v=(k.dc+k.peak*s+k.harmonic_peak*2.*s*co+noise) as f32;
   (s,co)=(s*dc+co*ds,co*dc-s*ds);
  }
 });
 let mut flags=if e.gap{2}else{0};e.gap=false;let mut trigger=u64::MAX;
 if fault_channel>=0{y[fault_channel as usize*n]=f32::NAN;flags|=4;}
 if e.armed{
  for (i,&v) in y[e.trigger_channel*n..(e.trigger_channel+1)*n].iter().enumerate(){
   if !v.is_finite(){e.previous=None;continue;}
   let hit=e.previous.is_some_and(|p|if e.polarity==0{(p as f64)<e.threshold&&(v as f64)>=e.threshold}else{(p as f64)>e.threshold&&(v as f64)<=e.threshold});
   e.previous=Some(v);
   if hit{trigger=first+i as u64;flags|=1;e.armed=false;break;}
  }
 }
 e.next=next;meta.write(SimBlock{run_id:e.run,first_sample:first,next_sample:next,dropped_samples:e.skipped,trigger_sample:trigger,sample_rate:e.fs,channels:c as u32,samples,flags,reserved:0});OK
}
#[no_mangle]
pub unsafe extern "C" fn ve_sim_destroy(h:*mut Simulator){if !h.is_null(){drop(Box::from_raw(h));}}
#[cfg(test)]mod tests{
 use super::*;
 #[test]fn deterministic_noise(){assert_eq!(hash(123),hash(123));assert_ne!(hash(1),hash(2));}
 #[test]fn rejects_aliased_harmonic(){let c=SimChannel{frequency_hz:300.,peak:1.,harmonic_peak:0.5,..Default::default()};assert!(!valid(c,1000.));}
}
