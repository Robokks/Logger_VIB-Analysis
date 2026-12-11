#ifndef VIBRATION_MULTI_H
#define VIBRATION_MULTI_H
#include "vibration_engine.h"
#ifdef __cplusplus
extern "C" {
#endif
typedef struct MultiEngine MultiEngine;
typedef struct { VeInfo stream; uint64_t segments, window_first; uint32_t averaged,reserved; } VeMultiInfo;
/* fft_len even 200..32768, hop ceil(fft_len/10)..fft_len.
 * Window: 0 rectangular, 1 periodic Hann, 2 Blackman, 3 exponential, 4 Kaiser beta=8.6.
 * Average: 0 successive groups of N (running within each group), 1 exponential,
 * 2 peak hold until a discontinuity. N=1 disables averaging. */
MultiEngine *ve_multi_create(uint32_t channels,double fs,uint32_t fft_len,uint32_t hop,
  uint32_t max_block,uint32_t depth,uint32_t window,uint32_t averages,uint32_t mode);
int32_t ve_multi_submit(const MultiEngine *,uint64_t first,uint32_t samples,const float *,size_t len);
/* amp/psd shape [channels][fft_len/2+1]; frequency[k]=k*fs/fft_len. */
int32_t ve_multi_info(const MultiEngine *,VeMultiInfo *);
int32_t ve_multi_read(const MultiEngine *,VeMultiInfo *,VeStatistics *,size_t stats_cap,double *amp,double *psd,size_t cap);
void ve_multi_destroy(MultiEngine *);

/* Reference-channel cross analysis: uses same handle, submit and destroy as multi.
 * Mode 0 linear or 1 exponential; peak hold is not a valid cross-spectral average.
 * Cross density is conj(Xref)*Y; H1=Gxy/Gxx, H2=Gyy/conj(Gxy).
 * Undefined ratios are NaN. Correlations are circular, lag 0 at index 0.
 * Window code 4: periodic Kaiser beta=8.6. */
typedef struct { double csd_re,csd_im,h1_re,h1_im,h2_re,h2_im,coherence,phase_rad,spectrum_re,spectrum_im; } VeCrossBin;
MultiEngine *ve_cross_create(uint32_t channels,double fs,uint32_t n,uint32_t hop,uint32_t max_block,uint32_t depth,uint32_t window,uint32_t averages,uint32_t mode,uint32_t reference);
int32_t ve_cross_read(const MultiEngine *,VeMultiInfo *,VeCrossBin *,size_t,double *,double *,size_t);

#ifdef __cplusplus
}
#endif
#endif
