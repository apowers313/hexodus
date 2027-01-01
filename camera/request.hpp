// One line from a reader (section 11.6; the messages are defined in client/src/hexodus/wire/messages/sensors.py).
#pragma once

#include <cstdint>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace hexodus::camera {

struct Request {
  std::vector<std::pair<std::string, std::string>> want;  // kind and form, in the order asked
  std::optional<uint64_t> after;
  std::optional<double> taken_after;
  int wait_ms = 500;
};

// The answer is a line with this code of errors.hpp.
struct Refusal : std::runtime_error {
  Refusal(std::string_view error_code, const std::string& text) : std::runtime_error(text), code(error_code) {}
  std::string_view code;
};

Request parse_request(std::string_view line);  // throws Refusal with bad_message

}  // namespace hexodus::camera
