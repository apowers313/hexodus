// hexodus_compute_features on a CUDA graphics processor. The arithmetic is that of ../features.hpp; here are only the
// kernels, the copies and the errors. Built by ./build with the CUDA version that fits the computer board.
#include <cuda_runtime.h>

#include <algorithm>
#include <cstdio>
#include <new>
#include <vector>

#include "../features.hpp"
#include "plugin.h"

// Memory of the graphics processor, enlarged when a larger picture comes.
struct hexodus_compute_cuda {
  int8_t* pattern = nullptr;
  uint8_t* picture = nullptr;
  uint8_t* scores = nullptr;
  uint64_t* corners = nullptr;
  uint32_t* found = nullptr;
  std::size_t pixels = 0;
  hexodus_compute_feature* features = nullptr;
  std::size_t features_held = 0;
  std::vector<uint64_t> sorted;
};

namespace {

constexpr int kBlock = 16;

// One thread for each pixel at least kMargin from the edge. Picture and scores lie without gaps, row after row.
__global__ void score_kernel(const uint8_t* picture, uint8_t* scores, int width, int height, int threshold) {
  const int x = static_cast<int>(blockIdx.x * blockDim.x + threadIdx.x) + hexodus_compute::kMargin;
  const int y = static_cast<int>(blockIdx.y * blockDim.y + threadIdx.y) + hexodus_compute::kMargin;
  if (x >= width - hexodus_compute::kMargin || y >= height - hexodus_compute::kMargin) return;
  const int place = y * width + x;
  scores[place] = hexodus_compute::corner_score(picture + place, width, threshold);
}

// Peaks come in any order; the processor sorts them.
__global__ void peak_kernel(const uint8_t* scores, uint64_t* corners, uint32_t* found, int width, int height) {
  const int x = static_cast<int>(blockIdx.x * blockDim.x + threadIdx.x) + hexodus_compute::kMargin;
  const int y = static_cast<int>(blockIdx.y * blockDim.y + threadIdx.y) + hexodus_compute::kMargin;
  if (x >= width - hexodus_compute::kMargin || y >= height - hexodus_compute::kMargin) return;
  const uint8_t* const score = scores + y * width + x;
  if (hexodus_compute::is_peak(score, width))
    corners[atomicAdd(found, 1U)] = hexodus_compute::corner_key(*score, x, y, width);
}

__global__ void describe_kernel(hexodus_compute_gray8 picture, const uint64_t* corners, const int8_t* pattern,
                                hexodus_compute_feature* features, int count) {
  const int i = static_cast<int>(blockIdx.x * blockDim.x + threadIdx.x);
  if (i < count) features[i] = hexodus_compute::describe(picture, corners[i], pattern);
}

template <typename T>
cudaError_t enlarge(T*& memory, std::size_t count) {
  cudaFree(memory);  // nothing happens for null
  memory = nullptr;
  return cudaMalloc(&memory, count * sizeof(T));
}

int32_t failed(cudaError_t code, const char* what, char* error) {
  std::snprintf(error, HEXODUS_COMPUTE_CUDA_ERROR_SIZE, "CUDA: %s: %s", what, cudaGetErrorString(code));
  return 1;
}

// Every call to CUDA goes through this, so that no error is passed over.
#define HEXODUS_COMPUTE_TRY(call)                               \
  do {                                                          \
    const cudaError_t code = (call);                            \
    if (code != cudaSuccess) return failed(code, #call, error); \
  } while (false)

void release(hexodus_compute_cuda* gpu) {
  if (gpu == nullptr) return;
  cudaFree(gpu->pattern);
  cudaFree(gpu->picture);
  cudaFree(gpu->scores);
  cudaFree(gpu->corners);
  cudaFree(gpu->found);
  cudaFree(gpu->features);
  delete gpu;
}

int32_t prepare(hexodus_compute_cuda* gpu, char* error) {
  // Waiting for a kernel sleeps instead of keeping a processor core busy.
  HEXODUS_COMPUTE_TRY(cudaSetDeviceFlags(cudaDeviceScheduleBlockingSync));
  HEXODUS_COMPUTE_TRY(cudaSetDevice(0));
  const hexodus_compute::Pattern pattern = hexodus_compute::make_pattern();
  HEXODUS_COMPUTE_TRY(enlarge(gpu->pattern, pattern.size()));
  HEXODUS_COMPUTE_TRY(cudaMemcpy(gpu->pattern, pattern.data(), pattern.size(), cudaMemcpyHostToDevice));
  HEXODUS_COMPUTE_TRY(enlarge(gpu->found, 1));
  return 0;
}

int32_t find_features(hexodus_compute_cuda* gpu, const hexodus_compute_gray8* picture, int32_t threshold,
                      int32_t max_count, hexodus_compute_feature* out, int32_t* count, char* error) {
  const int width = picture->width;
  const int height = picture->height;
  const std::size_t row = static_cast<std::size_t>(width);
  const std::size_t rows = static_cast<std::size_t>(height);
  HEXODUS_COMPUTE_TRY(cudaSetDevice(0));
  if (row * rows > gpu->pixels) {
    gpu->pixels = 0;
    HEXODUS_COMPUTE_TRY(enlarge(gpu->picture, row * rows));
    HEXODUS_COMPUTE_TRY(enlarge(gpu->scores, row * rows));
    HEXODUS_COMPUTE_TRY(
        enlarge(gpu->corners, row * rows / 2));  // two peaks never touch, so a quarter and an edge is the most
    gpu->pixels = row * rows;
  }
  HEXODUS_COMPUTE_TRY(cudaMemcpy2D(gpu->picture, row, picture->data, static_cast<std::size_t>(picture->stride), row,
                                   rows, cudaMemcpyHostToDevice));
  HEXODUS_COMPUTE_TRY(cudaMemset(gpu->scores, 0, row * rows));
  HEXODUS_COMPUTE_TRY(cudaMemset(gpu->found, 0, sizeof(uint32_t)));
  const dim3 block(kBlock, kBlock);
  const dim3 blocks(static_cast<unsigned>((width - 2 * hexodus_compute::kMargin + kBlock - 1) / kBlock),
                    static_cast<unsigned>((height - 2 * hexodus_compute::kMargin + kBlock - 1) / kBlock));
  score_kernel<<<blocks, block>>>(gpu->picture, gpu->scores, width, height, threshold);
  HEXODUS_COMPUTE_TRY(cudaGetLastError());
  peak_kernel<<<blocks, block>>>(gpu->scores, gpu->corners, gpu->found, width, height);
  HEXODUS_COMPUTE_TRY(cudaGetLastError());
  uint32_t found = 0;
  HEXODUS_COMPUTE_TRY(cudaMemcpy(&found, gpu->found, sizeof(found), cudaMemcpyDeviceToHost));
  const std::size_t kept = std::min(static_cast<std::size_t>(found), static_cast<std::size_t>(max_count));
  *count = static_cast<int32_t>(kept);
  if (kept == 0) return 0;

  gpu->sorted.resize(found);
  HEXODUS_COMPUTE_TRY(cudaMemcpy(gpu->sorted.data(), gpu->corners, found * sizeof(uint64_t), cudaMemcpyDeviceToHost));
  std::partial_sort(gpu->sorted.begin(), gpu->sorted.begin() + static_cast<std::ptrdiff_t>(kept), gpu->sorted.end());
  HEXODUS_COMPUTE_TRY(cudaMemcpy(gpu->corners, gpu->sorted.data(), kept * sizeof(uint64_t), cudaMemcpyHostToDevice));
  if (kept > gpu->features_held) {
    gpu->features_held = 0;
    HEXODUS_COMPUTE_TRY(enlarge(gpu->features, kept));
    gpu->features_held = kept;
  }
  const hexodus_compute_gray8 on_gpu{gpu->picture, width, height, width};
  constexpr unsigned kFeatureBlock = 32;
  describe_kernel<<<static_cast<unsigned>((kept + kFeatureBlock - 1) / kFeatureBlock), kFeatureBlock>>>(
      on_gpu, gpu->corners, gpu->pattern, gpu->features, static_cast<int>(kept));
  HEXODUS_COMPUTE_TRY(cudaGetLastError());
  HEXODUS_COMPUTE_TRY(cudaMemcpy(out, gpu->features, kept * sizeof(hexodus_compute_feature), cudaMemcpyDeviceToHost));
  return 0;
}

// Whether this library holds code for this graphics processor shows only when a kernel is started. A bright square on
// black has corners, so all kernels run.
int32_t try_kernels(hexodus_compute_cuda* gpu, char* error) {
  constexpr int kSide = 80;
  std::vector<uint8_t> square(static_cast<std::size_t>(kSide * kSide), 0);
  for (int y = 30; y < 50; ++y) std::fill_n(square.begin() + y * kSide + 30, 20, uint8_t{255});
  const hexodus_compute_gray8 picture{square.data(), kSide, kSide, kSide};
  std::vector<hexodus_compute_feature> found(8);
  int32_t count = 0;
  if (find_features(gpu, &picture, 20, static_cast<int32_t>(found.size()), found.data(), &count, error) != 0) return 1;
  if (count > 0) return 0;
  std::snprintf(error, HEXODUS_COMPUTE_CUDA_ERROR_SIZE, "CUDA: a square has no corners");
  return 1;
}

int32_t open_gpu(hexodus_compute_cuda** out, char* error) {
  auto* const gpu = new (std::nothrow) hexodus_compute_cuda;
  if (gpu == nullptr) return failed(cudaErrorMemoryAllocation, "open", error);
  if (prepare(gpu, error) != 0 || try_kernels(gpu, error) != 0) {
    release(gpu);
    return 1;
  }
  *out = gpu;
  return 0;
}

const hexodus_compute_cuda_plugin plugin = {HEXODUS_COMPUTE_ABI_VERSION, open_gpu, find_features, release};

}  // namespace

extern "C" const hexodus_compute_cuda_plugin* rc_cuda_plugin_v1(void) { return &plugin; }
