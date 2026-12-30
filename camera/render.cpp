#include "render.hpp"

#include <algorithm>
#include <array>
#include <cstdio>
#include <cstring>
#include <stdexcept>

namespace rospider::camera {
namespace {

constexpr int kMaxFeatures = 500;
constexpr float kThreshold = 20.0F;
constexpr double kGpuLimit = 5;       // seconds for one computation
constexpr double kGpuOpenLimit = 20;  // the first contact with the graphics processor loads its firmware

// Every kind and form. A new computation is one more line here and one function below.
constexpr std::array<std::pair<std::string_view, std::string_view>, 6> kOffers{{
    {"color", "raw"},
    {"color", "jpeg"},
    {"gray", "raw"},
    {"depth", "raw"},
    {"depth", "png"},
    {"features", "table"},
}};

}  // namespace

Renderer::Renderer(Watch& watch, bool processor_only) : watch_(watch), processor_only_(processor_only) {}

Renderer::~Renderer() { rc_close(compute_); }

bool Renderer::offers(const std::string& kind, const std::string& form) {
  return std::find(kOffers.begin(), kOffers.end(), std::pair<std::string_view, std::string_view>(kind, form)) !=
         kOffers.end();
}

const Part& Renderer::part(uint64_t number, const PictureSet& set, const std::string& kind, const std::string& form) {
  if (number != number_) {
    made_.clear();
    number_ = number;
  }
  const auto key = std::pair(kind, form);
  const auto found = made_.find(key);
  return found != made_.end() ? found->second : made_.emplace(key, make(set, kind, form)).first->second;
}

Part Renderer::make(const PictureSet& set, const std::string& kind, const std::string& form) {
  if (kind == "features") return features(set);
  Bytes bytes;
  if (kind == "color") {
    bytes = form == "raw" ? to_rgb(set) : to_jpeg(set);
  } else if (kind == "gray") {
    bytes.assign(set.color.begin(), set.color.begin() + static_cast<std::ptrdiff_t>(set.pixels()));
  } else {
    bytes = form == "raw" ? set.depth : depth_to_png(set);
  }
  return {{{"kind", kind}, {"as", form}, {"width", set.width}, {"height", set.height}, {"bytes", bytes.size()}},
          std::make_shared<const Bytes>(std::move(bytes))};
}

Part Renderer::features(const PictureSet& set) {
  if (compute_ == nullptr) {
    const Watch::Limit limit(watch_, Watch::kGpu, kGpuOpenLimit);
    if (rc_open(processor_only_ ? RC_CPU : RC_ANY, &compute_) != RC_OK) {
      throw std::runtime_error(std::string("The compute library cannot start: ") + rc_last_error(nullptr));
    }
    (void)std::fprintf(stderr, "Features are computed by %s. %s\n", rc_backend_name(compute_), rc_last_error(compute_));
  }
  static_assert(sizeof(rc_feature) == 40);
  std::array<rc_feature, kMaxFeatures> found{};
  const rc_gray8 gray{set.color.data(), set.width, set.height, set.width};
  const rc_features_options options{kMaxFeatures, kThreshold};
  int32_t count = 0;
  const std::string before = rc_backend_name(compute_);
  {
    const Watch::Limit limit(watch_, Watch::kGpu, kGpuLimit);
    if (rc_features(compute_, &gray, &options, found.data(), kMaxFeatures, &count) != RC_OK) {
      throw std::runtime_error(std::string("The features cannot be computed: ") + rc_last_error(compute_));
    }
  }
  const std::string by = rc_backend_name(compute_);
  if (by != before) {
    (void)std::fprintf(stderr, "From now on features are computed by %s. %s\n", by.c_str(), rc_last_error(compute_));
  }
  Bytes bytes(static_cast<std::size_t>(count) * sizeof(rc_feature));
  if (count > 0) std::memcpy(bytes.data(), found.data(), bytes.size());
  auto columns = nlohmann::ordered_json::array();
  for (const char* const name : {"x", "y", "score", "angle", "size"})
    columns.push_back({{"name", name}, {"type", "f4"}});
  columns.push_back({{"name", "descriptor"}, {"type", "u1"}, {"count", sizeof(rc_feature::descriptor)}});
  return {{{"kind", "features"},
           {"as", "table"},
           {"rows", count},
           {"columns", std::move(columns)},
           {"by", by},
           {"bytes", bytes.size()}},
          std::make_shared<const Bytes>(std::move(bytes))};
}

}  // namespace rospider::camera
