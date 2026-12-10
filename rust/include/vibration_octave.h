#ifndef VIBRATION_OCTAVE_H
#define VIBRATION_OCTAVE_H
#include "vibration_engine.h"
#ifdef __cplusplus
extern "C" {
#endif
typedef struct {double lower_hz,center_hz,upper_hz;} VeBand;
typedef struct {double power,rms,effective_lower_hz,effective_upper_hz,coverage;} VeBandValue;
/* Divisions 1..24; base 0 binary octave, 1 decimal octave. Anchor is a center.
 * Returns bands intersecting [lo,hi]; NULL/cap=0 queries required count.
 * Edges are nominal full band edges, not clipped to requested limits. */
int32_t ve_octave_grid(double lo,double hi,uint32_t divisions,double anchor,uint32_t base,VeBand *out,size_t cap);
/* Inputs: channel-major one-sided PSD from even FFT length; units input^2/Hz.
 * Outputs: channel-major [channel][band]; power and RMS; clipped limits and
 * fraction of nominal bandwidth inside [0,Nyquist]. Uncovered bands yield zero
 * power and coverage=0, not a valid measured zero. Partial FFT bins allocated
 * proportionally; DC/Nyquist full bin energy preserved. Not IEC filter class. */
int32_t ve_band_integrate(uint32_t channels,double fs,uint32_t fft_len,const double *psd,size_t psd_len,const VeBand *bands,size_t band_count,VeBandValue *out,size_t cap);
#ifdef __cplusplus
}
#endif
#endif
