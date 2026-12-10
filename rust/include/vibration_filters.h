#ifndef VIBRATION_FILTERS_H
#define VIBRATION_FILTERS_H
#include "vibration_engine.h"
#ifdef __cplusplus
extern "C" {
#endif
typedef struct FilterEngine FilterEngine;
typedef struct {double b0,b1,b2,a1,a2;} VeSos;
typedef struct {uint64_t next_sample,processed_samples,gaps;uint32_t state,reserved;} VeFilterInfo;
/* Family: 0 Butterworth, 1 Bessel (magnitude-normalized).
 * Kind: 0 lowpass,1 highpass,2 bandpass,3 bandstop. Order 1..12;
 * band filters have twice prototype order. Low/high pass use low as cutoff.
 * Causal bilinear IIR, prewarped edges. SOS a0=1. Query section count with NULL/0.
 * Channel-major input f32, output f64; cap counts elements. Serialized calls.
 * Reset before first use. Gap/nonfinite data invalidate state; reset explicitly.
 * Zero initial state; filter transients and phase delay are not compensated. */
int32_t ve_filter_design(uint32_t family,uint32_t kind,uint32_t order,double fs,double low,double high,VeSos *out,size_t cap);
FilterEngine *ve_filter_create(uint32_t channels,uint32_t max_block,uint32_t family,uint32_t kind,uint32_t order,double fs,double low,double high);
int32_t ve_filter_reset(FilterEngine *,uint64_t first);
int32_t ve_filter_process(FilterEngine *,uint64_t first,uint32_t samples,const float *input,size_t len,double *out,size_t cap);
int32_t ve_filter_info(const FilterEngine *,VeFilterInfo *);
void ve_filter_destroy(FilterEngine *);
#ifdef __cplusplus
}
#endif
#endif
