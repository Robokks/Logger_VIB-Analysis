#ifndef VIBRATION_ENGINE_H
#define VIBRATION_ENGINE_H
#include <stdint.h>
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef struct VeEngine VeEngine;
typedef struct {
    double mean, rms, minimum, maximum, peak;
} VeStatistics;
typedef struct {
    uint64_t first_sample, next_sample, processed_blocks, missing_samples;
    uint64_t discontinuities, invalid_blocks;
    uint32_t spectrum_valid, reserved;
} VeInfo;
enum { VE_OK=0, VE_INVALID=-1, VE_FULL=-2, VE_CLOSED=-3, VE_NOT_READY=-4, VE_INTERNAL=-5 };
uint32_t ve_abi_version(void);
/* window: 0 rectangular, 1 periodic Hann; channel index is zero-based. */
VeEngine *ve_create(uint32_t channels, double sample_rate, uint32_t fft_len,
    uint32_t max_block_samples, uint32_t queue_depth, uint32_t analysis_channel, uint32_t window);
/* Channel-major layout, len = channels * samples, native-endian float32.
 * Input copied before return. FULL means not accepted; caller must account for it. */
int32_t ve_submit(const VeEngine *handle, uint64_t first, uint32_t samples, const float *data, size_t len);
/* Arrays must be writable, aligned, non-overlapping. stats_cap >= channels,
 * bins_cap >= fft_len/2+1. Spectrum arrays are unchanged if spectrum_valid=0.
 * Outputs are a coherent latest snapshot, not a lossless result queue. */
int32_t ve_read(const VeEngine *handle, VeInfo *info, VeStatistics *stats, size_t stats_cap,
    double *frequency, double *amplitude, double *psd, size_t bins_cap);
/* Drains accepted work and joins worker. Do not destroy concurrently with API calls. */
void ve_destroy(VeEngine *handle);
#ifdef __cplusplus
}
#endif
#endif
