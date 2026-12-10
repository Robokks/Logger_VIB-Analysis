//! Streaming causal Butterworth and magnitude-normalized Bessel IIR filters.
//! Bilinear transform with prewarping; second-order sections, float64 state.
use crate::{OK,INVALID};
use rayon::prelude::*;
use rustfft::num_complex::Complex64 as Z;
use std::f64::consts::PI;
#[repr(C)]
#[derive(Clone,Copy,Default,Debug)]
pub struct Sos {pub b0:f64,pub b1:f64,pub b2:f64,pub a1:f64,pub a2:f64}
#[derive(Clone,Copy,Default)]
struct State {z1:f64,z2:f64}
#[repr(C)]
#[derive(Clone,Copy,Default)]
pub struct FilterInfo {pub next_sample:u64,pub processed_samples:u64,pub gaps:u64,pub state:u32,pub reserved:u32}
pub struct FilterEngine {channels:usize,max_block:usize,sos:Vec<Sos>,states:Vec<State>,info:FilterInfo}
fn prototype(family:u32,n:usize)->Option<Vec<Z>>{
    if !(1..=12).contains(&n)||family>1{return None;}
    if family==0{
        return Some((0..n).map(|k|Z::from_polar(1.,PI*(2*k+n+1) as f64/(2*n) as f64)).collect());
    }
    // Numerical roots of reverse Bessel polynomials, normalized to unit
    // -3 dB magnitude frequency. Generated with scipy.signal.besselap(norm="mag").
    let upper:&[(f64,f64)]=match n{
        1=>&[(-1.,0.)],
        2=>&[(-1.1016013305921608,0.63600982475703405)],
        3=>&[(-1.0474091610089349,0.99926443628063688),(-1.3226757999104441,0.)],
        4=>&[(-0.99520876435027195,1.2571057394546641),(-1.3700678305514422,0.41024971749375155)],
        5=>&[(-0.95767654856268147,1.4711243207303943),(-1.3808773258604392,0.71790958762676804),(-1.5023162714474785,0.)],
        6=>&[(-0.93065652294685908,1.6618632689425918),(-1.3818580975965642,0.97147189071157158),(-1.5714904036160318,0.32089637422262396)],
        7=>&[(-0.90986778062347051,1.8364513530363944),(-1.3789032167954749,1.1915667778006531),(-1.6120387662261257,0.58924450693147201),(-1.6843681792731817,0.)],
        8=>&[(-0.89286971884713751,1.9983258436413065),(-1.3738412176373769,1.3883565758775629),(-1.6369394181268888,0.82279562513969984),(-1.757408400401653,0.2728675751022327)],
        9=>&[(-0.87839927616095481,2.1498005243133265),(-1.367588309792908,1.5677337122372721),(-1.6523964845788381,1.0313895669844126),(-1.8071705349621046,0.51238373057490494),(-1.8566005012280069,0.)],
        10=>&[(-0.86575690170837494,2.2926048309824743),(-1.3606922783845439,1.7335057426614757),(-1.6618102413621516,1.2211002185791606),(-1.842196244524833,0.72725759775747745),(-1.9276196913722756,0.24162347097153306)],
        11=>&[(-0.85451258135235175,2.428059466915061),(-1.3534866773881011,1.8882968447597215),(-1.6671936422452998,1.3959629036464678),(-1.8673612388872058,0.92311558295185991),(-1.9801606453037588,0.45959874382661475),(-2.0167014734500293,0.)],
        12=>&[(-0.84437887285039648,2.5571889692029117),(-1.3461746802905119,2.0339985082784882),(-1.6698035888528284,1.5588027008411649),(-1.8856496197318504,1.1038148812152306),(-2.0199459330751228,0.65899650071722127),(-2.0846445069315775,0.21916153518975698)],
        _=>return None
    };
    let mut p=Vec::new();for &(r,i) in upper{p.push(Z::new(r,i));if i!=0.{p.push(Z::new(r,-i));}}
    Some(p)
}
fn pair_poles(mut poles:Vec<Z>)->Option<Vec<Vec<Z>>>{
    let mut real=Vec::new();let mut pairs=Vec::new();
    while let Some(p)=poles.pop(){
        if p.im.abs()<1e-11{real.push(Z::new(p.re,0.));continue;}
        let (j,d)=poles.iter().enumerate().map(|(j,q)|(j,(*q-p.conj()).norm())).min_by(|a,b|a.1.total_cmp(&b.1))?;
        if d>1e-8{return None;}
        let q=poles.swap_remove(j);let a=(p+q.conj())*0.5;
        pairs.push(vec![a,a.conj()]);
    }
    real.sort_by(|a,b|a.re.total_cmp(&b.re));
    while real.len()>=2{let a=real.pop()?;let b=real.pop()?;pairs.push(vec![a,b]);}
    if let Some(a)=real.pop(){pairs.push(vec![a]);}
    pairs.sort_by(|a,b|a.iter().map(|p|p.norm()).fold(0.,f64::max).total_cmp(&b.iter().map(|p|p.norm()).fold(0.,f64::max)));
    Some(pairs)
}
fn poly(r:&[Z])->(f64,f64){
    if r.len()==1{(-r[0].re,0.)}else{(-(r[0]+r[1]).re,(r[0]*r[1]).re)}
}
fn design(family:u32,kind:u32,order:u32,fs:f64,low:f64,high:f64)->Option<Vec<Sos>>{
    if kind>3||!fs.is_finite()||!(1. ..=1e6).contains(&fs)||!low.is_finite()||low<fs*1e-6||low>=fs*(0.5-1e-6)
        ||(kind>=2&&(!high.is_finite()||high>=fs*(0.5-1e-6)||high-low<fs*1e-6)){return None;}
    let p=prototype(family,order as usize)?;
    // Prewarped frequencies scaled by 2*fs; bilinear z=(1+s)/(1-s).
    let a=(PI*low/fs).tan();let b=if kind>=2{(PI*high/fs).tan()}else{0.};
    let center=(a*b).sqrt();let bw=b-a;
    let mut poles=Vec::new();
    for q in p{
        let mut analog=Vec::new();
        match kind{
            0=>analog.push(q*a),1=>analog.push(a/q),
            _=>{
                let v=if kind==2{q*bw*0.5}else{bw/(q*2.)};
                let d=(v*v-Z::new(center*center,0.)).sqrt();
                analog.extend([v+d,v-d]);
            }
        }
        for s in analog{
            let z=(1.+s)/(1.-s);
            if !z.re.is_finite()||!z.im.is_finite()||z.norm()>=1.{return None;}
            poles.push(z);
        }
    }
    let zstop=(1.+Z::new(0.,center))/(1.-Z::new(0.,center));
    let eval=match kind{0|3=>Z::new(1.,0.),1=>Z::new(-1.,0.),_=>Z::from_polar(1.,-2.*center.atan())};
    let mut sos=Vec::new();
    for pp in pair_poles(poles)?{
        let zero=match kind{
            0=>vec![Z::new(-1.,0.);pp.len()],
            1=>vec![Z::new(1.,0.);pp.len()],
            2=>vec![Z::new(1.,0.),Z::new(-1.,0.)],
            _=>vec![zstop,zstop.conj()]
        };
        if zero.len()!=pp.len(){return None;}
        let (a1,a2)=poly(&pp);let (b1,b2)=poly(&zero);
        let den=1.+eval*a1+eval*eval*a2;
        let num=1.+eval*b1+eval*eval*b2;
        let gain=den.norm()/num.norm();
        if !gain.is_finite()||gain<=0.{return None;}
        sos.push(Sos{b0:gain,b1:b1*gain,b2:b2*gain,a1,a2});
    }
    Some(sos)
}
/// # Safety
/// out holds cap aligned Sos items, or NULL/cap=0 queries required count.
#[no_mangle]
pub unsafe extern "C" fn ve_filter_design(family:u32,kind:u32,order:u32,fs:f64,low:f64,high:f64,out:*mut Sos,cap:usize)->i32{
    let Some(s)=design(family,kind,order,fs,low,high)else{return INVALID;};
    if out.is_null()&&cap==0{return s.len() as i32;}
    if out.is_null()||cap<s.len(){return INVALID;}
    std::ptr::copy_nonoverlapping(s.as_ptr(),out,s.len());s.len() as i32
}
#[no_mangle]
pub extern "C" fn ve_filter_create(channels:u32,max_block:u32,family:u32,kind:u32,order:u32,fs:f64,low:f64,high:f64)->*mut FilterEngine{
    if !(1..=160).contains(&channels)||!(1..=65536).contains(&max_block){return std::ptr::null_mut();}
    let Some(sos)=design(family,kind,order,fs,low,high)else{return std::ptr::null_mut();};
    let c=channels as usize;let count=c*sos.len();
    Box::into_raw(Box::new(FilterEngine{channels:c,max_block:max_block as usize,sos,states:vec![State::default();count],info:FilterInfo::default()}))
}
/// # Safety
/// Live exclusive handle. Explicit reset initializes zero state at the next sample.
#[no_mangle]
pub unsafe extern "C" fn ve_filter_reset(h:*mut FilterEngine,first:u64)->i32{
    let Some(e)=h.as_mut()else{return INVALID;};e.states.fill(State::default());
    e.info=FilterInfo{next_sample:first,state:1,..Default::default()};OK
}
/// # Safety
/// Serialized handle, valid aligned input f32 and output f64, nonoverlapping.
/// State 0 idle, 1 ready, 2 invalidated by gap or corrupt input. Reset to recover.
#[no_mangle]
pub unsafe extern "C" fn ve_filter_process(h:*mut FilterEngine,first:u64,samples:u32,input:*const f32,len:usize,out:*mut f64,cap:usize)->i32{
    let Some(e)=h.as_mut()else{return INVALID;};let n=samples as usize;
    if e.info.state!=1||input.is_null()||out.is_null()||n==0||n>e.max_block||len!=e.channels*n||cap<len||first.checked_add(n as u64).is_none(){return INVALID;}
    if first!=e.info.next_sample{e.info.gaps=e.info.gaps.saturating_add(1);e.info.state=2;return INVALID;}
    let x=std::slice::from_raw_parts(input,len);
    if x.iter().any(|v|!v.is_finite()){e.info.state=2;return INVALID;}
    let y=std::slice::from_raw_parts_mut(out,len);let count=e.sos.len();let sos=&e.sos;
    e.states.par_chunks_mut(count).zip(x.par_chunks(n)).zip(y.par_chunks_mut(n)).for_each(|((states,row),dest)|{
        for (&sample,out) in row.iter().zip(dest){
            let mut v=sample as f64;
            for (s,c) in states.iter_mut().zip(sos){
                let y=c.b0*v+s.z1;
                s.z1=c.b1*v-c.a1*y+s.z2;s.z2=c.b2*v-c.a2*y;v=y;
            }
            *out=v;
        }
    });
    if y.iter().any(|v|!v.is_finite()){e.info.state=2;return INVALID;}
    e.info.next_sample=first+n as u64;e.info.processed_samples=e.info.processed_samples.saturating_add(n as u64);OK
}
/// # Safety
/// Valid live handle and writable info pointer.
#[no_mangle]
pub unsafe extern "C" fn ve_filter_info(h:*const FilterEngine,out:*mut FilterInfo)->i32{
    let Some(e)=h.as_ref()else{return INVALID;};if out.is_null(){return INVALID;}out.write(e.info);OK
}
/// # Safety
/// Exclusive handle; destroy once.
#[no_mangle]
pub unsafe extern "C" fn ve_filter_destroy(h:*mut FilterEngine){if !h.is_null(){drop(Box::from_raw(h));}}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn all_orders_and_kinds(){
        for f in 0..=1{for k in 0..=3{for n in 1..=12{
            let s=design(f,k,n,102400.,1000.,4000.).unwrap();
            assert_eq!(s.len(),if k>=2{n as usize}else{(n as usize).div_ceil(2)});
        }}}
    }
    #[test]
    fn rejects_invalid_edges(){
        assert!(design(0,0,0,102400.,1000.,0.).is_none());
        assert!(design(0,2,4,102400.,1000.,999.).is_none());
        assert!(design(1,1,4,102400.,51200.,0.).is_none());
    }
}
