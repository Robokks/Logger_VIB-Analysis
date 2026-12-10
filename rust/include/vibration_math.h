#ifndef VIBRATION_MATH_H
#define VIBRATION_MATH_H
#include "vibration_engine.h"
#ifdef __cplusplus
extern "C" {
#endif
typedef struct Calculus Calculus;
typedef struct {uint64_t next_sample,processed_samples,gaps;uint32_t state,reserved;} VeMathInfo;
typedef struct {double a,b;} VeMathPair;
/* Mode 0 trapezoidal integral, 1 cascaded double integral, 2 backward difference.
 * State 0 idle,1 ready,2 invalid. First derivative sample is zero by convention.
 * Inputs f64, channel-major; reset before use; initial[2*channel] first integral,
 * initial[2*channel+1] second integral. NULL/0 sets zero initial values.
 * No automatic drift removal or filtering. Serialize calls per handle. */
Calculus *ve_math_calculus_create(uint32_t channels,uint32_t max_block,double fs,uint32_t mode);
int32_t ve_math_calculus_reset(Calculus *,uint64_t first,const double *initial,size_t len);
int32_t ve_math_calculus_process(Calculus *,uint64_t first,uint32_t samples,const double *,size_t len,double *,size_t cap);
int32_t ve_math_calculus_info(const Calculus *,VeMathInfo *);
void ve_math_calculus_destroy(Calculus *);
/* Binary ops 0 add,1 sub,2 mul,3 div,4 pow (real only). b_len=1 broadcasts. */
int32_t ve_math_real_binary(uint32_t op,const double *,const double *,size_t n,size_t b_len,double *,size_t cap);
/* Unary 0 abs,1 sqrt,2 ln,3 log10,4 exp,5 sin,6 cos,7 tan,8 asin,9 acos,
 * 10 atan,11 sinh,12 cosh,13 tanh,14 asinh,15 acosh,16 atanh. */
int32_t ve_math_real_unary(uint32_t op,const double *,size_t n,double *,size_t cap);
/* Pair formats: 0 real/imag, 1 magnitude/phase radians. */
int32_t ve_math_complex_binary(uint32_t op,uint32_t af,uint32_t bf,uint32_t yf,const VeMathPair *,const VeMathPair *,size_t n,size_t b_len,VeMathPair *,size_t cap);
int32_t ve_math_complex_convert(uint32_t from,uint32_t to,const VeMathPair *,size_t n,VeMathPair *,size_t cap);
/* Polynomial degree 0–8, ascending coeff powers of (x-center)/scale;
 * cap covers each fitted/residual output; coefficients require degree+1 slots. */
int32_t ve_math_polyfit(const double *x,const double *y,size_t n,uint32_t degree,double *center,double *scale,double *coeff,size_t coeff_cap,double *fitted,double *residual,size_t cap);
int32_t ve_math_smooth(const double *,size_t n,uint32_t width,double *,size_t cap);
int32_t ve_math_despike(const double *,size_t n,uint32_t width,double threshold,double *,uint8_t *mask,size_t cap);
/* Output length or negative error; NULL output/cap=0 queries length. */
int32_t ve_math_splice(const double *,size_t n,size_t start,size_t remove,const double *insert,size_t insert_len,double *,size_t cap);
int32_t ve_math_extract(const double *,size_t n,size_t start,size_t count,double *,size_t cap);
#ifdef __cplusplus
}
#endif
#endif
