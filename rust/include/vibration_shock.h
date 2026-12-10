#ifndef VIBRATION_SHOCK_H
#define VIBRATION_SHOCK_H
#include "vibration_engine.h"
#ifdef __cplusplus
extern "C" {
#endif
typedef struct ShockEngine ShockEngine;
typedef struct {uint64_t run_id,trigger_sample,first_sample,next_sample,accepted_samples;uint32_t state,reserved;} VeShockInfo;
typedef struct {
 double primary_positive,primary_negative,primary_maximax;
 double residual_positive,residual_negative,residual_maximax;
 double positive,negative,maximax;
} VeShockBin;
/* All calls serialized per handle. Frequencies strictly ascending, 0.1 Hz..fs/5,
 * damping ratio 0.01..0.99, 1..16 substeps. Negative peaks are positive magnitudes.
 * Grid returns number of entries or negative error; NULL + cap=0 queries count.
 * Begin takes optional per-channel baseline. Trigger is controller sample index.
 * Event starts from zero relative displacement and velocity at first sample.
 * State: 0 idle,1 active,2 finalized,3 invalid (gap or corrupt input).
 * Result layout channel-major [channels][frequency_count].
 * Residual peaks undefined (NaN) until finish. Primary is sampled at substeps.
 * Input acceleration units preserved. No conversion from displacement/velocity.
 */
int32_t ve_shock_grid(double lo,double hi,uint32_t divisions,double *out,size_t cap);
ShockEngine *ve_shock_create(uint32_t channels,double fs,double damping,uint32_t substeps,uint32_t max_block,const double *frequencies,size_t count);
int32_t ve_shock_begin(ShockEngine *,uint64_t run_id,uint64_t first,uint64_t trigger,const double *baseline,size_t cap);
int32_t ve_shock_push(ShockEngine *,uint64_t first,uint32_t samples,const float *,size_t len);
int32_t ve_shock_finish(ShockEngine *);
int32_t ve_shock_read(const ShockEngine *,VeShockInfo *,VeShockBin *,size_t cap);
void ve_shock_destroy(ShockEngine *);
#ifdef __cplusplus
}
#endif
#endif
