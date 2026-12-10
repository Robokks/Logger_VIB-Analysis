//! Calibrated waveform mathematics. Inputs are never modified.
//! Streaming calculus has explicit initial conditions; offline editing is separate.
use crate::{OK,INVALID};
use rayon::prelude::*;
use rustfft::num_complex::Complex64;
const MAX:usize=16_777_216;
#[repr(C)]
#[derive(Clone,Copy,Default)]
pub struct MathInfo{pub next_sample:u64,pub processed_samples:u64,pub gaps:u64,pub state:u32,pub reserved:u32}
#[derive(Clone,Copy,Default)]
struct History{previous:f64,integral:f64,second:f64,seen:bool}
pub struct Calculus{channels:usize,max_block:usize,dt:f64,mode:u32,history:Vec<History>,info:MathInfo}
#[no_mangle]
pub extern "C" fn ve_math_calculus_create(channels:u32,max_block:u32,fs:f64,mode:u32)->*mut Calculus{
    if !(1..=160).contains(&channels)||!(1..=65536).contains(&max_block)||!fs.is_finite()||!(1. ..=1e6).contains(&fs)||mode>2{return std::ptr::null_mut();}
    Box::into_raw(Box::new(Calculus{channels:channels as usize,max_block:max_block as usize,dt:1./fs,mode,history:vec![History::default();channels as usize],info:MathInfo::default()}))
}
/// # Safety
/// Serialized valid handle, optional aligned initial array of two doubles per channel
/// (first and second integral). NULL/0 means zero initial conditions.
#[no_mangle]
pub unsafe extern "C" fn ve_math_calculus_reset(h:*mut Calculus,first:u64,initial:*const f64,len:usize)->i32{
    let Some(e)=h.as_mut()else{return INVALID;};
    if initial.is_null()&&len==0{e.history.fill(History::default());}
    else{
        if initial.is_null()||len!=2*e.channels{return INVALID;}
        let a=std::slice::from_raw_parts(initial,len);
        if a.iter().any(|v|!v.is_finite()){return INVALID;}
        for (s,i) in e.history.iter_mut().zip(a.chunks_exact(2)){*s=History{integral:i[0],second:i[1],..Default::default()};}
    }
    e.info=MathInfo{next_sample:first,state:1,..Default::default()};OK
}
/// # Safety
/// Exclusive handle, aligned nonoverlapping input/output arrays of stated lengths.
#[no_mangle]
pub unsafe extern "C" fn ve_math_calculus_process(h:*mut Calculus,first:u64,samples:u32,input:*const f64,len:usize,out:*mut f64,cap:usize)->i32{
    let Some(e)=h.as_mut()else{return INVALID;};let n=samples as usize;
    if e.info.state!=1||input.is_null()||out.is_null()||n==0||n>e.max_block||len!=e.channels*n||cap<len||first.checked_add(n as u64).is_none(){return INVALID;}
    if first!=e.info.next_sample{e.info.gaps=e.info.gaps.saturating_add(1);e.info.state=2;return INVALID;}
    let x=std::slice::from_raw_parts(input,len);
    if x.iter().any(|v|!v.is_finite()){e.info.state=2;return INVALID;}
    let y=std::slice::from_raw_parts_mut(out,len);let dt=e.dt;let mode=e.mode;
    e.history.par_iter_mut().zip(x.par_chunks(n)).zip(y.par_chunks_mut(n)).for_each(|((s,x),y)|{
        for (&v,o) in x.iter().zip(y){
            if !s.seen{
                *o=match mode{0=>s.integral,1=>s.second,_=>0.};s.seen=true;
            }else{
                let old=s.integral;
                if mode<2{s.integral+=(s.previous+v)*0.5*dt;}
                if mode==1{s.second+=(old+s.integral)*0.5*dt;}
                *o=match mode{0=>s.integral,1=>s.second,_=>(v-s.previous)/dt};
            }
            s.previous=v;
        }
    });
    if y.iter().any(|v|!v.is_finite()){e.info.state=2;return INVALID;}
    e.info.next_sample=first+n as u64;e.info.processed_samples=e.info.processed_samples.saturating_add(n as u64);OK
}
/// # Safety
/// Valid live handle and writable info pointer.
#[no_mangle]
pub unsafe extern "C" fn ve_math_calculus_info(h:*const Calculus,out:*mut MathInfo)->i32{
    let Some(e)=h.as_ref()else{return INVALID;};if out.is_null(){return INVALID;}out.write(e.info);OK
}
/// # Safety
/// Exclusive handle; destroy once.
#[no_mangle]
pub unsafe extern "C" fn ve_math_calculus_destroy(h:*mut Calculus){if !h.is_null(){drop(Box::from_raw(h));}}

