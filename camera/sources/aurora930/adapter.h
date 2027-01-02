/* Between rospider-camera and the adapter that is compiled on the robot against the camera maker's headers.
 * Plain C, so that both sides may come from different compilers. */
#ifndef ROSPIDER_CAMERA_ADAPTER_H
#define ROSPIDER_CAMERA_ADAPTER_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define ROSPIDER_CAMERA_ABI_VERSION 1
#define ROSPIDER_CAMERA_ERROR_SIZE 200

typedef struct {
  double fx, fy, cx, cy;
  double distortion[5]; /* k1, k2, p1, p2, k3 of the color picture. The depth picture has none */
} rospider_camera_lens;

typedef struct {
  double taken; /* seconds on CLOCK_MONOTONIC */
  int32_t width, height;
  const uint8_t* color;  /* NV12, full range: width * height * 3 / 2 bytes */
  const uint16_t* depth; /* millimeters, 0 for no value, width * height. Laid over the color picture as a lens with
                            the same fx, fy, cx and cy and without distortion would show it */
} rospider_camera_set;

typedef struct rospider_camera rospider_camera;

typedef enum {
  ROSPIDER_CAMERA_OK = 0,
  ROSPIDER_CAMERA_NOTHING_YET = 1, /* only from next_set */
  ROSPIDER_CAMERA_MISSING = 2,     /* not plugged in, or gone */
  ROSPIDER_CAMERA_FAILED = 3
} rospider_camera_result;

/* All functions are called from one thread. `error` has ROSPIDER_CAMERA_ERROR_SIZE bytes and is written when the
 * result is MISSING or FAILED. */
typedef struct {
  int32_t abi_version; /* ROSPIDER_CAMERA_ABI_VERSION of the build */
  rospider_camera_result (*open)(rospider_camera** camera, rospider_camera_lens* lens, char* error);
  rospider_camera_result (*start)(rospider_camera* camera, char* error);
  /* NOTHING_YET means that no set came in time. The pictures stay valid until the next call. */
  rospider_camera_result (*next_set)(rospider_camera* camera, int32_t wait_ms, rospider_camera_set* set, char* error);
  void (*stop)(rospider_camera* camera);
  void (*close)(rospider_camera* camera);
} rospider_camera_adapter;

__attribute__((visibility("default"))) const rospider_camera_adapter* rospider_camera_adapter_v1(void);

/* What the maker's library says of a set, as it says it. In which units, and whether this camera fills them, is not
 * known. */
typedef struct {
  int64_t rgb_exposure;
  uint64_t capture_timestamp;
} rospider_camera_facts;

/* Of the set that next_set gave last. 0: the library said nothing. It is looked for by its name, so an adapter that was
 * compiled before this existed goes on working: the two facts are then left out. */
__attribute__((visibility("default"))) int32_t rospider_camera_facts_v1(const rospider_camera* camera,
                                                                        rospider_camera_facts* facts);

#ifdef __cplusplus
}
#endif

#endif
