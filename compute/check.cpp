// hexodus-compute-check [--cuda] [--write] FOLDER: computes the features of every picture (*.pgm) in the folder and
// compares them with the stored ones (*.txt), byte for byte. Where a CUDA part and a graphics processor are found, its
// results are compared too; with --cuda it is a failure when they are not found. --write stores the results of the
// processor. Ends with 0 when all are equal.
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <sstream>
#include <string>
#include <vector>

#include "hexodus_compute.h"

namespace {

constexpr int kMaxCount = 500;
constexpr float kThreshold = 20.0F;
constexpr int kRuns = 20;

struct Picture {
  int width = 0;
  int height = 0;
  std::string data;
};

bool read_picture(const std::filesystem::path& path, Picture& picture) {
  std::ifstream file(path, std::ios::binary);
  std::string kind;
  int most = 0;
  if (!(file >> kind >> picture.width >> picture.height >> most) || kind != "P5" || most != 255) return false;
  file.get();
  picture.data.assign(std::istreambuf_iterator<char>(file), {});
  return picture.width > 0 && picture.height > 0 &&
         picture.data.size() == static_cast<std::size_t>(picture.width) * static_cast<std::size_t>(picture.height);
}

// One line a corner: x y score angle size descriptor
std::string as_text(const std::vector<hexodus_compute_feature>& features) {
  std::string text;
  for (const auto& feature : features) {
    std::array<char, 100> line{};
    const int length = std::snprintf(line.data(), line.size(), "%.0f %.0f %.0f %.9g %.0f ", feature.x, feature.y,
                                     feature.score, feature.angle, feature.size);
    text.append(line.data(), static_cast<std::size_t>(length));
    for (const auto byte : feature.descriptor) {
      constexpr std::array<char, 17> digits{"0123456789abcdef"};
      text += digits.at(byte >> 4U);
      text += digits.at(byte & 15U);
    }
    text += '\n';
  }
  return text;
}

// Best of several runs, in milliseconds.
bool compute(hexodus_compute_context* context, const Picture& picture, std::vector<hexodus_compute_feature>& features,
             double& milliseconds) {
  const hexodus_compute_gray8 gray{reinterpret_cast<const uint8_t*>(picture.data.data()), picture.width, picture.height,
                                   picture.width};
  const hexodus_compute_features_options options{kMaxCount, kThreshold};
  milliseconds = 1e9;
  for (int i = 0; i < kRuns; ++i) {
    features.assign(kMaxCount, hexodus_compute_feature{});
    int32_t count = 0;
    const auto start = std::chrono::steady_clock::now();
    if (hexodus_compute_features(context, &gray, &options, features.data(), kMaxCount, &count) != HEXODUS_COMPUTE_OK)
      return false;
    const std::chrono::duration<double, std::milli> took = std::chrono::steady_clock::now() - start;
    milliseconds = std::min(milliseconds, took.count());
    features.resize(static_cast<std::size_t>(count));
  }
  return true;
}

int run(const std::filesystem::path& folder, bool need_cuda, bool write) {
  hexodus_compute_context* cpu = nullptr;
  if (hexodus_compute_open(HEXODUS_COMPUTE_CPU, &cpu) != HEXODUS_COMPUTE_OK) return 1;
  hexodus_compute_context* cuda = nullptr;
  if (hexodus_compute_open(HEXODUS_COMPUTE_CUDA, &cuda) != HEXODUS_COMPUTE_OK) {
    std::printf("Without CUDA: %s\n", hexodus_compute_last_error(nullptr));
    if (need_cuda) return 1;
  }
  std::vector<std::filesystem::path> paths;
  for (const auto& entry : std::filesystem::directory_iterator(folder)) {
    if (entry.path().extension() == ".pgm") paths.push_back(entry.path());
  }
  std::sort(paths.begin(), paths.end());
  bool good = !paths.empty();
  if (!good) std::printf("There is no picture in %s\n", folder.c_str());
  for (auto path : paths) {
    const std::string name = path.filename().string();
    Picture picture;
    std::vector<hexodus_compute_feature> expected;
    double milliseconds = 0;
    if (!read_picture(path, picture) || !compute(cpu, picture, expected, milliseconds)) {
      std::printf("%s: cannot be read or computed\n", name.c_str());
      good = false;
      continue;
    }
    const std::string text = as_text(expected);
    path.replace_extension(".txt");
    if (write) std::ofstream(path) << text;
    std::stringstream stored;
    stored << std::ifstream(path).rdbuf();
    const bool as_stored = stored.str() == text;
    good = good && as_stored;
    std::printf("%s: %zu corners, processor %.2f ms, %s\n", name.c_str(), expected.size(), milliseconds,
                as_stored ? "as stored" : "NOT AS STORED");
    if (cuda == nullptr) continue;
    std::vector<hexodus_compute_feature> features;
    const bool done = compute(cuda, picture, features, milliseconds);
    if (std::strcmp(hexodus_compute_backend_name(cuda), "cuda") != 0) {
      std::printf("%s: CUDA failed: %s\n", name.c_str(), hexodus_compute_last_error(cuda));
      good = false;
      continue;
    }
    // Compared as text, which shows every field exactly.
    const bool same = done && as_text(features) == text;
    good = good && same;
    std::printf("%s: CUDA %.2f ms, %s\n", name.c_str(), milliseconds, same ? "the same" : "DIFFERENT");
  }
  hexodus_compute_close(cuda);
  hexodus_compute_close(cpu);
  return good ? 0 : 1;
}

}  // namespace

int main(int argc, char** argv) {
  try {
    bool need_cuda = false;
    bool write = false;
    std::string folder;
    for (int i = 1; i < argc; ++i) {
      const std::string argument = argv[i];
      if (argument == "--cuda") {
        need_cuda = true;
      } else if (argument == "--write") {
        write = true;
      } else {
        folder = argument;
      }
    }
    if (folder.empty()) {
      (void)std::fputs("Usage: hexodus-compute-check [--cuda] [--write] FOLDER\n", stderr);
      return 2;
    }
    return run(folder, need_cuda, write);
  } catch (const std::exception& error) {
    (void)std::fprintf(stderr, "hexodus-compute-check: %s\n", error.what());
    return 1;
  }
}
