// One exposure as every source delivers it, and the forms in which it is handed out.
#pragma once

#include <array>
#include <chrono>
#include <cstdint>
#include <memory>
#include <optional>
#include <stdexcept>
#include <vector>

namespace hexodus::camera {

using Bytes = std::vector<uint8_t>;

// Seconds on the robot's never-jumping clock, the same as time.monotonic() in Python.
inline double now() {
  return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

struct Lens {
  double fx = 0;
  double fy = 0;
  double cx = 0;
  double cy = 0;
  std::array<double, 5> distortion{};
};

// What the maker's library says of a set, passed on as it is: the units are not known.
struct LibraryFacts {
  int64_t rgb_exposure = 0;
  uint64_t capture_timestamp = 0;
};

// Color and depth show the same view and are equally large. Width and height are even. Depth lies where a lens without
// distortion would show it, also when the color picture is distorted.
struct PictureSet {
  double taken = 0;  // on the clock of now()
  int width = 0;
  int height = 0;
  Bytes color;  // NV12: the brightness of every pixel, then Cb and Cr of every four. Full range, as in JPEG
  Bytes depth;  // 16 bits a pixel, little endian, millimeters; 0 is "no value"
  Lens lens;    // of the color picture; without its distortion that of the depth picture
  std::optional<LibraryFacts> facts;

  [[nodiscard]] std::size_t pixels() const {
    return static_cast<std::size_t>(width) * static_cast<std::size_t>(height);
  }
};
using Set = std::shared_ptr<const PictureSet>;

constexpr int kMaxSide = 4096;
// Even, within bounds, and with as many bytes as the size says.
bool well_formed(const PictureSet& set);

// They throw std::runtime_error when the library behind them fails.
Bytes to_rgb(const PictureSet& set);
Bytes to_jpeg(const PictureSet& set);
Bytes depth_to_png(const PictureSet& set);  // 16 bits gray

// The brightness and color of a JPEG with 4:2:0 color, without a conversion. Fills width, height and color.
void from_jpeg(const Bytes& jpeg, PictureSet& set);

}  // namespace hexodus::camera
