// Loads the adapter for the Aurora 930 when it has been compiled on this computer (see README.md).
#include <dlfcn.h>

#include <algorithm>
#include <array>
#include <filesystem>
#include <fstream>
#include <system_error>
#include <utility>

#include "../../source.hpp"
#include "adapter.h"
#include "errors.hpp"

namespace hexodus::camera {
namespace {

using Error = std::array<char, HEXODUS_CAMERA_ERROR_SIZE>;

struct Adapter {
  const hexodus_camera_adapter& functions;
  decltype(&hexodus_camera_facts_v1) facts;  // null in one that was compiled before there were any
};

void* find(void* library, const std::string& name) {
  void* const found = dlsym(library, ("hexodus_" + name).c_str());
  return found != nullptr ? found : dlsym(library, ("rospider_" + name).c_str());  // compiled before the rename
}

Adapter load(const std::string& folder) {
  const std::string path = folder + "/libhexodus_camera_aurora930.so";
  // RTLD_LOCAL: its private copies of JPEG and USB libraries stay out of the way of ours. Never unloaded.
  void* const library = dlopen(path.c_str(), RTLD_NOW | RTLD_LOCAL);
  if (library == nullptr) {
    const char* const reason = dlerror();  // NOLINT(concurrency-mt-unsafe)
    throw SourceError(error::not_installed,
                      "Camera library not installed: " + (reason != nullptr ? std::string(reason) : path));
  }
  const auto get = reinterpret_cast<decltype(&hexodus_camera_adapter_v1)>(find(library, "camera_adapter_v1"));
  const hexodus_camera_adapter* const adapter = get != nullptr ? get() : nullptr;
  if (adapter == nullptr || adapter->abi_version != HEXODUS_CAMERA_ABI_VERSION) {
    throw SourceError(error::not_installed, path + " was compiled for another version of this program");
  }
  return {*adapter, reinterpret_cast<decltype(&hexodus_camera_facts_v1)>(find(library, "camera_facts_v1"))};
}

void check(hexodus_camera_result result, const Error& text) {
  if (result != HEXODUS_CAMERA_OK) throw SourceError(error::sensor_missing, text.data());
}

// Bus and number of the camera, as the kernel lists it; empty without one. Each time it is plugged in the number is
// new.
std::string plugged_in(const std::string& usb_devices) {
  std::error_code none;
  for (auto device = std::filesystem::directory_iterator(usb_devices, none); device != end(device);
       device.increment(none)) {
    const auto read = [&](const char* name) {
      std::string word;
      std::ifstream(device->path() / name) >> word;
      return word;
    };
    if (read("idVendor") == "3251" && read("idProduct") == "1930") return read("busnum") + ":" + read("devnum");
  }
  return {};
}

class Adapted : public Source {
 public:
  Adapted(const Adapter& adapter, std::string usb_devices)
      : adapter_(adapter.functions),
        facts_(adapter.facts),
        usb_devices_(std::move(usb_devices)),
        place_(plugged_in(usb_devices_)) {
    Error text{};
    hexodus_camera_lens lens{};
    check(adapter_.open(&camera_, &lens, text.data()), text);
    lens_ = {lens.fx, lens.fy, lens.cx, lens.cy, {}};
    std::copy(std::begin(lens.distortion), std::end(lens.distortion), lens_.distortion.begin());
    const auto started = adapter_.start(camera_, text.data());
    if (started != HEXODUS_CAMERA_OK) adapter_.close(camera_);
    check(started, text);
  }
  ~Adapted() override {
    adapter_.stop(camera_);
    adapter_.close(camera_);
  }

  Set next(double seconds) override {
    Error text{};
    hexodus_camera_set got{};
    const auto result = adapter_.next_set(camera_, static_cast<int32_t>(seconds * 1000), &got, text.data());
    if (result == HEXODUS_CAMERA_NOTHING_YET) {
      // The library waits in silence for a device that is no more. The kernel knows.
      if (!place_.empty() && plugged_in(usb_devices_) != place_)
        throw SourceError(error::sensor_missing, "The camera was unplugged");
      return nullptr;
    }
    check(result, text);
    auto set = std::make_shared<PictureSet>();
    set->taken = got.taken;
    set->width = got.width;
    set->height = got.height;
    set->lens = lens_;
    if (hexodus_camera_facts facts{}; facts_ != nullptr && facts_(camera_, &facts) != 0) {
      set->facts = LibraryFacts{facts.rgb_exposure, facts.capture_timestamp};
    }
    if (got.width > 0 && got.height > 0 && got.width <= kMaxSide && got.height <= kMaxSide) {
      const auto* const depth = reinterpret_cast<const uint8_t*>(got.depth);
      set->color.assign(got.color, got.color + set->pixels() * 3 / 2);
      set->depth.assign(depth, depth + set->pixels() * 2);
    }
    if (!well_formed(*set)) throw SourceError(error::sensor_missing, "The camera sends pictures of a wrong size");
    return set;
  }

 private:
  const hexodus_camera_adapter& adapter_;
  decltype(&hexodus_camera_facts_v1) facts_;
  std::string usb_devices_, place_;
  hexodus_camera* camera_ = nullptr;
  Lens lens_;
};

}  // namespace

std::unique_ptr<Source> open_aurora930(const std::string& library_folder, const std::string& usb_devices) {
  return std::make_unique<Adapted>(load(library_folder), usb_devices);
}

}  // namespace hexodus::camera
