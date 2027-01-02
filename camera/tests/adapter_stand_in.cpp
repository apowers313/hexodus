// Plays the adapter for the Aurora 930. The file "camera" in the folder CAMERA_STAND_IN says what it does: "works",
// "missing" (as if unplugged) or "silent" (no more sets).
#include <time.h>

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <string>
#include <vector>

#include "../sources/aurora930/adapter.h"

struct rospider_camera {
  std::vector<uint8_t> color = std::vector<uint8_t>(static_cast<std::size_t>(64 * 48 * 3 / 2), 128);
  std::vector<uint16_t> depth = std::vector<uint16_t>(static_cast<std::size_t>(64 * 48), 1234);
};

namespace {

std::string mode() {
  const char* const folder = std::getenv("CAMERA_STAND_IN");  // NOLINT(concurrency-mt-unsafe)
  std::string word;
  std::ifstream(std::string(folder != nullptr ? folder : ".") + "/camera") >> word;
  return word;
}

rospider_camera_result missing(char* error) {
  (void)std::snprintf(error, ROSPIDER_CAMERA_ERROR_SIZE, "The camera is not connected");
  return ROSPIDER_CAMERA_MISSING;
}

void note(const char* what) { (void)std::fprintf(stderr, "stand-in: %s\n", what); }

rospider_camera_result open_camera(rospider_camera** camera, rospider_camera_lens* lens, char* error) {
  if (mode() == "missing") return missing(error);
  *lens = {50, 51, 32, 24, {0.1, 0.2, 0.3, 0.4, 0.5}};
  *camera = new rospider_camera;
  return ROSPIDER_CAMERA_OK;
}

rospider_camera_result start(rospider_camera* /*camera*/, char* /*error*/) {
  note("start");
  return ROSPIDER_CAMERA_OK;
}

rospider_camera_result next_set(rospider_camera* camera, int32_t wait_ms, rospider_camera_set* set, char* error) {
  const std::string now = mode();
  if (now == "missing") return missing(error);
  const long wait = now == "silent" ? wait_ms : 50;  // NOLINT(google-runtime-int)
  const timespec pause{0, wait * 1000000};
  (void)nanosleep(&pause, nullptr);
  if (now == "silent") return ROSPIDER_CAMERA_NOTHING_YET;
  timespec time{};
  (void)clock_gettime(CLOCK_MONOTONIC, &time);
  *set = {static_cast<double>(time.tv_sec) + static_cast<double>(time.tv_nsec) * 1e-9, 64, 48, camera->color.data(),
          camera->depth.data()};
  return ROSPIDER_CAMERA_OK;
}

void stop(rospider_camera* /*camera*/) { note("stop"); }
void close_camera(rospider_camera* camera) {
  note("close");
  delete camera;
}

const rospider_camera_adapter adapter = {ROSPIDER_CAMERA_ABI_VERSION, open_camera, start, next_set, stop, close_camera};

}  // namespace

extern "C" const rospider_camera_adapter* rospider_camera_adapter_v1(void) { return &adapter; }

#ifndef BEFORE_FACTS
extern "C" int32_t rospider_camera_facts_v1(const rospider_camera* /*camera*/, rospider_camera_facts* facts) {
  *facts = {1234, 18446744073709551615U};
  return 1;
}
#endif
