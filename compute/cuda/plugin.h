/* Between libhexodus_compute.so and libhexodus_compute_cuda.so. Not a public interface. */
#ifndef HEXODUS_COMPUTE_CUDA_PLUGIN_H
#define HEXODUS_COMPUTE_CUDA_PLUGIN_H

#include "../hexodus_compute.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct hexodus_compute_cuda hexodus_compute_cuda;

/* The functions return 0 for success; otherwise they write the reason to `error`, which holds 200 bytes. */
typedef struct {
  int32_t abi_version; /* HEXODUS_COMPUTE_ABI_VERSION of the build */
  int32_t (*open)(hexodus_compute_cuda** out, char* error);
  /* The arguments have been checked. threshold is 1 to 255; `out` holds max_count. */
  int32_t (*features)(hexodus_compute_cuda* gpu, const hexodus_compute_gray8* picture, int32_t threshold,
                      int32_t max_count, hexodus_compute_feature* out, int32_t* count, char* error);
  void (*close)(hexodus_compute_cuda* gpu);
} hexodus_compute_cuda_plugin;

#define HEXODUS_COMPUTE_CUDA_ERROR_SIZE 200

/* The only name the library exports. It has the old prefix, so that one compiled on a robot before is still found. */
__attribute__((visibility("default"))) const hexodus_compute_cuda_plugin* rc_cuda_plugin_v1(void);

#ifdef __cplusplus
}
#endif

#endif
