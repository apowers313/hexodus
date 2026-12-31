// Where pictures come from. A source is started when it is made and stopped when it is destroyed.
#pragma once

#include <functional>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>

#include "picture.hpp"

namespace rospider::camera {

// Readers get `code`, one of errors.hpp, until pictures come again. The text goes to the log and to the reader.
struct SourceError : std::runtime_error {
  SourceError(std::string_view error_code, const std::string& text) : std::runtime_error(text), code(error_code) {}
  std::string_view code;
};

class Source {
 public:
  Source() = default;
  virtual ~Source() = default;
  Source(const Source&) = delete;
  Source& operator=(const Source&) = delete;
  // The next set, or null when none came within `seconds`. Throws SourceError when the camera has gone.
  virtual Set next(double seconds) = 0;
};

using MakeSource = std::function<std::unique_ptr<Source>()>;  // throws SourceError

std::unique_ptr<Source> open_recorded(const std::string& folder);
std::unique_ptr<Source> open_simulated(const std::string& folder);
std::unique_ptr<Source> open_aurora930(const std::string& library_folder,
                                       const std::string& usb_devices = "/sys/bus/usb/devices");

}  // namespace rospider::camera
