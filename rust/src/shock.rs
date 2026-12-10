//! Streaming absolute-acceleration shock response spectrum (linear SDOF).
//! Input is synchronized calibrated acceleration. Event timing is controller-owned.
use crate::{OK,INVALID,NOT_READY};
use rayon::prelude::*;
use std::f64::consts::PI;
#[repr(C)]
#[derive(Clone,Copy,Default)]
pub struct ShockInfo {
    pub run_id:u64,pub trigger_sample:u64,pub first_sample:u64,pub next_sample:u64,
    pub accepted_samples:u64,pub state:u32,pub reserved:u32,
}
#[repr(C)]
#[derive(Clone,Copy,Default,Debug)]
pub struct ShockBin {
    pub primary_positive:f64,pub primary_negative:f64,pub primary_maximax:f64,
    pub residual_positive:f64,pub residual_negative:f64,pub residual_maximax:f64,
    pub positive:f64,pub negative:f64,pub maximax:f64,
}
#[derive(Clone,Copy,Default)]
struct Osc { x:f64,v:f64,positive:f64,negative:f64 }
#[derive(Clone,Copy)]
struct Model { w:f64,a:f64,d:f64,m00:f64,m01:f64,m10:f64,m11:f64,dt:f64 }
impl Model {
    fn new(f:f64,z:f64,dt:f64)->Self {
        let w=2.*PI*f;let a=z*w;let d=w*(1.-z*z).sqrt();
        let (s,c)=(d*dt).sin_cos();let e=(-a*dt).exp();
        Self{w,a,d,m00:e*(c+a/d*s),m01:e*s/d,m10:-e*w*w*s/d,m11:e*(c-a/d*s),dt}
    }
    fn advance(self,o:&mut Osc,u0:f64,u1:f64) {
        // Exact state transition for acceleration linearly interpolated over dt.
        // Particular solution for a ramp: x_p=-u/w²+2a*du/dt/w⁴, v_p=-du/dt/w².
        let w2=self.w*self.w;let slope=(u1-u0)/self.dt;
        let p0=-u0/w2+2.*self.a*slope/(w2*w2);
        let p1=-u1/w2+2.*self.a*slope/(w2*w2);
        let pv=-slope/w2;let x=o.x-p0;let v=o.v-pv;
        o.x=self.m00*x+self.m01*v+p1;
        o.v=self.m10*x+self.m11*v+pv;
        let y=self.response(*o);
        o.positive=o.positive.max(y);o.negative=o.negative.max(-y);
    }
    fn response(self,o:Osc)->f64{-self.w*self.w*o.x-2.*self.a*o.v}
    fn residual(self,o:Osc)->(f64,f64){
        // At input removal the state is continuous. The free response is
        // exp(-a*t)*(A*cos(d*t)+B*sin(d*t)). Its first extrema of each
        // polarity and t=0 bound every subsequent exponentially decaying peak.
        let a0=self.response(o);
        let slope=-self.w*self.w*o.v-2.*self.a*a0;
        let b0=(slope+self.a*a0)/self.d;
        let c=self.d*b0-self.a*a0;
        let s=-self.d*a0-self.a*b0;
        let theta=(-c).atan2(s).rem_euclid(PI);
        let mut pos=a0.max(0.);let mut neg=(-a0).max(0.);
        for k in 0..2 {
            let q=theta+k as f64*PI;
            let y=(-self.a*q/self.d).exp()*(a0*q.cos()+b0*q.sin());
            pos=pos.max(y);neg=neg.max(-y);
        }
        (pos,neg)
    }
}
pub struct ShockEngine {
    channels:usize,frequencies:Vec<f64>,models:Vec<Model>,substeps:usize,max_block:usize,
    osc:Vec<Osc>,previous:Vec<f64>,baseline:Vec<f64>,info:ShockInfo,
}
/// Grid includes fmin and successive exact 2^(1/divisions) ratios not exceeding fmax.
fn grid(lo:f64,hi:f64,div:u32)->Option<Vec<f64>>{
    if !lo.is_finite()||!hi.is_finite()||lo<=0.||hi<lo||![1,3,6,12,24].contains(&div){return None;}
    let count=((hi/lo).log2()*div as f64+1e-10).floor();
    if !count.is_finite()||count>511.{return None;}
    Some((0..=count as usize).map(|i|lo*2f64.powf(i as f64/div as f64)).collect())
}
/// # Safety
/// Writable output of cap doubles, or null with cap=0 to query required count.
#[no_mangle]
pub unsafe extern "C" fn ve_shock_grid(lo:f64,hi:f64,div:u32,out:*mut f64,cap:usize)->i32{
    let Some(v)=grid(lo,hi,div)else{return INVALID;};
    if out.is_null()&&cap==0{return v.len() as i32;}
    if out.is_null()||cap<v.len(){return INVALID;}
    std::ptr::copy_nonoverlapping(v.as_ptr(),out,v.len());v.len() as i32
}
/// # Safety
/// frequencies points to count readable aligned f64 values.
#[no_mangle]
pub unsafe extern "C" fn ve_shock_create(channels:u32,fs:f64,damping:f64,substeps:u32,max_block:u32,
    frequencies:*const f64,count:usize)->*mut ShockEngine{
    if !(1..=160).contains(&channels)||!fs.is_finite()||fs<1.||fs>1e6
        ||!damping.is_finite()||!(0.01..=0.99).contains(&damping)
        ||!(1..=16).contains(&substeps)||!(1..=65536).contains(&max_block)
        ||frequencies.is_null()||!(1..=512).contains(&count){return std::ptr::null_mut();}
    let f=std::slice::from_raw_parts(frequencies,count);
    if f.iter().any(|v|!v.is_finite()||*v<0.1||*v>fs/5.)||f.windows(2).any(|p|p[0]>=p[1]){
        return std::ptr::null_mut();
    }
    let c=channels as usize;let dt=1./(fs*substeps as f64);
    Box::into_raw(Box::new(ShockEngine{channels:c,frequencies:f.to_vec(),
        models:f.iter().map(|&v|Model::new(v,damping,dt)).collect(),substeps:substeps as usize,
        max_block:max_block as usize,osc:vec![Osc::default();c*count],previous:vec![0.;c],
        baseline:vec![0.;c],info:ShockInfo::default()}))
}
/// # Safety
/// Exclusive handle. baseline may be null with cap zero (no baseline correction).
/// Otherwise baseline has one finite calibrated offset per channel.
#[no_mangle]
pub unsafe extern "C" fn ve_shock_begin(h:*mut ShockEngine,run_id:u64,first:u64,trigger:u64,
    baseline:*const f64,cap:usize)->i32{
    let Some(e)=h.as_mut()else{return INVALID;};
    if e.info.state==1||trigger<first{return INVALID;}
    if baseline.is_null()&&cap==0{e.baseline.fill(0.);}
    else {
        if baseline.is_null()||cap!=e.channels{return INVALID;}
        let b=std::slice::from_raw_parts(baseline,cap);
        if b.iter().any(|x|!x.is_finite()||x.abs()>1e30){return INVALID;}
        e.baseline.copy_from_slice(b);
    }
    e.osc.fill(Osc::default());e.previous.fill(0.);
    e.info=ShockInfo{run_id,trigger_sample:trigger,first_sample:first,next_sample:first,
        accepted_samples:0,state:1,reserved:0};OK
}
/// # Safety
/// Exclusive live handle; aligned input contains len readable f32 values.
/// State 3 is invalidated on missing/invalid data; restart event explicitly.
#[no_mangle]
pub unsafe extern "C" fn ve_shock_push(h:*mut ShockEngine,first:u64,samples:u32,data:*const f32,len:usize)->i32{
    let Some(e)=h.as_mut()else{return INVALID;};let n=samples as usize;
    if e.info.state!=1{return INVALID;}
    if data.is_null()||n==0||n>e.max_block||len!=e.channels*n||first.checked_add(n as u64).is_none(){return INVALID;}
    if first!=e.info.next_sample{e.info.state=3;return INVALID;}
    let data=std::slice::from_raw_parts(data,len);
    if data.iter().any(|x|!x.is_finite()||x.abs()>1e30){e.info.state=3;return INVALID;}
    let fresh=e.info.accepted_samples==0;let count=e.models.len();let steps=e.substeps;
    let previous=&e.previous;let baseline=&e.baseline;let models=&e.models;
    e.osc.par_iter_mut().enumerate().for_each(|(i,o)|{
        let ch=i/count;let m=models[i%count];let row=&data[ch*n..(ch+1)*n];
        let mut prev=if fresh{row[0] as f64-baseline[ch]}else{previous[ch]};
        let start=usize::from(fresh);
        for &v in &row[start..]{
            let next=v as f64-baseline[ch];let mut u=prev;
            for j in 1..=steps{
                let end=prev+(next-prev)*j as f64/steps as f64;
                m.advance(o,u,end);u=end;
            }
            prev=next;
        }
    });
    for ch in 0..e.channels{e.previous[ch]=data[(ch+1)*n-1] as f64-e.baseline[ch];}
    e.info.next_sample=first+n as u64;e.info.accepted_samples+=n as u64;OK
}
/// # Safety
/// Exclusive handle. End input at last acquired sample and finalize free response.
#[no_mangle]
pub unsafe extern "C" fn ve_shock_finish(h:*mut ShockEngine)->i32{
    let Some(e)=h.as_mut()else{return INVALID;};
    if e.info.state!=1||e.info.accepted_samples<2||e.info.trigger_sample>=e.info.next_sample{return NOT_READY;}
    e.info.state=2;OK
}
/// # Safety
/// Serialized access; outputs valid, aligned and disjoint. cap counts ShockBin elements.
/// State 1: preliminary primary only, residual fields NaN. State 2: finalized.
#[no_mangle]
pub unsafe extern "C" fn ve_shock_read(h:*const ShockEngine,info:*mut ShockInfo,bins:*mut ShockBin,cap:usize)->i32{
    let Some(e)=h.as_ref()else{return INVALID;};
    if info.is_null()||bins.is_null()||cap<e.osc.len(){return INVALID;}
    info.write(e.info);
    if ![1,2].contains(&e.info.state)||e.info.accepted_samples<2{return NOT_READY;}
    let final_result=e.info.state==2;let count=e.frequencies.len();
    for (i,o) in e.osc.iter().enumerate(){
        let (rp,rn)=if final_result{e.models[i%count].residual(*o)}else{(f64::NAN,f64::NAN)};
        let p=if final_result{o.positive.max(rp)}else{o.positive};
        let n=if final_result{o.negative.max(rn)}else{o.negative};
        bins.add(i).write(ShockBin{primary_positive:o.positive,primary_negative:o.negative,
            primary_maximax:o.positive.max(o.negative),residual_positive:rp,residual_negative:rn,
            residual_maximax:if final_result{rp.max(rn)}else{f64::NAN},
            positive:p,negative:n,maximax:p.max(n)});
    }
    OK
}
/// # Safety
/// Exclusive handle; destroy once.
#[no_mangle]
pub unsafe extern "C" fn ve_shock_destroy(h:*mut ShockEngine){if !h.is_null(){drop(Box::from_raw(h));}}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn residual_matches_free_decay(){
        for z in [0.01,0.05,0.5,0.99]{
            let m=Model::new(100.,z,1e-6);let o=Osc{x:1e-4,v:-0.1,..Default::default()};
            let (p,n)=m.residual(o);let mut a=o;
            for _ in 0..100000{m.advance(&mut a,0.,0.);}
            assert!((p-a.positive.max(m.response(o))).abs()<1e-3);
            assert!((n-a.negative.max(-m.response(o))).abs()<1e-3);
        }
    }
    #[test]
    fn grid_octaves(){
        assert_eq!(grid(10.,80.,24).unwrap().len(),73);
        assert!(grid(0.,100.,3).is_none());assert!(grid(10.,100.,2).is_none());
    }
}
