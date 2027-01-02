// Takes the place of libhexodus_compute_cuda.so in the tests of the choice between both backends.
#include <unistd.h>

#include <cstdio>
#include <cstdlib>

#include "../cuda/plugin.h"

struct hexodus_compute_cuda {
  int pictures = 0;
};

namespace {

int32_t open_gpu(hexodus_compute_cuda** out, char* error) {
#ifdef STAND_IN_absent
  *out = nullptr;
  (void)std::snprintf(error, HEXODUS_COMPUTE_CUDA_ERROR_SIZE, "no graphics processor");
  return 1;
#else
#ifdef STAND_IN_slow
  const char* const file = std::getenv("CUDA_STAND_IN_OPENS_WITH");  // NOLINT(concurrency-mt-unsafe)
  while (file != nullptr && ::access(file, F_OK) != 0) (void)::usleep(10'000);
#endif
  *out = new hexodus_compute_cuda;
  error[0] = '\0';
  return 0;
#endif
}

int32_t features(hexodus_compute_cuda* gpu, const hexodus_compute_gray8* /*picture*/, int32_t threshold,
                 int32_t max_count, hexodus_compute_feature* out, int32_t* count, char* error) {
#ifdef STAND_IN_hangs
  for (;;) (void)pause();
#endif
  if (gpu->pictures++ > 0) {
    (void)std::snprintf(error, HEXODUS_COMPUTE_CUDA_ERROR_SIZE, "the graphics processor fell off the bus");
    return 1;
  }
  out[0] = {};
  out[0].x = static_cast<float>(threshold);
  out[0].y = static_cast<float>(max_count);
  *count = 1;
  return 0;
}

void close_gpu(hexodus_compute_cuda* gpu) { delete gpu; }

#ifdef STAND_IN_old
constexpr int32_t kVersion = HEXODUS_COMPUTE_ABI_VERSION + 1;
#else
constexpr int32_t kVersion = HEXODUS_COMPUTE_ABI_VERSION;
#endif
const hexodus_compute_cuda_plugin plugin = {kVersion, open_gpu, features, close_gpu};

}  // namespace

extern "C" const hexodus_compute_cuda_plugin* rc_cuda_plugin_v1(void) { return &plugin; }
