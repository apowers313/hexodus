// Plays the folder described in README.md.
#include <algorithm>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <nlohmann/json.hpp>
#include <thread>

#include "../../lens_json.hpp"
#include "../../source.hpp"
#include "errors.hpp"

namespace rospider::camera {
namespace {

namespace fs = std::filesystem;

Bytes read(const fs::path& path) {
  std::ifstream file(path, std::ios::binary);
  if (!file) throw std::runtime_error("cannot be read");
  return {std::istreambuf_iterator<char>(file), {}};
}

class Recorded : public Source {
 public:
  explicit Recorded(const fs::path& folder) {
    fs::path at = folder / "recording.json";
    try {
      const auto about = nlohmann::json::parse(read(at));
      if (about.at("format").get<int>() != 1) throw std::runtime_error("this format is not known");
      const auto rate = about.at("rate").get<double>();
      if (!(rate > 0 && rate <= 60)) throw std::runtime_error("rate must be above 0 and at most 60");
      every_ = 1 / rate;
      lens_ = lens_from_json(about.at("lens"));
      at = folder;
      for (const auto& entry : fs::directory_iterator(folder)) {
        if (entry.path().extension() == ".jpg") pictures_.push_back(entry.path());
      }
      if (pictures_.empty()) throw std::runtime_error("there is no .jpg in it");
    } catch (const std::exception& error) {
      throw SourceError(error::sensor_missing, at.string() + ": " + error.what());
    }
    std::sort(pictures_.begin(), pictures_.end());
    due_ = now();
  }

  Set next(double seconds) override {
    const double wait = due_ - now();
    std::this_thread::sleep_for(std::chrono::duration<double>(std::clamp(wait, 0.0, seconds)));
    if (wait > seconds) return nullptr;
    fs::path path = pictures_[next_];
    next_ = (next_ + 1) % pictures_.size();
    auto set = std::make_shared<PictureSet>();
    try {
      from_jpeg(read(path), *set);
      path.replace_extension(".depth");
      set->depth = read(path);
      if (!well_formed(*set)) throw std::runtime_error("the depth picture has another size than the color picture");
    } catch (const std::exception& error) {
      throw SourceError(error::sensor_missing, path.string() + ": " + error.what());
    }
    set->lens = lens_;
    set->taken = now();
    due_ = std::max(due_ + every_, set->taken);
    return set;
  }

 private:
  double every_ = 0;
  double due_ = 0;
  Lens lens_;
  std::vector<fs::path> pictures_;
  std::size_t next_ = 0;
};

}  // namespace

std::unique_ptr<Source> open_recorded(const std::string& folder) { return std::make_unique<Recorded>(folder); }

}  // namespace rospider::camera
