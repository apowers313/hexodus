// Loads the adapter for the Aurora 930 when it has been compiled on this computer (see README.md).
#include <dlfcn.h>

#include <algorithm>
#include <array>
#include <filesystem>

#include "../../source.hpp"
#include "adapter.h"
#include "errors.hpp"

namespace rospider::camera {
namespace {

using Error = std::array<char, ROSPIDER_CAMERA_ERROR_SIZE>;

const rospider_camera_adapter& load(const std::string& folder) {
  const std::string path = folder + "/librospider_camera_aurora930.so";
  if (!std::filesystem::exists(path)) throw SourceError(error::not_installed, "Camera library not installed: " + path);
  // RTLD_LOCAL: its private copies of JPEG and USB libraries stay out of the way of ours. Never unloaded.
  void* const library = dlopen(path.c_str(), RTLD_NOW | RTLD_LOCAL);
  if (library == nullptr) {
    const char* const reason = dlerror();  // NOLINT(concurrency-mt-unsafe)
    throw SourceError(error::not_installed, reason != nullptr ? reason : path + " cannot be loaded");
  }
  const auto get =
      reinterpret_cast<decltype(&rospider_camera_adapter_v1)>(dlsym(library, "rospider_camera_adapter_v1"));
  const rospider_camera_adapter* const adapter = get != nullptr ? get() : nullptr;
  if (adapter == nullptr || adapter->abi_version != ROSPIDER_CAMERA_ABI_VERSION) {
    throw SourceError(error::not_installed, path + " was compiled for another version of this program");
  }
  return *adapter;
}

void check(rospider_camera_result result, const Error& text) {
  if (result != ROSPIDER_CAMERA_OK) throw SourceError(error::sensor_missing, text.data());
}

class Adapted : public Source {
 public:
  explicit Adapted(const rospider_camera_adapter& adapter) : adapter_(adapter) {
    Error text{};
    rospider_camera_lens lens{};
    check(adapter_.open(&camera_, &lens, text.data()), text);
    lens_ = {lens.fx, lens.fy, lens.cx, lens.cy, {}};
    std::copy(std::begin(lens.distortion), std::end(lens.distortion), lens_.distortion.begin());
    const auto started = adapter_.start(camera_, text.data());
    if (started != ROSPIDER_CAMERA_OK) adapter_.close(camera_);
    check(started, text);
  }
  ~Adapted() override {
    adapter_.stop(camera_);
    adapter_.close(camera_);
  }

  Set next(double seconds) override {
    Error text{};
    rospider_camera_set got{};
    const auto result = adapter_.next_set(camera_, static_cast<int32_t>(seconds * 1000), &got, text.data());
    if (result == ROSPIDER_CAMERA_NOTHING_YET) return nullptr;
    check(result, text);
    auto set = std::make_shared<PictureSet>();
    set->taken = got.taken;
    set->width = got.width;
    set->height = got.height;
    set->lens = lens_;
    if (got.width > 0 && got.height > 0 && got.width <= kMaxSide && got.height <= kMaxSide) {
      const auto* const depth = reinterpret_cast<const uint8_t*>(got.depth);
      set->color.assign(got.color, got.color + set->pixels() * 3 / 2);
      set->depth.assign(depth, depth + set->pixels() * 2);
    }
    if (!well_formed(*set)) throw SourceError(error::sensor_missing, "The camera sends pictures of a wrong size");
    return set;
  }

 private:
  const rospider_camera_adapter& adapter_;
  rospider_camera* camera_ = nullptr;
  Lens lens_;
};

}  // namespace

std::unique_ptr<Source> open_aurora930(const std::string& library_folder) {
  return std::make_unique<Adapted>(load(library_folder));
}

}  // namespace rospider::camera
