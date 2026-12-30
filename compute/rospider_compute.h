/* Computations on camera pictures, on the processor or on a CUDA graphics processor (ARCHITECTURE.md, 11.7).
 *
 * Experimental until 1.0. A context is used by one thread at a time. */
#ifndef ROSPIDER_COMPUTE_H
#define ROSPIDER_COMPUTE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define RC_ABI_VERSION 1

typedef enum { RC_ANY = 0, RC_CPU = 1, RC_CUDA = 2 } rc_backend;

typedef enum {
  RC_OK = 0,
  RC_BAD_ARGUMENT = 1,
  RC_NOT_AVAILABLE = 2, /* CUDA was asked for, and its library or the graphics processor is missing */
  RC_NO_MEMORY = 3
} rc_status;

/* Brightness, 8 bits a pixel. Row y begins at data + y * stride. At most 16384 pixels wide and high. */
typedef struct {
  const uint8_t* data;
  int32_t width, height, stride;
} rc_gray8;

typedef struct {
  int32_t max_count; /* the best ones are kept */
  float threshold;   /* least contrast of a corner, in steps of brightness: above 0, at most 255. 20 is usual */
} rc_features_options;

/* A corner. x and y are in pixels from the center of the upper left pixel. score is its contrast. angle is the
 * direction toward the brighter side in radians, from the x axis toward the y axis, 0 to 2 pi, in 32 steps. size
 * is the diameter of the patch described. Two descriptors are compared by counting the bits in which they differ. */
typedef struct {
  float x, y, score, angle, size;
  uint8_t descriptor[20];
} rc_feature; /* 40 bytes */

typedef struct rc_context rc_context;

int32_t rc_abi_version(void);

/* RC_ANY takes the graphics processor when there is one, otherwise the processor. */
rc_status rc_open(rc_backend wanted, rc_context** out);

/* Corners of a picture, best first; equal ones from top left to bottom right. Both backends give the same bytes.
 * Writes at most `capacity` of them and their number to `count`. When the graphics processor reports an error, the
 * same call is done on the processor and the context stays there. */
rc_status rc_features(rc_context* context, const rc_gray8* picture, const rc_features_options* options, rc_feature* out,
                      int32_t capacity, int32_t* count);

/* What the last call really used, before the first call what the next one will use: "cuda" or "cpu". */
const char* rc_backend_name(const rc_context* context);

/* Why the last rc_features failed. When it did not: why the graphics processor is not used, or "" if it is or was not
 * asked for. With NULL: why the last rc_open of this thread failed. Valid until the next call. */
const char* rc_last_error(const rc_context* context);

void rc_close(rc_context* context);

#ifdef __cplusplus
}
#endif

#endif
