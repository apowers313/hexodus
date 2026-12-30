#include "request.hpp"

#include <algorithm>
#include <array>
#include <nlohmann/json.hpp>

#include "errors.hpp"

namespace rospider::camera {
namespace {

using Json = nlohmann::ordered_json;

constexpr uint64_t kLargest = (1ULL << 53U) - 1;  // what JavaScript reads exactly
constexpr std::array<std::string_view, 4> kForms{"raw", "jpeg", "png", "table"};

[[noreturn]] void bad(const std::string& text) { throw Refusal(error::bad_message, text); }

uint64_t whole(const Json& value, uint64_t most, const char* name) {
  if (!value.is_number_unsigned() || value.get<uint64_t>() > most) {
    bad(std::string(name) + " must be a whole number from 0 to " + std::to_string(most));
  }
  return value.get<uint64_t>();
}

bool is_code(std::string_view text) {
  return !text.empty() && text.size() <= 40 && text[0] >= 'a' && text[0] <= 'z' &&
         std::all_of(text.begin(), text.end(),
                     [](char c) { return (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_'; });
}

}  // namespace

Request parse_request(std::string_view line) {
  Json message;
  try {
    message = Json::parse(line);
  } catch (const Json::exception&) {
    bad("this is not JSON");
  }
  if (!message.is_object()) bad("a request is an object");
  Request request;
  for (const auto& [name, value] : message.items()) {
    if (name == "want") {
      if (!value.is_object() || value.empty() || value.size() > 8) bad("want must name 1 to 8 kinds");
      for (const auto& [kind, form] : value.items()) {
        if (!is_code(kind) || !form.is_string() ||
            std::find(kForms.begin(), kForms.end(), form.get_ref<const std::string&>()) == kForms.end()) {
          bad("want must give a form for each kind: raw, jpeg, png or table");
        }
        request.want.emplace_back(kind, form.get<std::string>());
      }
    } else if (name == "after") {
      request.after = whole(value, kLargest, "after");
    } else if (name == "taken_after") {
      if (!value.is_number() || value.get<double>() < 0) bad("taken_after must be a time, 0 or more");
      request.taken_after = value.get<double>();
    } else if (name == "wait_ms") {
      request.wait_ms = static_cast<int>(whole(value, 10000, "wait_ms"));
    } else {
      bad("there is a field that is not known");
    }
  }
  if (request.want.empty()) bad("want is missing");
  if (request.after && request.taken_after) bad("give after or taken_after, not both");
  return request;
}

}  // namespace rospider::camera
