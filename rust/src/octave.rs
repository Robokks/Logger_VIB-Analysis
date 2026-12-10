//! Frequency-domain band power integration over one-sided PSD snapshots.
//! Rectangular-bin integration, not a certified IEC filter bank.
use crate::{OK,INVALID};
use rayon::prelude::*;
#[repr(C)]
#[derive(Clone,Copy,Default,Debug)]
pub struct Band {pub lower_hz:f64,pub center_hz:f64,pub upper_hz:f64}
#[repr(C)]
#[derive(Clone,Copy,Default,Debug)]
pub struct BandValue {pub power:f64,pub rms:f64,pub effective_lower_hz:f64,pub effective_upper_hz:f64,pub coverage:f64}
fn octave_grid(lo:f64,hi:f64,div:u32,anchor:f64,base:u32)->Option<Vec<Band>> {
    if !lo.is_finite()||!hi.is_finite()||!anchor.is_finite()||lo<=0.||hi<=lo||anchor<=0.
        ||!(1..=24).contains(&div)||base>1{return None;}
    let ratio=if base==0{2f64}else{10f64.powf(0.3)};
    let logstep=ratio.ln()/div as f64;
    let low=(lo.ln()-anchor.ln())/logstep;
    let high=(hi.ln()-anchor.ln())/logstep;
    if !low.is_finite()||!high.is_finite()||low.abs()>100000.||high.abs()>100000.{return None;}
    // Include every band intersecting requested range, not just centers inside it.
    let k0=(low-0.5).floor() as i32+1;let k1=(high+0.5).ceil() as i32-1;
    if k1<k0||k1-k0>=2048{return None;}
    let mut out=Vec::new();
    for k in k0..=k1{
        let c=anchor*(logstep*k as f64).exp();
        let a=c*(-logstep/2.).exp();let b=c*(logstep/2.).exp();
        if a<hi&&b>lo{
            if !a.is_finite()||!b.is_finite()||a<=0.||b<=a{return None;}
            out.push(Band{lower_hz:a,center_hz:c,upper_hz:b});
        }
    }
    (!out.is_empty()).then_some(out)
}
/// # Safety
/// Output holds cap aligned Band values; null and cap=0 queries count.
/// base 0 exact binary ratio, base 1 decimal octave ratio 10^0.3; anchor is a center.
#[no_mangle]
pub unsafe extern "C" fn ve_octave_grid(lo:f64,hi:f64,div:u32,anchor:f64,base:u32,out:*mut Band,cap:usize)->i32{
    let Some(b)=octave_grid(lo,hi,div,anchor,base)else{return INVALID;};
    if out.is_null()&&cap==0{return b.len() as i32;}
    if out.is_null()||cap<b.len(){return INVALID;}
    std::ptr::copy_nonoverlapping(b.as_ptr(),out,b.len());b.len() as i32
}
#[derive(Clone,Copy)]
struct Weight {index:usize,factor:f64}
struct Integration {weights:Vec<Weight>,lo:f64,hi:f64,coverage:f64}
fn integration(b:Band,fs:f64,n:usize)->Integration{
    let ny=fs/2.;let df=fs/n as f64;
    let lo=b.lower_hz.clamp(0.,ny);let hi=b.upper_hz.clamp(0.,ny);
    let mut weights=Vec::new();
    if hi>lo {
        let first=((lo/df-0.5).floor().max(0.) as usize).min(n/2);
        let last=((hi/df+0.5).ceil() as usize).min(n/2);
        for k in first..=last{
            let a=((k as f64-0.5)*df).max(0.);
            let z=((k as f64+0.5)*df).min(ny);
            let overlap=(hi.min(z)-lo.max(a)).max(0.);
            if overlap>0.{
                // Endpoint bins retain their full df power for a complete band.
                // Each bin's PSD*df is spread uniformly across its clipped support.
                weights.push(Weight{index:k,factor:df*overlap/(z-a)});
            }
        }
    }
    Integration{weights,lo,hi,coverage:(hi-lo)/(b.upper_hz-b.lower_hz)}
}
/// # Safety
/// psd points to channels*(fft_len/2+1) aligned doubles, band_count bands,
/// out holds channels*band_count BandValue items; all arrays nonoverlapping.
/// PSD uses the engine's one-sided convention; invalid inputs do not write outputs.
#[no_mangle]
pub unsafe extern "C" fn ve_band_integrate(channels:u32,fs:f64,fft_len:u32,psd:*const f64,psd_len:usize,
    bands:*const Band,band_count:usize,out:*mut BandValue,cap:usize)->i32{
    let c=channels as usize;let n=fft_len as usize;let bins=n/2+1;
    if !(1..=160).contains(&c)||!fs.is_finite()||fs<1.||fs>1e6
        ||!(2..=65536).contains(&n)||n%2!=0||!(1..=2048).contains(&band_count)
        ||psd_len!=c*bins||cap<c*band_count||psd.is_null()||bands.is_null()||out.is_null(){return INVALID;}
    let data=std::slice::from_raw_parts(psd,psd_len);
    let bands=std::slice::from_raw_parts(bands,band_count);
    if data.iter().any(|&v|!v.is_finite()||v<0.||v>1e100)
        ||bands.iter().any(|b|!b.lower_hz.is_finite()||!b.center_hz.is_finite()||!b.upper_hz.is_finite()
            ||b.lower_hz<0.||b.upper_hz<=b.lower_hz||b.center_hz<b.lower_hz||b.center_hz>b.upper_hz){return INVALID;}
    // Limit pathological arbitrary overlapping requests.
    if band_count.checked_mul(bins).unwrap_or(usize::MAX)>8_000_000{return INVALID;}
    let weights:Vec<_>=bands.iter().map(|&b|integration(b,fs,n)).collect();
    let output=std::slice::from_raw_parts_mut(out,c*band_count);
    output.par_chunks_mut(band_count).zip(data.par_chunks(bins)).for_each(|(row,p)|{
        for (v,w) in row.iter_mut().zip(&weights){
            let power=w.weights.iter().map(|x|p[x.index]*x.factor).sum::<f64>();
            *v=BandValue{power,rms:power.sqrt(),effective_lower_hz:w.lo,effective_upper_hz:w.hi,coverage:w.coverage};
        }
    });
    OK
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn octave_spacing(){
        let b=octave_grid(10.,20000.,24,1000.,0).unwrap();
        for w in b.windows(2){
            assert!((w[1].center_hz/w[0].center_hz-2f64.powf(1./24.)).abs()<1e-12);
            assert!((w[0].upper_hz/w[1].lower_hz-1.).abs()<1e-12);
        }
        assert!(octave_grid(0.,100.,3,1000.,0).is_none());
    }
    #[test]
    fn full_range_conserves_bin_power(){
        let w=integration(Band{lower_hz:0.,center_hz:250.,upper_hz:500.},1000.,1000);
        assert_eq!(w.weights.len(),501);
        assert!(w.weights.iter().all(|x|x.factor==1.));
    }
}
