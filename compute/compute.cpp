// Contexts and the choice of the backend, and hexodus_compute_features on the processor.
#include <dlfcn.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <new>
#include <string>
#include <vector>

#include "cuda/plugin.h"
#include "features.hpp"
#include "hexodus_compute.h"

struct hexodus_compute_context {
  const hexodus_compute_cuda_plugin* cuda = nullptr;  // null: on the processor
  hexodus_compute_cuda* gpu = nullptr;
  std::string error;            // of the last hexodus_compute_features; empty after a good one
  std::string no_cuda;          // why the graphics processor is not used
  std::vector<uint8_t> scores;  // kept between calls
  std::vector<uint64_t> corners;
};

namespace {

constexpr const char* kNoMemory = "out of memory";  // so short that keeping it needs no memory

thread_local std::string open_error;

void features_on_cpu(hexodus_compute_context& context, const hexodus_compute_gray8& picture, int threshold,
                     int max_count, hexodus_compute_feature* out, int32_t* count) {
  static const hexodus_compute::Pattern pattern = hexodus_compute::make_pattern();
  const int width = picture.width;
  const int height = picture.height;
  auto& scores = context.scores;
  auto& corners = context.corners;
  scores.assign(static_cast<std::size_t>(width) * static_cast<std::size_t>(height), 0);
  corners.clear();
  for (int y = hexodus_compute::kMargin; y < height - hexodus_compute::kMargin; ++y) {
    const uint8_t* const row = picture.data + static_cast<std::ptrdiff_t>(y) * picture.stride;
    uint8_t* const score = scores.data() + static_cast<std::ptrdiff_t>(y) * width;
    for (int x = hexodus_compute::kMargin; x < width - hexodus_compute::kMargin; ++x) {
      score[x] = hexodus_compute::corner_score(row + x, picture.stride, threshold);
    }
  }
  for (int y = hexodus_compute::kMargin; y < height - hexodus_compute::kMargin; ++y) {
    const uint8_t* const score = scores.data() + static_cast<std::ptrdiff_t>(y) * width;
    for (int x = hexodus_compute::kMargin; x < width - hexodus_compute::kMargin; ++x) {
      if (hexodus_compute::is_peak(score + x, width))
        corners.push_back(hexodus_compute::corner_key(score[x], x, y, width));
    }
  }
  const auto kept = std::min(corners.size(), static_cast<std::size_t>(max_count));
  std::partial_sort(corners.begin(), corners.begin() + static_cast<std::ptrdiff_t>(kept), corners.end());
  for (std::size_t i = 0; i < kept; ++i) out[i] = hexodus_compute::describe(picture, corners[i], pattern.data());
  *count = static_cast<int32_t>(kept);
}

// Looks beside this library ($ORIGIN) and in LD_LIBRARY_PATH. Never unloaded: CUDA does not survive that.
bool open_cuda(hexodus_compute_context& context) {
  void* const library = dlopen("libhexodus_compute_cuda.so", RTLD_NOW | RTLD_LOCAL);
  if (library == nullptr) {
    const char* const reason = dlerror();  // NOLINT(concurrency-mt-unsafe)
    context.no_cuda = reason != nullptr ? reason : "libhexodus_compute_cuda.so could not be loaded";
    return false;
  }
  const auto get = reinterpret_cast<decltype(&rc_cuda_plugin_v1)>(dlsym(library, "rc_cuda_plugin_v1"));
  const hexodus_compute_cuda_plugin* const plugin = get != nullptr ? get() : nullptr;
  if (plugin == nullptr || plugin->abi_version != HEXODUS_COMPUTE_ABI_VERSION) {
    context.no_cuda = "libhexodus_compute_cuda.so was built for another version";
    return false;
  }
  std::array<char, HEXODUS_COMPUTE_CUDA_ERROR_SIZE> error{};
  if (plugin->open(&context.gpu, error.data()) != 0) {
    context.no_cuda = error.data();
    return false;
  }
  context.cuda = plugin;
  return true;
}

hexodus_compute_status refuse(hexodus_compute_context& context, const char* reason) {
  context.error = reason;
  return HEXODUS_COMPUTE_BAD_ARGUMENT;
}

}  // namespace

