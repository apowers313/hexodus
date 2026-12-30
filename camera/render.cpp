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

// Every kind and form.
constexpr std::array<std::pair<std::string_view, std::string_view>, 6> kOffers{{
    {"color", "raw"},
    {"color", "jpeg"},
    {"gray", "raw"},
    {"depth", "raw"},
    {"depth", "png"},
    {"features", "table"},
}};

}  // namespace

bool offers(const std::string& kind, const std::string& form) {
  return std::find(kOffers.begin(), kOffers.end(), std::pair<std::string_view, std::string_view>(kind, form)) !=
         kOffers.end();
}

const Part& Renderer::part(uint64_t number, const PictureSet& set, const std::string& kind, const std::string& form) {
  auto& made = made_[number];
  if (made_.size() > 2) made_.erase(made_.begin()->first == number ? std::next(made_.begin()) : made_.begin());
  const auto key = std::pair(kind, form);
  if (const auto found = made.find(key); found != made.end()) return found->second;
  Bytes bytes;
  if (kind == "color") {
    bytes = form == "raw" ? to_rgb(set) : to_jpeg(set);
  } else if (kind == "gray") {
    bytes.assign(set.color.begin(), set.color.begin() + static_cast<std::ptrdiff_t>(set.pixels()));
  } else {
    bytes = form == "raw" ? set.depth : depth_to_png(set);
  }
  Part part{{{"kind", kind}, {"as", form}, {"width", set.width}, {"height", set.height}, {"bytes", bytes.size()}},
            std::make_shared<const Bytes>(std::move(bytes))};
  return made.emplace(key, std::move(part)).first->second;
}

Features::Features(Watch& watch, bool processor_only)
    : watch_(watch), processor_only_(processor_only), thread_([this] { run(); }) {}

Features::~Features() {
  {
    const std::lock_guard lock(mutex_);
    end_ = true;
  }
  wake_.notify_all();
  thread_.join();
}

void Features::compute(uint64_t number, const Set& set) {
  {
    const std::lock_guard lock(mutex_);
    if (next_) return;
    next_number_ = number;
    next_ = set;
  }
  wake_.notify_all();
}

Features::Result Features::latest() const {
  const std::lock_guard lock(mutex_);
  return latest_;
}

void Features::run() {
  std::unique_lock lock(mutex_);
  while (true) {
    wake_.wait(lock, [this] { return end_ || next_; });
    if (end_) break;
    Result result{next_number_, next_, {}, {}};
    lock.unlock();
    try {
      result.part = make(*result.set);
    } catch (const std::exception& error) {
      (void)std::fprintf(stderr, "%s\n", error.what());
      result.error = error.what();
    }
    lock.lock();
    latest_ = std::move(result);
    next_.reset();
    event_.set();
  }
  rc_close(compute_);
}

Part Features::make(const PictureSet& set) {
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
