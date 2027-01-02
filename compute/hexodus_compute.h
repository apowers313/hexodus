/* Computations on camera pictures, on the processor or on a CUDA graphics processor (ARCHITECTURE.md, 11.7).
 *
 * Experimental until 1.0. A context is used by one thread at a time. */
#ifndef HEXODUS_COMPUTE_H
#define HEXODUS_COMPUTE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define HEXODUS_COMPUTE_ABI_VERSION 1

typedef enum { HEXODUS_COMPUTE_ANY = 0, HEXODUS_COMPUTE_CPU = 1, HEXODUS_COMPUTE_CUDA = 2 } hexodus_compute_backend;

typedef enum {
  HEXODUS_COMPUTE_OK = 0,
  HEXODUS_COMPUTE_BAD_ARGUMENT = 1,
  HEXODUS_COMPUTE_NOT_AVAILABLE = 2, /* CUDA was asked for, and its library or the graphics processor is missing */
  HEXODUS_COMPUTE_NO_MEMORY = 3
} hexodus_compute_status;

/* Brightness, 8 bits a pixel. Row y begins at data + y * stride. At most 16384 pixels wide and high. */
typedef struct {
  const uint8_t* data;
  int32_t width, height, stride;
} hexodus_compute_gray8;

typedef struct {
  int32_t max_count; /* the best ones are kept */
  float threshold;   /* least contrast of a corner, in steps of brightness: above 0, at most 255. 20 is usual */
} hexodus_compute_features_options;

/* A corner. x and y are in pixels from the center of the upper left pixel. score is its contrast. angle is the
 * direction toward the brighter side in radians, from the x axis toward the y axis, 0 to 2 pi, in 32 steps. size
 * is the diameter of the patch described. Two descriptors are compared by counting the bits in which they differ. */
typedef struct {
  float x, y, score, angle, size;
  uint8_t descriptor[20];
} hexodus_compute_feature; /* 40 bytes */

typedef struct hexodus_compute_context hexodus_compute_context;

int32_t hexodus_compute_abi_version(void);

/* HEXODUS_COMPUTE_ANY takes the graphics processor when there is one, otherwise the processor. */
hexodus_compute_status hexodus_compute_open(hexodus_compute_backend wanted, hexodus_compute_context** out);

/* Corners of a picture, best first; equal ones from top left to bottom right. Both backends give the same bytes.
 * Writes at most `capacity` of them and their number to `count`. When the graphics processor reports an error, the
 * same call is done on the processor and the context stays there. */
hexodus_compute_status hexodus_compute_features(hexodus_compute_context* context, const hexodus_compute_gray8* picture,
                                                const hexodus_compute_features_options* options,
                                                hexodus_compute_feature* out, int32_t capacity, int32_t* count);

/* What the last call really used, before the first call what the next one will use: "cuda" or "cpu". */
const char* hexodus_compute_backend_name(const hexodus_compute_context* context);

/* Why the last hexodus_compute_features failed. When it did not: why the graphics processor is not used, or "" if it is
 * or was not asked for. With NULL: why the last hexodus_compute_open of this thread failed. Valid until the next call.
 */
const char* hexodus_compute_last_error(const hexodus_compute_context* context);

void hexodus_compute_close(hexodus_compute_context* context);

#ifdef __cplusplus
}
#endif

#endif
