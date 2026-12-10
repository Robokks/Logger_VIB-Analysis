#ifndef VIBRATION_DISPLAY_H
#define VIBRATION_DISPLAY_H
#include "vibration_engine.h"
#ifdef __cplusplus
extern "C" {
#endif
typedef struct {uint64_t first_sample,end_sample_exclusive,min_sample,max_sample;double minimum,maximum,first,last,rms;} VeEnvelopeBin;
typedef struct {uint64_t bin;double frequency_hz,amplitude,interpolated_hz,interpolated_amplitude;} VePeak;
typedef struct {uint64_t run_id,revision,window_first;int64_t timestamp_ns;} VeWaterfallMeta;
typedef struct {uint64_t stored,evicted,resets,rejected;} VeWaterfallInfo;
typedef struct Waterfall Waterfall;
int32_t ve_display_envelope(uint32_t channels,uint32_t samples,uint64_t first,uint32_t buckets,const float *input,size_t len,VeEnvelopeBin *out,size_t cap);
int32_t ve_display_peaks(const double *input,size_t n,double df,double lo,double hi,double threshold,uint32_t min_distance,uint32_t max_peaks,uint32_t interpolate,VePeak *out,size_t cap);
int32_t ve_display_cursor(const double *input,size_t n,double df,double hz,VePeak *out);
Waterfall *ve_waterfall_create(uint32_t bins,uint32_t depth);
/* Serialized handle; one waterfall per selected channel; fixed frequency grid
 * supplied by caller. Run/revision change clears history. Output oldest first. */
int32_t ve_waterfall_push(Waterfall *,const VeWaterfallMeta *,const double *input,size_t len);
int32_t ve_waterfall_read(const Waterfall *,VeWaterfallInfo *,VeWaterfallMeta *,size_t meta_cap,double *out,size_t cap);
void ve_waterfall_destroy(Waterfall *);
#ifdef __cplusplus
}
#endif
#endif
