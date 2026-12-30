// Makes the parts of an answer from a set of pictures, each at most once for each set.
#pragma once

#include <map>
#include <memory>
#include <nlohmann/json.hpp>
#include <string>
#include <utility>
#include <vector>

#include "picture.hpp"
#include "rospider_compute.h"
#include "watch.hpp"

namespace rospider::camera {

struct Part {
  nlohmann::ordered_json about;  // the entry in `parts`, without the lens
  std::shared_ptr<const Bytes> bytes;
};

class Renderer {
 public:
  Renderer(Watch& watch, bool processor_only);
  ~Renderer();
  Renderer(const Renderer&) = delete;
  Renderer& operator=(const Renderer&) = delete;

  static bool offers(const std::string& kind, const std::string& form);
  // Throws std::runtime_error when a library fails.
  const Part& part(uint64_t number, const PictureSet& set, const std::string& kind, const std::string& form);

 private:
  Part make(const PictureSet& set, const std::string& kind, const std::string& form);
  Part features(const PictureSet& set);

  Watch& watch_;
  bool processor_only_;
  rc_context* compute_ = nullptr;  // opened with the first request for features
  uint64_t number_ = 0;
  std::map<std::pair<std::string, std::string>, Part> made_;
};

}  // namespace rospider::camera
