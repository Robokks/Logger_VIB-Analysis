#ifndef VIBRATION_NETWORK_H
#define VIBRATION_NETWORK_H
#include "vibration_engine.h"
#ifdef __cplusplus
extern "C" {
#endif
typedef struct Reader VeNsReader;
/* Serialized calls, caller-owned disjoint buffers. kind 0 SGL, 1 DBL converted to f32.
 * IP in numeric network order e.g. 0x7f000001; full ni.dex URLs and explicit port.
 * On I/O failure (-6), recreate the session. No implicit continuity across reconnect. */
int32_t ve_ns_decode_array(uint32_t kind,const uint8_t *input,size_t len,float *out,size_t count);
VeNsReader *ve_ns_open(uint32_t ipv4,uint16_t port,const uint8_t *writer,size_t wlen,const uint8_t *reader,size_t rlen,uint64_t id,uint32_t kind,size_t count,uint32_t depth,uint32_t timeout_ms);
int32_t ve_ns_read(VeNsReader *,float *out,size_t cap);
void ve_ns_close(VeNsReader *);
#ifdef __cplusplus
}
#endif
#endif
