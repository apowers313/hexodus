// Contexts and the choice of the backend, and rc_features on the processor.
#include <dlfcn.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <new>
#include <string>
#include <vector>

#include "cuda/plugin.h"
#include "features.hpp"
#include "rospider_compute.h"

struct rc_context {
  const rc_cuda_plugin* cuda = nullptr;  // null: on the processor
  rc_cuda* gpu = nullptr;
  std::string error;            // of the last rc_features; empty after a good one
  std::string no_cuda;          // why the graphics processor is not used
  std::vector<uint8_t> scores;  // kept between calls
  std::vector<uint64_t> corners;
};

namespace {

constexpr const char* kNoMemory = "out of memory";  // so short that keeping it needs no memory

thread_local std::string open_error;

void features_on_cpu(rc_context& context, const rc_gray8& picture, int threshold, int max_count, rc_feature* out,
                     int32_t* count) {
  static const rc::Pattern pattern = rc::make_pattern();
  const int width = picture.width;
  const int height = picture.height;
  auto& scores = context.scores;
  auto& corners = context.corners;
  scores.assign(static_cast<std::size_t>(width) * static_cast<std::size_t>(height), 0);
  corners.clear();
  for (int y = rc::kMargin; y < height - rc::kMargin; ++y) {
    const uint8_t* const row = picture.data + static_cast<std::ptrdiff_t>(y) * picture.stride;
    uint8_t* const score = scores.data() + static_cast<std::ptrdiff_t>(y) * width;
    for (int x = rc::kMargin; x < width - rc::kMargin; ++x) {
      score[x] = rc::corner_score(row + x, picture.stride, threshold);
    }
  }
  for (int y = rc::kMargin; y < height - rc::kMargin; ++y) {
    const uint8_t* const score = scores.data() + static_cast<std::ptrdiff_t>(y) * width;
    for (int x = rc::kMargin; x < width - rc::kMargin; ++x) {
      if (rc::is_peak(score + x, width)) corners.push_back(rc::corner_key(score[x], x, y, width));
    }
  }
  const auto kept = std::min(corners.size(), static_cast<std::size_t>(max_count));
  std::partial_sort(corners.begin(), corners.begin() + static_cast<std::ptrdiff_t>(kept), corners.end());
  for (std::size_t i = 0; i < kept; ++i) out[i] = rc::describe(picture, corners[i], pattern.data());
  *count = static_cast<int32_t>(kept);
}

// Looks beside this library ($ORIGIN) and in LD_LIBRARY_PATH. Never unloaded: CUDA does not survive that.
bool open_cuda(rc_context& context) {
  void* const library = dlopen("librospider_compute_cuda.so", RTLD_NOW | RTLD_LOCAL);
  if (library == nullptr) {
    const char* const reason = dlerror();  // NOLINT(concurrency-mt-unsafe)
    context.no_cuda = reason != nullptr ? reason : "librospider_compute_cuda.so could not be loaded";
    return false;
  }
  const auto get = reinterpret_cast<decltype(&rc_cuda_plugin_v1)>(dlsym(library, "rc_cuda_plugin_v1"));
  const rc_cuda_plugin* const plugin = get != nullptr ? get() : nullptr;
  if (plugin == nullptr || plugin->abi_version != RC_ABI_VERSION) {
    context.no_cuda = "librospider_compute_cuda.so was built for another version";
    return false;
  }
  std::array<char, RC_CUDA_ERROR_SIZE> error{};
  if (plugin->open(&context.gpu, error.data()) != 0) {
    context.no_cuda = error.data();
    return false;
  }
  context.cuda = plugin;
  return true;
}

rc_status refuse(rc_context& context, const char* reason) {
  context.error = reason;
  return RC_BAD_ARGUMENT;
}

}  // namespace

extern "C" {

int32_t rc_abi_version(void) { return RC_ABI_VERSION; }

rc_status rc_open(rc_backend wanted, rc_context** out) {
  open_error.clear();
  if (out == nullptr || wanted < RC_ANY || wanted > RC_CUDA) {
    open_error = "wrong argument";
    return RC_BAD_ARGUMENT;
  }
  *out = nullptr;
  try {
    auto* const context = new rc_context;
    if (wanted != RC_CPU && !open_cuda(*context) && wanted == RC_CUDA) {
      open_error = context->no_cuda;
      delete context;
      return RC_NOT_AVAILABLE;
    }
    *out = context;
    return RC_OK;
  } catch (const std::bad_alloc&) {
    open_error = kNoMemory;
    return RC_NO_MEMORY;
  }
}

rc_status rc_features(rc_context* context, const rc_gray8* picture, const rc_features_options* options, rc_feature* out,
                      int32_t capacity, int32_t* count) {
  if (context == nullptr) return RC_BAD_ARGUMENT;
  context->error.clear();
  try {
    if (picture == nullptr || options == nullptr || count == nullptr || (out == nullptr && capacity > 0)) {
      return refuse(*context, "a pointer is null");
    }
    *count = 0;
    if (picture->data == nullptr || picture->width < 1 || picture->height < 1 || picture->width > rc::kMaxSide ||
        picture->height > rc::kMaxSide || picture->stride < picture->width || picture->stride > 1048576) {
      return refuse(*context, "the picture has no data or a wrong size");
    }
    if (!(options->threshold > 0.0F && options->threshold <= 255.0F)) {
      return refuse(*context, "threshold must be above 0 and at most 255");
    }
    if (options->max_count < 1 || capacity < 0) return refuse(*context, "max_count must be 1 or more");
    const int wanted = std::min(options->max_count, capacity);
    if (wanted == 0 || picture->width <= 2 * rc::kMargin || picture->height <= 2 * rc::kMargin) return RC_OK;
    const int threshold = static_cast<int>(std::ceil(options->threshold));
    if (context->cuda != nullptr) {
      std::array<char, RC_CUDA_ERROR_SIZE> error{};
      if (context->cuda->features(context->gpu, picture, threshold, wanted, out, count, error.data()) == 0) {
        return RC_OK;
      }
      context->no_cuda = error.data();
      context->cuda->close(context->gpu);
      context->cuda = nullptr;
      context->gpu = nullptr;
    }
    features_on_cpu(*context, *picture, threshold, wanted, out, count);
    return RC_OK;
  } catch (const std::bad_alloc&) {
    context->error = kNoMemory;
    return RC_NO_MEMORY;
  }
}

const char* rc_backend_name(const rc_context* context) {
  return context != nullptr && context->cuda != nullptr ? "cuda" : "cpu";
}

const char* rc_last_error(const rc_context* context) {
  if (context == nullptr) return open_error.c_str();
  return context->error.empty() ? context->no_cuda.c_str() : context->error.c_str();
}

void rc_close(rc_context* context) {
  if (context == nullptr) return;
  if (context->cuda != nullptr) context->cuda->close(context->gpu);
  delete context;
}

}  // extern "C"