extern "C" {

int32_t hexodus_compute_abi_version(void) { return HEXODUS_COMPUTE_ABI_VERSION; }

hexodus_compute_status hexodus_compute_open(hexodus_compute_backend wanted, hexodus_compute_context** out) {
  open_error.clear();
  if (out == nullptr || wanted < HEXODUS_COMPUTE_ANY || wanted > HEXODUS_COMPUTE_CUDA) {
    open_error = "wrong argument";
    return HEXODUS_COMPUTE_BAD_ARGUMENT;
  }
  *out = nullptr;
  try {
    auto* const context = new hexodus_compute_context;
    if (wanted != HEXODUS_COMPUTE_CPU && !open_cuda(*context) && wanted == HEXODUS_COMPUTE_CUDA) {
      open_error = context->no_cuda;
      delete context;
      return HEXODUS_COMPUTE_NOT_AVAILABLE;
    }
    *out = context;
    return HEXODUS_COMPUTE_OK;
  } catch (const std::bad_alloc&) {
    open_error = kNoMemory;
    return HEXODUS_COMPUTE_NO_MEMORY;
  }
}

hexodus_compute_status hexodus_compute_features(hexodus_compute_context* context, const hexodus_compute_gray8* picture,
                                                const hexodus_compute_features_options* options,
                                                hexodus_compute_feature* out, int32_t capacity, int32_t* count) {
  if (context == nullptr) return HEXODUS_COMPUTE_BAD_ARGUMENT;
  context->error.clear();
  try {
    if (picture == nullptr || options == nullptr || count == nullptr || (out == nullptr && capacity > 0)) {
      return refuse(*context, "a pointer is null");
    }
    *count = 0;
    if (picture->data == nullptr || picture->width < 1 || picture->height < 1 ||
        picture->width > hexodus_compute::kMaxSide || picture->height > hexodus_compute::kMaxSide ||
        picture->stride < picture->width || picture->stride > 1048576) {
      return refuse(*context, "the picture has no data or a wrong size");
    }
    if (!(options->threshold > 0.0F && options->threshold <= 255.0F)) {
      return refuse(*context, "threshold must be above 0 and at most 255");
    }
    if (options->max_count < 1 || capacity < 0) return refuse(*context, "max_count must be 1 or more");
    const int wanted = std::min(options->max_count, capacity);
    if (wanted == 0 || picture->width <= 2 * hexodus_compute::kMargin ||
        picture->height <= 2 * hexodus_compute::kMargin)
      return HEXODUS_COMPUTE_OK;
    const int threshold = static_cast<int>(std::ceil(options->threshold));
    if (context->cuda != nullptr) {
      std::array<char, HEXODUS_COMPUTE_CUDA_ERROR_SIZE> error{};
      if (context->cuda->features(context->gpu, picture, threshold, wanted, out, count, error.data()) == 0) {
        return HEXODUS_COMPUTE_OK;
      }
      context->no_cuda = error.data();
      context->cuda->close(context->gpu);
      context->cuda = nullptr;
      context->gpu = nullptr;
    }
    features_on_cpu(*context, *picture, threshold, wanted, out, count);
    return HEXODUS_COMPUTE_OK;
  } catch (const std::bad_alloc&) {
    context->error = kNoMemory;
    return HEXODUS_COMPUTE_NO_MEMORY;
  }
}

const char* hexodus_compute_backend_name(const hexodus_compute_context* context) {
  return context != nullptr && context->cuda != nullptr ? "cuda" : "cpu";
}

const char* hexodus_compute_last_error(const hexodus_compute_context* context) {
  if (context == nullptr) return open_error.c_str();
  return context->error.empty() ? context->no_cuda.c_str() : context->error.c_str();
}

void hexodus_compute_close(hexodus_compute_context* context) {
  if (context == nullptr) return;
  if (context->cuda != nullptr) context->cuda->close(context->gpu);
  delete context;
}

}  // extern "C"
