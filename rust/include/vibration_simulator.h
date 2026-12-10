#ifndef VIBRATION_SIMULATOR_H
#define VIBRATION_SIMULATOR_H
#include "vibration_engine.h"
#ifdef __cplusplus
extern "C" {
#endif
typedef struct Simulator Simulator;
typedef struct {double frequency_hz,peak,phase_rad,dc,noise_peak,harmonic_peak;} VeSimChannel;
typedef struct {uint64_t run_id,first_sample,next_sample,dropped_samples,trigger_sample;double sample_rate;uint32_t channels,samples,flags,reserved;} VeSimBlock;
/* Simulation only, serialized handle. Trigger polarity 0 rising,1 falling.
 * flags: 1 trigger,2 injected gap,4 NaN corruption; absent trigger UINT64_MAX.
 * reset clears arm/history and dropped count; skip advances absolute sample index.
 * generate output is channel-major f32; fault_channel=-1 normal. */
Simulator *ve_sim_create(uint32_t channels,double fs,uint32_t max_block,uint64_t seed);
int32_t ve_sim_channel(Simulator *,uint32_t ch,const VeSimChannel *);
int32_t ve_sim_reset(Simulator *,uint64_t run,uint64_t first);
int32_t ve_sim_arm(Simulator *,uint32_t ch,double threshold,uint32_t polarity);
int32_t ve_sim_skip(Simulator *,uint64_t samples);
int32_t ve_sim_generate(Simulator *,uint32_t samples,int32_t fault_channel,float *out,size_t cap,VeSimBlock *meta);
void ve_sim_destroy(Simulator *);
#ifdef __cplusplus
}
#endif
#endif
