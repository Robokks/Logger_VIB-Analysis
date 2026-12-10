//! Windowed swept-sine tracking. Call from a dedicated analysis worker.
//! The controller supplies synchronized channel-major blocks; no hardware timing here.
use crate::{OK,INVALID,NOT_READY};
use rayon::prelude::*;
use std::f64::consts::PI;
#[repr(C)]
#[derive(Clone,Copy,Default)]
pub struct SineInfo {
    pub run_id:u64,pub first_sample:u64,pub next_sample:u64,pub gaps:u64,
    pub center_sample:f64,pub frequency_hz:f64,pub sweep_hz_per_s:f64,pub bandwidth_hz:f64,
    pub valid:u32,pub reserved:u32,
}
#[repr(C)]
#[derive(Clone,Copy,Default)]
pub struct SineRow {
    pub fundamental_peak:f64,pub fundamental_rms:f64,pub broadband_rms:f64,
    pub phase_rad:f64,pub transmissibility:f64,pub dc:f64,
}
pub struct SineEngine {
    channels:usize,reference:usize,fs:f64,n:usize,max_block:usize,band:f64,mode:u32,
    fmin:f64,fmax:f64,min_ref:f64,rows:Vec<Vec<f32>>,expected:Option<u64>,info:SineInfo,
    result:Vec<SineRow>,
}
fn solve(mut a:[[f64;3];3],mut b:[f64;3])->Option<[f64;3]> {
    for k in 0..3 {
        let p=(k..3).max_by(|&i,&j|a[i][k].abs().total_cmp(&a[j][k].abs()))?;
        if a[p][k].abs()<1e-12{return None;}
        a.swap(k,p);b.swap(k,p);
        let d=a[k][k];for j in k..3{a[k][j]/=d;}b[k]/=d;
        for i in 0..3{if i!=k{let q=a[i][k];for j in k..3{a[i][j]-=q*a[k][j];}b[i]-=q*b[k];}}
    }
    b.iter().all(|v|v.is_finite()).then_some(b)
}
fn fit<I:Iterator<Item=([f64;3],f64,f64)>>(rows:I)->Option<[f64;3]> {
    let mut a=[[0.;3];3];let mut b=[0.;3];
    for (v,y,w) in rows{for i in 0..3{b[i]+=w*v[i]*y;for j in 0..3{a[i][j]+=w*v[i]*v[j];}}}
    solve(a,b)
}
fn wrap(x:f64)->f64{(x+PI).rem_euclid(2.*PI)-PI}
impl SineEngine {
    fn analyze(&mut self)->i32{
        self.info.valid=0;
        if self.rows[0].len()!=self.n{return NOT_READY;}
        let n=self.n;let r=&self.rows[self.reference];
        let center=(n-1) as f64/2.;let duration=(n-1) as f64/self.fs;
        let mean=r.iter().map(|&x|x as f64).sum::<f64>()/n as f64;
        let rms=(r.iter().map(|&x|(x as f64-mean).powi(2)).sum::<f64>()/n as f64).sqrt();
        if rms<self.min_ref{return NOT_READY;}
        let mut crossings=Vec::new();
        for i in 1..n {
            let a=r[i-1] as f64-mean;let b=r[i] as f64-mean;
            if a<=0. && b>0. {crossings.push((i-1) as f64-a/(b-a));}
        }
        if crossings.len()<3{return NOT_READY;}
        for p in crossings.windows(2){
            let hz=self.fs/(p[1]-p[0]);if hz<self.fmin*0.95||hz>self.fmax*1.05{return NOT_READY;}
        }
        let Some(q)=fit(crossings.iter().enumerate().map(|(i,&x)|{
            let t=(x-center)/(n-1) as f64;([1.,t,t*t],i as f64*2.*PI,1.)
        }))else{return NOT_READY;};
        if crossings.iter().enumerate().any(|(i,&x)|{
            let t=(x-center)/(n-1) as f64;
            (q[0]+q[1]*t+q[2]*t*t-i as f64*2.*PI).abs()>0.35
        }){return NOT_READY;}
        let freq=q[1]/(2.*PI*duration);
        if freq<self.fmin||freq>self.fmax{return NOT_READY;}
        let bw=if self.mode==0{self.band}else{freq*self.band/100.};
        if bw<=0.||bw>=freq||bw>=self.fs/2.{return NOT_READY;}
        // Gaussian demodulation: nominal full -3 dB amplitude bandwidth bw.
        // Finite rolling-window truncation modifies the exact response.
        let sigma=2.*2f64.ln().sqrt()/(2.*PI*bw);
        let basis:Vec<_>=(0..n).map(|i|{
            let u=(i as f64-center)/(n-1) as f64;
            let t=u*duration;
            let (s,c)=(q[0]+q[1]*u+q[2]*u*u).sin_cos();
            ([s,c,1.],(-0.5*(t/sigma).powi(2)).exp())
        }).collect();
        let fitted:Vec<_>=self.rows.par_iter().map(|row|{
            fit(row.iter().zip(&basis).map(|(&y,&(v,w))|(v,y as f64,w)))
        }).collect();
        let Some(ref_fit)=fitted[self.reference]else{return NOT_READY;};
        let ref_amp=ref_fit[0].hypot(ref_fit[1]);
        if ref_amp<self.min_ref||fitted.iter().any(Option::is_none){return NOT_READY;}
        let ref_phase=ref_fit[1].atan2(ref_fit[0]);
        self.result=self.rows.iter().zip(fitted).map(|(r,co)|{
            let co=co.unwrap();let amp=co[0].hypot(co[1]);
            SineRow{fundamental_peak:amp,fundamental_rms:amp/2f64.sqrt(),
                broadband_rms:(r.iter().map(|&x|(x as f64).powi(2)).sum::<f64>()/n as f64).sqrt(),
                phase_rad:if amp>1e-12{wrap(co[1].atan2(co[0])-ref_phase)}else{f64::NAN},
                transmissibility:amp/ref_amp,dc:co[2]}
        }).collect();
        self.info.center_sample=self.info.first_sample as f64+center;
        self.info.frequency_hz=freq;self.info.sweep_hz_per_s=q[2]/(PI*duration*duration);
        self.info.bandwidth_hz=bw;self.info.valid=1;OK
    }
}
#[no_mangle]
pub extern "C" fn ve_sine_create(channels:u32,reference:u32,fs:f64,n:u32,max_block:u32,
    fmin:f64,fmax:f64,band:f64,mode:u32,min_ref:f64)->*mut SineEngine{
    if !(1..=160).contains(&channels)||reference>=channels||!(64..=262144).contains(&n)
        ||!(1..=65536).contains(&max_block)||!fs.is_finite()||fs<=0.||fs>1e6
        ||!fmin.is_finite()||!fmax.is_finite()||fmin<=0.||fmax<=fmin||fmax>=fs/4.
        ||!band.is_finite()||band<=0.||mode>1||!min_ref.is_finite()||min_ref<=0.
        ||(mode==1&&band>=100.)||(mode==0&&band>=fmin)
        ||u64::from(channels)*(u64::from(n)+u64::from(max_block))*4>256*1024*1024
    {return std::ptr::null_mut();}
    let c=channels as usize;
    Box::into_raw(Box::new(SineEngine{channels:c,reference:reference as usize,fs,n:n as usize,
        max_block:max_block as usize,band,mode,fmin,fmax,min_ref,
        rows:(0..c).map(|_|Vec::with_capacity(n as usize)).collect(),expected:None,
        info:SineInfo::default(),result:vec![SineRow::default();c]}))
}
/// # Safety
/// Unique live handle; no concurrent calls. Caller supplies a valid input array.
#[no_mangle]
pub unsafe extern "C" fn ve_sine_push(h:*mut SineEngine,run_id:u64,first:u64,samples:u32,data:*const f32,len:usize)->i32{
    let Some(e)=h.as_mut()else{return INVALID;};let m=samples as usize;
    if data.is_null()||m==0||m>e.max_block||len!=e.channels*m||first.checked_add(m as u64).is_none(){return INVALID;}
    let x=std::slice::from_raw_parts(data,len);
    if x.iter().any(|v|!v.is_finite()) {e.info.valid=0;return INVALID;}
    if e.expected.is_some()&&run_id==e.info.run_id&&first<e.expected.unwrap(){return INVALID;}
    if e.expected!=Some(first)||run_id!=e.info.run_id{
        if e.expected.is_some(){e.info.gaps=e.info.gaps.saturating_add(1);}
        for r in &mut e.rows{r.clear();}
    }
    e.info.run_id=run_id;e.expected=Some(first+m as u64);
    for (r,chunk) in e.rows.iter_mut().zip(x.chunks_exact(m)){
        if m>=e.n{r.clear();r.extend_from_slice(&chunk[m-e.n..]);}
        else {let remove=(r.len()+m).saturating_sub(e.n);r.drain(..remove);r.extend_from_slice(chunk);}
    }
    e.info.next_sample=first+m as u64;e.info.first_sample=e.info.next_sample-e.rows[0].len() as u64;
    e.analyze()
}
/// # Safety
/// Live handle and valid disjoint output arrays. Read even on NOT_READY for info.valid.
#[no_mangle]
pub unsafe extern "C" fn ve_sine_read(h:*const SineEngine,info:*mut SineInfo,rows:*mut SineRow,cap:usize)->i32{
    let Some(e)=h.as_ref()else{return INVALID;};
    if info.is_null()||rows.is_null()||cap<e.channels{return INVALID;}
    info.write(e.info);
    if e.info.valid==0{return NOT_READY;}
    std::ptr::copy_nonoverlapping(e.result.as_ptr(),rows,e.channels);OK
}
/// # Safety
/// Exclusive handle; destroy once.
#[no_mangle]
pub unsafe extern "C" fn ve_sine_destroy(h:*mut SineEngine){if !h.is_null(){drop(Box::from_raw(h));}}
