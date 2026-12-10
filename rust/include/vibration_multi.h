#ifndef VIBRATION_MULTI_H
#define VIBRATION_MULTI_H
#include "vibration_engine.h"
#ifdef __cplusplus
extern "C" {
#endif
typedef struct MultiEngine MultiEngine;
typedef struct { VeInfo stream; uint64_t segments, window_first; uint32_t averaged,reserved; } VeMultiInfo;
/* fft_len even 200..32768, hop ceil(fft_len/10)..fft_len.
 * Window: 0 rectangular, 1 periodic Hann, 2 Blackman, 3 exponential.
 * Average: 0 successive groups of N (running within each group), 1 exponential,
 * 2 peak hold until a discontinuity. N=1 disables averaging. */
MultiEngine *ve_multi_create(uint32_t channels,double fs,uint32_t fft_len,uint32_t hop,
  uint32_t max_block,uint32_t depth,uint32_t window,uint32_t averages,uint32_t mode);
int32_t ve_multi_submit(const MultiEngine *,uint64_t first,uint32_t samples,const float *,size_t len);
/* amp/psd shape [channels][fft_len/2+1]; frequency[k]=k*fs/fft_len. */
int32_t ve_multi_read(const MultiEngine *,VeMultiInfo *,VeStatistics *,size_t stats_cap,double *amp,double *psd,size_t cap);
void ve_multi_destroy(MultiEngine *);
#ifdef __cplusplus
}
#endif
#endif
