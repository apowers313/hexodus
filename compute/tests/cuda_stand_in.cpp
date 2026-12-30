// Takes the place of librospider_compute_cuda.so in the tests of the choice between both backends.
#include <unistd.h>

#include <cstdio>
#include <cstdlib>

#include "../cuda/plugin.h"

struct rc_cuda {
  int pictures = 0;
};

namespace {

int32_t open_gpu(rc_cuda** out, char* error) {
#ifdef STAND_IN_absent
  *out = nullptr;
  (void)std::snprintf(error, RC_CUDA_ERROR_SIZE, "no graphics processor");
  return 1;
#else
#ifdef STAND_IN_slow
  const char* const seconds = std::getenv("CUDA_STAND_IN_OPENS_IN");  // NOLINT(concurrency-mt-unsafe)
  (void)::sleep(seconds != nullptr ? static_cast<unsigned>(std::strtoul(seconds, nullptr, 10)) : 0);
#endif
  *out = new rc_cuda;
  error[0] = '\0';
  return 0;
#endif
}

int32_t features(rc_cuda* gpu, const rc_gray8* /*picture*/, int32_t threshold, int32_t max_count, rc_feature* out,
                 int32_t* count, char* error) {
#ifdef STAND_IN_hangs
  for (;;) (void)pause();
#endif
  if (gpu->pictures++ > 0) {
    (void)std::snprintf(error, RC_CUDA_ERROR_SIZE, "the graphics processor fell off the bus");
    return 1;
  }
  out[0] = {};
  out[0].x = static_cast<float>(threshold);
  out[0].y = static_cast<float>(max_count);
  *count = 1;
  return 0;
}

void close_gpu(rc_cuda* gpu) { delete gpu; }

#ifdef STAND_IN_old
constexpr int32_t kVersion = RC_ABI_VERSION + 1;
#else
constexpr int32_t kVersion = RC_ABI_VERSION;
#endif
const rc_cuda_plugin plugin = {kVersion, open_gpu, features, close_gpu};

}  // namespace

extern "C" const rc_cuda_plugin* rc_cuda_plugin_v1(void) { return &plugin; }