fn real_binary(a:f64,b:f64,op:u32)->f64{match op{0=>a+b,1=>a-b,2=>a*b,3=>a/b,4=>a.powf(b),_=>f64::NAN}}
fn real_unary(a:f64,op:u32)->f64{match op{
    0=>a.abs(),1=>a.sqrt(),2=>a.ln(),3=>a.log10(),4=>a.exp(),5=>a.sin(),6=>a.cos(),7=>a.tan(),
    8=>a.asin(),9=>a.acos(),10=>a.atan(),11=>a.sinh(),12=>a.cosh(),13=>a.tanh(),14=>a.asinh(),15=>a.acosh(),16=>a.atanh(),_=>f64::NAN
}}
/// # Safety
/// All buffers valid, aligned and disjoint. b_len=1 broadcasts a scalar.
#[no_mangle]
pub unsafe extern "C" fn ve_math_real_binary(op:u32,a:*const f64,b:*const f64,n:usize,b_len:usize,out:*mut f64,cap:usize)->i32{
    if op>4||a.is_null()||b.is_null()||out.is_null()||n==0||n>MAX||(b_len!=1&&b_len!=n)||cap<n{return INVALID;}
    let a=std::slice::from_raw_parts(a,n);let b=std::slice::from_raw_parts(b,b_len);
    if a.iter().chain(b).any(|v|!v.is_finite()){return INVALID;}
    let y:Vec<_>=a.par_iter().enumerate().map(|(i,&v)|real_binary(v,b[if b_len==1{0}else{i}],op)).collect();
    if y.iter().any(|v|!v.is_finite()){return INVALID;}
    std::ptr::copy_nonoverlapping(y.as_ptr(),out,n);OK
}
/// # Safety
/// Valid disjoint aligned buffers. Domain errors leave output unchanged.
#[no_mangle]
pub unsafe extern "C" fn ve_math_real_unary(op:u32,a:*const f64,n:usize,out:*mut f64,cap:usize)->i32{
    if op>16||a.is_null()||out.is_null()||n==0||n>MAX||cap<n{return INVALID;}
    let a=std::slice::from_raw_parts(a,n);
    if a.iter().any(|v|!v.is_finite()){return INVALID;}
    let y:Vec<_>=a.par_iter().map(|&v|real_unary(v,op)).collect();
    if y.iter().any(|v|!v.is_finite()){return INVALID;}
    std::ptr::copy_nonoverlapping(y.as_ptr(),out,n);OK
}
#[repr(C)]
#[derive(Clone,Copy,Default)]
pub struct Pair{pub a:f64,pub b:f64}
fn decode(p:Pair,format:u32)->Complex64{if format==0{Complex64::new(p.a,p.b)}else{Complex64::from_polar(p.a,p.b)}}
fn encode(z:Complex64,format:u32)->Pair{if format==0{Pair{a:z.re,b:z.im}}else{Pair{a:z.norm(),b:z.arg()}}}
fn valid_pair(p:Pair,format:u32)->bool{p.a.is_finite()&&p.b.is_finite()&&(format==0||p.a>=0.)}
/// # Safety
/// Inputs/outputs aligned and disjoint. Format 0 real/imag, 1 magnitude/phase rad.
/// op 0 add,1 subtract,2 multiply,3 divide. b_len=1 broadcasts.
#[no_mangle]
pub unsafe extern "C" fn ve_math_complex_binary(op:u32,af:u32,bf:u32,yf:u32,a:*const Pair,b:*const Pair,n:usize,b_len:usize,out:*mut Pair,cap:usize)->i32{
    if op>3||af>1||bf>1||yf>1||a.is_null()||b.is_null()||out.is_null()||n==0||n>MAX||(b_len!=1&&b_len!=n)||cap<n{return INVALID;}
    let a=std::slice::from_raw_parts(a,n);let b=std::slice::from_raw_parts(b,b_len);
    if a.iter().any(|&p|!valid_pair(p,af))||b.iter().any(|&p|!valid_pair(p,bf)){return INVALID;}
    let y:Vec<_>=a.par_iter().enumerate().map(|(i,&a)|{
        let x=decode(a,af);let z=decode(b[if b_len==1{0}else{i}],bf);
        encode(match op{0=>x+z,1=>x-z,2=>x*z,_=>x/z},yf)
    }).collect();
    if y.iter().any(|&p|!valid_pair(p,yf)){return INVALID;}
    std::ptr::copy_nonoverlapping(y.as_ptr(),out,n);OK
}
/// # Safety
/// Input, output disjoint. Convert rectangular/polar format (phase radians).
#[no_mangle]
pub unsafe extern "C" fn ve_math_complex_convert(from:u32,to:u32,input:*const Pair,n:usize,out:*mut Pair,cap:usize)->i32{
    if from>1||to>1||input.is_null()||out.is_null()||n==0||n>MAX||cap<n{return INVALID;}
    let x=std::slice::from_raw_parts(input,n);
    if x.iter().any(|&p|!valid_pair(p,from)){return INVALID;}
    let y:Vec<_>=x.par_iter().map(|&p|encode(decode(p,from),to)).collect();
    if y.iter().any(|&p|!valid_pair(p,to)){return INVALID;}
    std::ptr::copy_nonoverlapping(y.as_ptr(),out,n);OK
}
// Least squares in normalized x using twice-reorthogonalized modified Gram-Schmidt.
// Returned coefficients ascend in powers of (x-center)/scale, avoiding ill-scaled
// coefficients when absolute timestamps are large.
fn polyfit(x:&[f64],y:&[f64],degree:usize)->Option<(f64,f64,Vec<f64>,Vec<f64>)>{
    let n=x.len();let d=degree+1;
    if n<d||n<2||n>1_000_000||degree>8||x.iter().chain(y).any(|v|!v.is_finite()){return None;}
    let lo=x.iter().copied().fold(f64::INFINITY,f64::min);let hi=x.iter().copied().fold(f64::NEG_INFINITY,f64::max);
    let center=lo*0.5+hi*0.5;let scale=(hi-center).max(center-lo);
    if scale<=0.||!scale.is_finite(){return None;}
    let t:Vec<_>=x.iter().map(|v|(v-center)/scale).collect();
    let mut q:Vec<Vec<f64>>=Vec::with_capacity(d);let mut r=vec![vec![0.;d];d];
    let mut powers=vec![1.;n];
    for j in 0..d{
        let mut v=powers.clone();
        for _ in 0..2{
            for (i,qi) in q.iter().enumerate(){
                let dot=qi.iter().zip(&v).map(|(a,b)|a*b).sum::<f64>();r[i][j]+=dot;
                for (v,a) in v.iter_mut().zip(qi){*v-=dot*a;}
            }
        }
        let norm=v.iter().map(|z|z*z).sum::<f64>().sqrt();
        if norm<1e-12*(n as f64).sqrt()||!norm.is_finite(){return None;}
        r[j][j]=norm;v.iter_mut().for_each(|z|*z/=norm);q.push(v);
        for (p,t) in powers.iter_mut().zip(&t){*p*=t;}
    }
    let mut c:Vec<_>=q.iter().map(|v|v.iter().zip(y).map(|(a,b)|a*b).sum::<f64>()).collect();
    for i in (0..d).rev(){for j in i+1..d{c[i]-=r[i][j]*c[j];}c[i]/=r[i][i];}
    let fit:Vec<_>=t.iter().map(|&v|c.iter().rev().fold(0.,|a,b|a*v+b)).collect();
    if c.iter().chain(&fit).any(|v|!v.is_finite()){return None;}
    Some((center,scale,c,fit))
}
/// # Safety
/// All arrays and two scalar output pointers valid, aligned, disjoint.
/// coeff has degree+1 slots; fitted and residual each n slots.
#[no_mangle]
pub unsafe extern "C" fn ve_math_polyfit(x:*const f64,y:*const f64,n:usize,degree:u32,
    center:*mut f64,scale:*mut f64,coeff:*mut f64,coeff_cap:usize,fitted:*mut f64,residual:*mut f64,cap:usize)->i32{
    if x.is_null()||y.is_null()||center.is_null()||scale.is_null()||coeff.is_null()||fitted.is_null()||residual.is_null()
        ||!(2..=1_000_000).contains(&n)||degree>8||coeff_cap<degree as usize+1||cap<n{return INVALID;}
    let x=std::slice::from_raw_parts(x,n);let y=std::slice::from_raw_parts(y,n);
    let Some((a,b,c,f))=polyfit(x,y,degree as usize)else{return INVALID;};
    let res:Vec<_>=y.iter().zip(&f).map(|(a,b)|a-b).collect();
    if res.iter().any(|v|!v.is_finite()){return INVALID;}
    center.write(a);scale.write(b);std::ptr::copy_nonoverlapping(c.as_ptr(),coeff,c.len());
    std::ptr::copy_nonoverlapping(f.as_ptr(),fitted,n);std::ptr::copy_nonoverlapping(res.as_ptr(),residual,n);OK
}
/// # Safety
/// Disjoint input/output buffers. Centered moving average; truncated edge windows.
#[no_mangle]
pub unsafe extern "C" fn ve_math_smooth(input:*const f64,n:usize,width:u32,out:*mut f64,cap:usize)->i32{
    if input.is_null()||out.is_null()||n==0||n>MAX||cap<n||width==0||width%2==0||width as usize>n{return INVALID;}
    let x=std::slice::from_raw_parts(input,n);
    if x.iter().any(|v|!v.is_finite()){return INVALID;}
    let r=width as usize/2;let mut prefix=Vec::with_capacity(n+1);prefix.push(0.);
    for v in x{prefix.push(prefix.last().unwrap()+v);}
    let y:Vec<_>=(0..n).map(|i|{
        let a=i.saturating_sub(r);let b=(i+r+1).min(n);(prefix[b]-prefix[a])/(b-a) as f64
    }).collect();
    if y.iter().any(|v|!v.is_finite()){return INVALID;}
    std::ptr::copy_nonoverlapping(y.as_ptr(),out,n);OK
}
fn median(v:&mut[f64])->f64{
    v.sort_unstable_by(f64::total_cmp);let n=v.len();if n%2==1{v[n/2]}else{0.5*v[n/2-1]+0.5*v[n/2]}
}
/// # Safety
/// Disjoint valid input, output and uint8 mask; threshold absolute calibrated units.
/// Replace samples deviating from local median by more than threshold; edge windows truncated.
#[no_mangle]
pub unsafe extern "C" fn ve_math_despike(input:*const f64,n:usize,width:u32,threshold:f64,out:*mut f64,mask:*mut u8,cap:usize)->i32{
    if input.is_null()||out.is_null()||mask.is_null()||n==0||n>1_000_000||cap<n||!(3..=101).contains(&width)||width%2==0||width as usize>n
        ||!threshold.is_finite()||threshold<=0.{return INVALID;}
    let x=std::slice::from_raw_parts(input,n);
    if x.iter().any(|v|!v.is_finite()){return INVALID;}
    let r=width as usize/2;let y=std::slice::from_raw_parts_mut(out,n);let m=std::slice::from_raw_parts_mut(mask,n);
    let mut local=Vec::with_capacity(width as usize);
    for i in 0..n{
        local.clear();local.extend_from_slice(&x[i.saturating_sub(r)..(i+r+1).min(n)]);
        let v=median(&mut local);m[i]=u8::from((x[i]-v).abs()>threshold);y[i]=if m[i]==1{v}else{x[i]};
    }
    OK
}
/// # Safety
/// Input and output arrays disjoint. Replace/remove/insert a range without mutating
/// source. NULL replacement permitted only for insert_len=0. Query size via out=NULL,cap=0.
/// Returns output sample count (including zero), or negative error.
#[no_mangle]
pub unsafe extern "C" fn ve_math_splice(input:*const f64,n:usize,start:usize,remove:usize,insert:*const f64,insert_len:usize,out:*mut f64,cap:usize)->i32{
    if n>MAX||insert_len>MAX||start>n||remove>n-start||(input.is_null()&&n>0)||(insert.is_null()&&insert_len>0){return INVALID;}
    let Some(total)=(n-remove).checked_add(insert_len)else{return INVALID;};
    if total>MAX{return INVALID;}
    if out.is_null()&&cap==0{return total as i32;}
    if out.is_null()||cap<total{return INVALID;}
    let a=if n==0{&[]}else{std::slice::from_raw_parts(input,n)};
    let b=if insert_len==0{&[]}else{std::slice::from_raw_parts(insert,insert_len)};
    if a.iter().chain(b).any(|v|!v.is_finite()){return INVALID;}
    std::ptr::copy_nonoverlapping(a[..start].as_ptr(),out,start);
    std::ptr::copy_nonoverlapping(b.as_ptr(),out.add(start),insert_len);
    std::ptr::copy_nonoverlapping(a[start+remove..].as_ptr(),out.add(start+insert_len),n-start-remove);
    total as i32
}
/// # Safety
/// Nonoverlapping valid buffers. Extract/copy contiguous samples.
#[no_mangle]
pub unsafe extern "C" fn ve_math_extract(input:*const f64,n:usize,start:usize,count:usize,out:*mut f64,cap:usize)->i32{
    if input.is_null()||out.is_null()||n>MAX||start>n||count>n-start||cap<count{return INVALID;}
    std::ptr::copy_nonoverlapping(input.add(start),out,count);OK
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn polynomial_large_timestamp(){
        let x:Vec<_>=(0..100).map(|i|1e9+i as f64).collect();
        let y:Vec<_>=(0..100).map(|i|3.+2.*i as f64+0.1*(i as f64).powi(2)).collect();
        let (_,_,_,f)=polyfit(&x,&y,2).unwrap();
        assert!(f.iter().zip(&y).all(|(a,b)|(a-b).abs()<1e-8));
    }
    #[test]fn singular_fit_rejected(){assert!(polyfit(&[1.,1.,2.,2.],&[1.,2.,3.,4.],2).is_none());}
}
