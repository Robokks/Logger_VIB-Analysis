#ifndef VIBRATION_SINE_H
#define VIBRATION_SINE_H
#include "vibration_engine.h"
#ifdef __cplusplus
extern "C" {
#endif
typedef struct SineEngine SineEngine;
typedef struct {
 uint64_t run_id,first_sample,next_sample,gaps;
 double center_sample,frequency_hz,sweep_hz_per_s,bandwidth_hz;
 uint32_t valid,reserved;
} VeSineInfo;
typedef struct {
 double fundamental_peak,fundamental_rms,broadband_rms,phase_rad,transmissibility,dc;
} VeSineRow;
/* Rolling window samples n. mode 0: fixed Hz; mode 1: percentage of tracked frequency.
 * Bandwidth is nominal Gaussian full -3 dB amplitude bandwidth (truncated by window).
 * Reference must have >=3 clean positive zero crossings. Serialized calls only.
 * Push may return NOT_READY during fill/reference loss; valid=0 on read.
 * Run changes or gaps reset history. Phase relative to reference in radians.
 * Broadband RMS includes DC. Timestamp is window center (not last sample).
 */
SineEngine *ve_sine_create(uint32_t channels,uint32_t reference,double fs,uint32_t n,uint32_t max_block,double fmin,double fmax,double band,uint32_t mode,double min_ref);
int32_t ve_sine_push(SineEngine *,uint64_t run_id,uint64_t first,uint32_t samples,const float *,size_t len);
int32_t ve_sine_read(const SineEngine *,VeSineInfo *,VeSineRow *,size_t cap);
void ve_sine_destroy(SineEngine *);
#ifdef __cplusplus
}
#endif
#endif
