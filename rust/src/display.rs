//! Plot-ready data reduction and bounded spectral history. Raw data is immutable.
use crate::{OK,INVALID,NOT_READY};
use rayon::prelude::*;
use std::collections::VecDeque;
#[repr(C)]
#[derive(Clone,Copy,Default,Debug)]
pub struct EnvelopeBin{
    pub first_sample:u64,pub end_sample_exclusive:u64,pub min_sample:u64,pub max_sample:u64,
    pub minimum:f64,pub maximum:f64,pub first:f64,pub last:f64,pub rms:f64,
}
/// # Safety
/// Aligned nonoverlapping arrays, channel-major input and output.
#[no_mangle]
pub unsafe extern "C" fn ve_display_envelope(channels:u32,samples:u32,first:u64,buckets:u32,input:*const f32,len:usize,out:*mut EnvelopeBin,cap:usize)->i32{
    let c=channels as usize;let n=samples as usize;let b=buckets as usize;
    if !(1..=160).contains(&c)||!(1..=1_000_000).contains(&n)||b==0||b>n||b>16384
        ||c.checked_mul(n).map_or(true,|v|v!=len||v>16_777_216)||cap<c*b
        ||first.checked_add(n as u64).is_none()||input.is_null()||out.is_null(){return INVALID;}
    let x=std::slice::from_raw_parts(input,len);
    if x.iter().any(|v|!v.is_finite()){return INVALID;}
    let y=std::slice::from_raw_parts_mut(out,c*b);
    y.par_chunks_mut(b).zip(x.par_chunks(n)).for_each(|(row,src)|{
        for (i,v) in row.iter_mut().enumerate(){
            let a=(i as u64*n as u64/b as u64) as usize;
            let z=((i+1) as u64*n as u64/b as u64) as usize;
            let mut mn=a;let mut mx=a;let mut sum=0.;
            for j in a..z{if src[j]<src[mn]{mn=j;}if src[j]>src[mx]{mx=j;}sum+=(src[j] as f64).powi(2);}
            *v=EnvelopeBin{first_sample:first+a as u64,end_sample_exclusive:first+z as u64,min_sample:first+mn as u64,max_sample:first+mx as u64,
                minimum:src[mn] as f64,maximum:src[mx] as f64,first:src[a] as f64,last:src[z-1] as f64,rms:(sum/(z-a) as f64).sqrt()};
        }
    });OK
}
#[repr(C)]
#[derive(Clone,Copy,Default,Debug)]
pub struct Peak{pub bin:u64,pub frequency_hz:f64,pub amplitude:f64,pub interpolated_hz:f64,pub interpolated_amplitude:f64}
fn peak(x:&[f64],k:usize,df:f64,interpolate:bool)->Peak{
    let mut d=0.;let mut a=x[k];
    if interpolate&&k>0&&k+1<x.len(){
        let l=x[k-1];let m=x[k];let r=x[k+1];let den=l-2.*m+r;
        if den<0.&&m>=l&&m>=r{
            d=(0.5*(l-r)/den).clamp(-0.5,0.5);
            a=m-0.25*(l-r)*d;
            if !a.is_finite(){a=m;d=0.;}
        }
    }
    Peak{bin:k as u64,frequency_hz:k as f64*df,amplitude:x[k],interpolated_hz:(k as f64+d)*df,interpolated_amplitude:a}
}
fn peaks(x:&[f64],df:f64,lo:f64,hi:f64,threshold:f64,distance:usize,max_peaks:usize,interpolate:bool)->Vec<Peak>{
    // Plateaus: report the middle bin (lower of the two central bins).
    let mut candidates=Vec::new();let mut k=0;
    while k<x.len(){
        let mut end=k;while end+1<x.len()&&x[end+1]==x[k]{end+=1;}
        let mid=k+(end-k)/2;let f=mid as f64*df;
        if (k>0||end+1<x.len())&&(k==0||x[k]>x[k-1])&&(end+1==x.len()||x[end]>x[end+1])&&f>=lo&&f<=hi&&x[k]>=threshold{candidates.push(mid);}
        k=end+1;
    }
    candidates.sort_unstable_by(|&a,&b|x[b].total_cmp(&x[a]).then(a.cmp(&b)));
    let mut selected:Vec<usize>=Vec::new();
    for k in candidates{
        if selected.iter().all(|&i|i.abs_diff(k)>=distance){
            selected.push(k);if selected.len()==max_peaks{break;}
        }
    }
    selected.into_iter().map(|k|peak(x,k,df,interpolate)).collect()
}
/// # Safety
/// Aligned disjoint arrays. Return number of peaks, or negative error.
/// Descending amplitude; tie by lower bin. Frequency bounds inclusive.
#[no_mangle]
pub unsafe extern "C" fn ve_display_peaks(input:*const f64,n:usize,df:f64,lo:f64,hi:f64,threshold:f64,min_distance:u32,max_peaks:u32,interpolate:u32,out:*mut Peak,cap:usize)->i32{
    if input.is_null()||out.is_null()||!(2..=65536).contains(&n)||!df.is_finite()||df<=0.||df>1e6||!lo.is_finite()||!hi.is_finite()||lo<0.||hi<lo
        ||!threshold.is_finite()||min_distance==0||!(1..=4096).contains(&max_peaks)||cap<max_peaks as usize||interpolate>1{return INVALID;}
    let x=std::slice::from_raw_parts(input,n);
    if x.iter().any(|v|!v.is_finite()||v.abs()>1e100){return INVALID;}
    let p=peaks(x,df,lo,hi,threshold,min_distance as usize,max_peaks as usize,interpolate==1);
    std::ptr::copy_nonoverlapping(p.as_ptr(),out,p.len());p.len() as i32
}
/// # Safety
/// Valid aligned spectrum and output. Snap cursor to nearest bin.
#[no_mangle]
pub unsafe extern "C" fn ve_display_cursor(input:*const f64,n:usize,df:f64,hz:f64,out:*mut Peak)->i32{
    if input.is_null()||out.is_null()||!(2..=65536).contains(&n)||!df.is_finite()||df<=0.||df>1e6||!hz.is_finite()||hz<0.||hz>(n-1) as f64*df{return INVALID;}
    let x=std::slice::from_raw_parts(input,n);let k=(hz/df).round() as usize;
    if !x[k].is_finite(){return INVALID;}
    out.write(peak(x,k,df,false));OK
}
#[repr(C)]
#[derive(Clone,Copy,Default,Debug)]
pub struct WaterfallMeta{pub run_id:u64,pub revision:u64,pub window_first:u64,pub timestamp_ns:i64}
#[repr(C)]
#[derive(Clone,Copy,Default,Debug)]
pub struct WaterfallInfo{pub stored:u64,pub evicted:u64,pub resets:u64,pub rejected:u64}
struct Frame{meta:WaterfallMeta,values:Vec<f64>}
pub struct Waterfall{bins:usize,depth:usize,frames:VecDeque<Frame>,info:WaterfallInfo}
#[no_mangle]
pub extern "C" fn ve_waterfall_create(bins:u32,depth:u32)->*mut Waterfall{
    let b=bins as usize;let d=depth as usize;
    if !(2..=65536).contains(&b)||!(1..=10000).contains(&d)||b.checked_mul(d).map_or(true,|v|v>8_388_608){return std::ptr::null_mut();}
    Box::into_raw(Box::new(Waterfall{bins:b,depth:d,frames:VecDeque::new(),info:WaterfallInfo::default()}))
}
/// # Safety
/// Exclusive handle; aligned spectrum and metadata. Same run/revision must
/// have strictly increasing sample indexes; changes clear old history.
#[no_mangle]
pub unsafe extern "C" fn ve_waterfall_push(h:*mut Waterfall,meta:*const WaterfallMeta,input:*const f64,len:usize)->i32{
    let Some(e)=h.as_mut()else{return INVALID;};
    if meta.is_null()||input.is_null()||len!=e.bins{return INVALID;}
    let m=*meta;let x=std::slice::from_raw_parts(input,len);
    if x.iter().any(|v|!v.is_finite()){e.info.rejected=e.info.rejected.saturating_add(1);return INVALID;}
    if let Some(last)=e.frames.back(){
        if m.run_id!=last.meta.run_id||m.revision!=last.meta.revision{
            e.frames.clear();e.info.resets=e.info.resets.saturating_add(1);
        }else if m.window_first<=last.meta.window_first{
            e.info.rejected=e.info.rejected.saturating_add(1);return INVALID;
        }
    }
    if e.frames.len()==e.depth{e.frames.pop_front();e.info.evicted=e.info.evicted.saturating_add(1);}
    e.frames.push_back(Frame{meta:m,values:x.to_vec()});e.info.stored=e.frames.len() as u64;OK
}
/// # Safety
/// Valid serialized handle and disjoint aligned outputs. Return number of frames.
/// NULL outputs with both caps zero queries frame count. Oldest first.
#[no_mangle]
pub unsafe extern "C" fn ve_waterfall_read(h:*const Waterfall,info:*mut WaterfallInfo,meta:*mut WaterfallMeta,meta_cap:usize,out:*mut f64,cap:usize)->i32{
    let Some(e)=h.as_ref()else{return INVALID;};if info.is_null(){return INVALID;}
    let n=e.frames.len();info.write(e.info);
    if meta.is_null()&&out.is_null()&&meta_cap==0&&cap==0{return n as i32;}
    if n==0{return NOT_READY;}
    if meta.is_null()||out.is_null()||meta_cap<n||cap<n*e.bins{return INVALID;}
    for (i,f) in e.frames.iter().enumerate(){meta.add(i).write(f.meta);std::ptr::copy_nonoverlapping(f.values.as_ptr(),out.add(i*e.bins),e.bins);}
    n as i32
}
/// # Safety
/// Exclusive handle; destroy once.
#[no_mangle]
pub unsafe extern "C" fn ve_waterfall_destroy(h:*mut Waterfall){if !h.is_null(){drop(Box::from_raw(h));}}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn plateau_and_spacing(){let p=peaks(&[0.,5.,5.,0.,6.,0.],1.,0.,5.,1.,3,5,false);assert_eq!(p.iter().map(|p|p.bin).collect::<Vec<_>>(),vec![4,1]);}
    #[test]fn interpolated_vertex(){let x:Vec<_>=(0..9).map(|i|10.-(i as f64-4.2).powi(2)).collect();let p=peak(&x,4,10.,true);assert!((p.interpolated_hz-42.).abs()<1e-10);assert!((p.interpolated_amplitude-10.).abs()<1e-10);}
}
