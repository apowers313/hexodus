// Calls the camera maker's library for the Aurora 930. This file is the only one that knows it. It is compiled on the
// robot by ./build against the headers in the owner's download; they are not in this repository.
#include "adapter.h"

#include <deptrum/aurora900_series.h>
#include <deptrum/device.h>
#include <deptrum/stream.h>

#include <algorithm>
#include <array>
#include <cstdio>
#include <ctime>
#include <exception>
#include <memory>
#include <new>
#include <string>
#include <tuple>
#include <vector>

namespace dt = deptrum;
namespace dts = deptrum::stream;

struct rospider_camera {
  std::shared_ptr<dts::Aurora900> device;
  dts::Stream* stream = nullptr;
  std::shared_ptr<void> color, depth;  // of the last set, which stay valid until the next call
  std::shared_ptr<dts::ExtraFrameInfo> facts;
  int unusable = 0;  // sets in a row without a color and a depth picture as expected
};

namespace {

constexpr int kWidth = 640;
constexpr int kHeight = 400;
constexpr int kPixels = kWidth * kHeight;
constexpr int kRate = 15;      // asked for; about 10 a second arrive (measured)
constexpr int kNearest = 150;  // millimeters; the camera gives nothing useful outside
constexpr int kFarthest = 4000;
constexpr unsigned kSpeckSize = 110;  // pixels; smaller islands of depth are noise
constexpr int kCameraGone = 0x2100C;
// No set within the wait, or color and depth of this one did not meet. Seen on a busy robot, and pictures go on after
// it. Longer silence is noticed by the camera program.
constexpr std::array kNothingYet = {0x42005, 0x22002, 0x22010, 0x22102};
constexpr int kMostUnusable =
    10;  // a single incomplete set is passed over; so many mean that the pictures are not ours

rospider_camera_result report(rospider_camera_result result, const std::string& text, char* error) {
  std::snprintf(error, ROSPIDER_CAMERA_ERROR_SIZE, "%s", text.c_str());
  return result;
}

rospider_camera_result failed(const char* what, int code, char* error) {
  char text[ROSPIDER_CAMERA_ERROR_SIZE];
  std::snprintf(text, sizeof(text), "The camera library failed at \"%s\" with code 0x%x", what,
                static_cast<unsigned>(code));
  return report(ROSPIDER_CAMERA_FAILED, text, error);
}

// Exceptions of the library must not cross the C interface.
template <typename Work>
rospider_camera_result guarded(char* error, Work work) {
  try {
    return work();
  } catch (const std::exception& problem) {
    return report(ROSPIDER_CAMERA_FAILED, std::string("The camera library failed: ") + problem.what(), error);
  } catch (...) {
    return report(ROSPIDER_CAMERA_FAILED, "The camera library failed", error);
  }
}

double now() {
  timespec time{};
  clock_gettime(CLOCK_MONOTONIC, &time);
  return static_cast<double>(time.tv_sec) + static_cast<double>(time.tv_nsec) * 1e-9;
}

// The settings with which the camera is delivered. Never call Upgrade, RollBack or SetLaserCurrent here: they change
// the camera itself. Exposure and projector stay as the camera has them.
rospider_camera_result set_up(dts::Aurora900& device, rospider_camera_lens* lens, char* error) {
  std::vector<std::tuple<dt::FrameMode, dt::FrameMode, dt::FrameMode>> modes;
  if (const int code = device.GetSupportedFrameMode(modes)) return failed("list the picture sizes", code, error);
  const auto mode = std::find_if(modes.begin(), modes.end(),
                                 [](const auto& m) { return std::get<1>(m) == dt::FrameMode::kRes640x400RgbYuv; });
  if (mode == modes.end()) return report(ROSPIDER_CAMERA_FAILED, "The camera has no pictures of 640 by 400", error);
  if (const int code = device.SetMode(std::get<0>(*mode), std::get<1>(*mode), std::get<2>(*mode))) {
    return failed("choose the picture size", code, error);
  }
  if (const int code = device.SetRemoveFilterSize(kSpeckSize)) return failed("set the noise filter", code, error);
  device.DepthCorrection(true);
  if (const int code = device.SwitchAlignedMode(true)) return failed("lay depth over color", code, error);
  if (const int code = device.FilterOutRangeDepthMap(kNearest, kFarthest)) return failed("set the range", code, error);
  if (const int code = device.SetIrFps(kRate)) return failed("set the rate", code, error);

  dt::Intrinsic infrared{};
  dt::Intrinsic color{};
  dt::Extrinsic between{};
  if (const int code = device.GetCameraParameters(infrared, color, between))
    return failed("read the lens", code, error);
  *lens = {color.focal_length[0], color.focal_length[1], color.principal_point[0], color.principal_point[1], {}};
  std::copy_n(color.distortion_coeffs, 5, lens->distortion);
  return ROSPIDER_CAMERA_OK;
}

rospider_camera_result open_camera(rospider_camera** out, rospider_camera_lens* lens, char* error) {
  return guarded(error, [&] {
    dts::DeviceManager::SetLogLevel(dts::kLogLevelError);  // as delivered it prints the serial number
    const auto manager = dts::DeviceManager::GetInstance();
    std::vector<dt::DeviceInformation> found;
    if (const int code = manager->GetDeviceList(found)) return failed("look for the camera", code, error);
    if (found.empty()) return report(ROSPIDER_CAMERA_MISSING, "The camera is not connected", error);
    auto camera = std::make_unique<rospider_camera>();
    camera->device = std::dynamic_pointer_cast<dts::Aurora900>(manager->CreateDevice(found.front()));
    if (!camera->device) return report(ROSPIDER_CAMERA_FAILED, "The camera is of another kind", error);
    if (const int code = camera->device->Open()) {
      camera->device->Close();
      return failed("open the camera", code, error);
    }
    const auto result = set_up(*camera->device, lens, error);
    if (result != ROSPIDER_CAMERA_OK) {
      camera->device->Close();
      return result;
    }
    *out = camera.release();
    return ROSPIDER_CAMERA_OK;
  });
}

void stop_camera(rospider_camera* camera) {
  char error[ROSPIDER_CAMERA_ERROR_SIZE];
  (void)guarded(error, [&] {
    if (camera->stream != nullptr) {
      camera->stream->Stop();
      camera->device->DestroyStream(camera->stream);
      camera->stream = nullptr;
    }
    return ROSPIDER_CAMERA_OK;
  });
}

rospider_camera_result start_camera(rospider_camera* camera, char* error) {
  const auto result = guarded(error, [&] {
    if (const int code = camera->device->CreateStream(camera->stream, {dts::kRgbdIr})) {
      camera->stream = nullptr;
      return failed("prepare the pictures", code, error);
    }
    if (const int code = camera->stream->Start()) return failed("start the pictures", code, error);
    return ROSPIDER_CAMERA_OK;
  });
  if (result != ROSPIDER_CAMERA_OK) stop_camera(camera);
  return result;
}

std::string describe(const dts::StreamFrames& frames) {
  std::string text;
  for (const auto& frame : frames.frame_ptr) {
    if (!frame) continue;
    text += " kind " + std::to_string(static_cast<int>(frame->frame_type)) + ", " + std::to_string(frame->cols) +
            " by " + std::to_string(frame->rows) + ", " + std::to_string(frame->size) + " bytes;";
  }
  return text.empty() ? " none" : text;
}

rospider_camera_result next_set(rospider_camera* camera, int32_t wait_ms, rospider_camera_set* set, char* error) {
  return guarded(error, [&] {
    dts::StreamFrames frames{};
    const int code = camera->stream->GetFrames(frames, static_cast<uint32_t>(wait_ms));
    // The library's own time is the computer's calendar clock at this moment, in whole milliseconds. This one never
    // jumps. ponytail: exposure and transfer are not taken off; subtract them once they have been measured.
    const double taken = now();
    if (code == kCameraGone) return report(ROSPIDER_CAMERA_MISSING, "The camera was unplugged", error);
    if (std::find(kNothingYet.begin(), kNothingYet.end(), code) != kNothingYet.end())
      return ROSPIDER_CAMERA_NOTHING_YET;
    if (code != 0) return failed("fetch the pictures", code, error);
    camera->color.reset();
    camera->depth.reset();
    camera->facts = frames.extra_info;
    for (const auto& frame : frames.frame_ptr) {
      if (!frame || !frame->data || frame->cols != kWidth || frame->rows != kHeight) continue;
      if (frame->frame_type == dt::kRgbFrame && frame->size == kPixels * 3 / 2) camera->color = frame->data;
      if (frame->frame_type == dt::kDepthFrame && frame->size == kPixels * 2) camera->depth = frame->data;
    }
    if (!camera->color || !camera->depth) {
      if (++camera->unusable < kMostUnusable) return ROSPIDER_CAMERA_NOTHING_YET;
      return report(ROSPIDER_CAMERA_FAILED, "The camera sends other pictures than expected:" + describe(frames), error);
    }
    camera->unusable = 0;
    *set = {taken, kWidth, kHeight, static_cast<const uint8_t*>(camera->color.get()),
            static_cast<const uint16_t*>(camera->depth.get())};
    return ROSPIDER_CAMERA_OK;
  });
}

void close_camera(rospider_camera* camera) {
  char error[ROSPIDER_CAMERA_ERROR_SIZE];
  (void)guarded(error, [&] {
    camera->device->Close();
    return ROSPIDER_CAMERA_OK;
  });
  delete camera;
}

const rospider_camera_adapter adapter = {
    ROSPIDER_CAMERA_ABI_VERSION, open_camera, start_camera, next_set, stop_camera, close_camera};

}  // namespace

extern "C" const rospider_camera_adapter* rospider_camera_adapter_v1(void) { return &adapter; }

extern "C" int32_t rospider_camera_facts_v1(const rospider_camera* camera, rospider_camera_facts* facts) {
  if (!camera->facts) return 0;
  *facts = {camera->facts->rgb_exposure, camera->facts->capture_timestamp};
  return 1;
}
