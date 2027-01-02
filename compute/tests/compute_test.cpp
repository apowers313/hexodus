#define DOCTEST_CONFIG_IMPLEMENT_WITH_MAIN
#include <doctest.h>

#include <algorithm>
#include <bit>
#include <cmath>
#include <iterator>
#include <limits>
#include <string>
#include <vector>

#include "hexodus_compute.h"

static_assert(sizeof(hexodus_compute_feature) == 40);

namespace {

struct Context {
  explicit Context(hexodus_compute_backend wanted) {
    REQUIRE(hexodus_compute_open(wanted, &get) == HEXODUS_COMPUTE_OK);
  }
  ~Context() { hexodus_compute_close(get); }
  Context(const Context&) = delete;
  Context& operator=(const Context&) = delete;
  hexodus_compute_context* get = nullptr;
};

struct Picture {
  Picture(int w, int h, uint8_t value)
      : width(w), height(h), data(static_cast<std::size_t>(w) * static_cast<std::size_t>(h), value) {}
  uint8_t& at(int x, int y) {
    return data.at(static_cast<std::size_t>(y) * static_cast<std::size_t>(width) + static_cast<std::size_t>(x));
  }
  [[nodiscard]] hexodus_compute_gray8 view() const { return {data.data(), width, height, width}; }
  int width, height;
  std::vector<uint8_t> data;
};

// A bright square on dark ground, with a little texture so that descriptors differ.
Picture square() {
  Picture picture(120, 100, 0);
  for (int y = 0; y < picture.height; ++y) {
    for (int x = 0; x < picture.width; ++x) {
      const bool inside = x >= 40 && x < 80 && y >= 35 && y < 65;
      picture.at(x, y) = static_cast<uint8_t>((inside ? 180 : 40) + (x * 7 + y * 13) % 5);
    }
  }
  return picture;
}

std::vector<hexodus_compute_feature> features(hexodus_compute_context* context, const hexodus_compute_gray8& picture,
                                              int max_count = 100, float threshold = 20.0F) {
  const hexodus_compute_features_options options{max_count, threshold};
  std::vector<hexodus_compute_feature> found(static_cast<std::size_t>(max_count));
  int32_t count = -1;
  REQUIRE(hexodus_compute_features(context, &picture, &options, found.data(), max_count, &count) == HEXODUS_COMPUTE_OK);
  found.resize(static_cast<std::size_t>(count));
  return found;
}

bool same(const std::vector<hexodus_compute_feature>& a, const std::vector<hexodus_compute_feature>& b) {
  return std::equal(a.begin(), a.end(), b.begin(), b.end(),
                    [](const hexodus_compute_feature& p, const hexodus_compute_feature& q) {
                      return p.x == q.x && p.y == q.y && p.score == q.score && p.angle == q.angle && p.size == q.size &&
                             std::equal(std::begin(p.descriptor), std::end(p.descriptor), std::begin(q.descriptor));
                    });
}

int bits_apart(const hexodus_compute_feature& a, const hexodus_compute_feature& b) {
  int sum = 0;
  for (std::size_t i = 0; i < sizeof(a.descriptor); ++i) {
    sum += std::popcount(static_cast<unsigned>(a.descriptor[i] ^ b.descriptor[i]));
  }
  return sum;
}

}  // namespace

TEST_SUITE("processor") {
  TEST_CASE("the corners of a square are found, and nothing else") {
    const Context context(HEXODUS_COMPUTE_CPU);
    const Picture picture = square();
    const auto found = features(context.get, picture.view());
    REQUIRE(found.size() >= 4);
    for (const auto& [x, y] : std::vector<std::pair<float, float>>{{40, 35}, {79, 35}, {40, 64}, {79, 64}}) {
      float nearest = 1000;
      for (const auto& feature : found) nearest = std::min(nearest, std::hypot(feature.x - x, feature.y - y));
      CHECK(nearest <= 3);
    }
    for (const auto& feature : found) {
      CHECK(std::min(std::abs(feature.x - 40), std::abs(feature.x - 79)) <= 3);
      CHECK(std::min(std::abs(feature.y - 35), std::abs(feature.y - 64)) <= 3);
      CHECK(feature.score >= 130);
      CHECK(feature.size == 31);
    }
    // The upper left corner has its bright side to the lower right: about 45 degrees with y downward.
    for (const auto& feature : found) {
      if (feature.x < 60 && feature.y < 50) CHECK(feature.angle == doctest::Approx(0.785).epsilon(0.3));
    }
  }

  TEST_CASE("best first, at most as many as asked, the same each time") {
    const Context context(HEXODUS_COMPUTE_CPU);
    const Picture picture = square();
    const auto all = features(context.get, picture.view());
    for (std::size_t i = 1; i < all.size(); ++i) CHECK(all[i - 1].score >= all[i].score);
    const auto two = features(context.get, picture.view(), 2);
    REQUIRE(two.size() == 2);
    CHECK(same(two, {all[0], all[1]}));
  }

  TEST_CASE("a picture turned by a quarter gives the same descriptors, turned angles") {
    const Context context(HEXODUS_COMPUTE_CPU);
    Picture picture = square();
    Picture turned(picture.height, picture.width, 0);
    for (int y = 0; y < picture.height; ++y) {
      for (int x = 0; x < picture.width; ++x) {
        turned.at(picture.height - 1 - y, x) = picture.at(x, y);
      }
    }
    const auto before = features(context.get, picture.view());
    const auto after = features(context.get, turned.view());
    int compared = 0;
    for (const auto& a : before) {
      for (const auto& b : after) {
        if (b.x != static_cast<float>(picture.height - 1) - a.y || b.y != a.x) continue;
        ++compared;
        CHECK(bits_apart(a, b) <= 16);  // of 160; two unrelated ones differ in about 80
        CHECK(std::cos(b.angle - a.angle - 1.5708F) == doctest::Approx(1).epsilon(0.05));
      }
    }
    CHECK(compared >= 2);
  }

  TEST_CASE("gaps between the rows are not read as picture") {
    const Context context(HEXODUS_COMPUTE_CPU);
    Picture picture = square();
    const int stride = picture.width + 9;
    Picture wide(stride, picture.height, 255);
    for (int y = 0; y < picture.height; ++y) {
      for (int x = 0; x < picture.width; ++x) wide.at(x, y) = picture.at(x, y);
    }
    const auto narrow = features(context.get, picture.view());
    CHECK(same(narrow, features(context.get, {wide.data.data(), picture.width, picture.height, stride})));
  }

  TEST_CASE("flat and tiny pictures have no corners") {
    const Context context(HEXODUS_COMPUTE_CPU);
    CHECK(features(context.get, Picture(120, 100, 77).view()).empty());
    CHECK(features(context.get, Picture(1, 1, 77).view()).empty());
    CHECK(features(context.get, Picture(32, 200, 77).view()).empty());
  }

  TEST_CASE("wrong arguments are refused with a reason") {
    const Context context(HEXODUS_COMPUTE_CPU);
    const Picture picture = square();
    const hexodus_compute_gray8 good = picture.view();
    const hexodus_compute_features_options options{10, 20.0F};
    std::vector<hexodus_compute_feature> found(10);
    int32_t count = 7;
    const auto status = [&](const hexodus_compute_gray8& p, const hexodus_compute_features_options& o,
                            int32_t capacity = 10) {
      return hexodus_compute_features(context.get, &p, &o, found.data(), capacity, &count);
    };
    CHECK(status({nullptr, 120, 100, 120}, options) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(std::string(hexodus_compute_last_error(context.get)).find("picture") != std::string::npos);
    CHECK(count == 0);
    CHECK(status({good.data, 0, 100, 120}, options) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(status({good.data, 120, -1, 120}, options) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(status({good.data, 120, 100, 119}, options) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(status({good.data, 20000, 100, 20000}, options) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(status(good, {0, 20.0F}) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(status(good, {10, 0.0F}) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(status(good, {10, 256.0F}) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(status(good, {10, std::numeric_limits<float>::quiet_NaN()}) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(status(good, options, -1) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(hexodus_compute_features(context.get, nullptr, &options, found.data(), 10, &count) ==
          HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(hexodus_compute_features(context.get, &good, nullptr, found.data(), 10, &count) ==
          HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(hexodus_compute_features(context.get, &good, &options, nullptr, 10, &count) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(hexodus_compute_features(context.get, &good, &options, found.data(), 10, nullptr) ==
          HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(hexodus_compute_features(nullptr, &good, &options, found.data(), 10, &count) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(hexodus_compute_open(HEXODUS_COMPUTE_CPU, nullptr) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(status(good, options, 3) == HEXODUS_COMPUTE_OK);
    CHECK(count == 3);
    CHECK(std::string(hexodus_compute_last_error(context.get)).empty());  // the old mistakes are forgotten
    CHECK(status(good, options, 0) == HEXODUS_COMPUTE_OK);
    CHECK(count == 0);
    hexodus_compute_close(nullptr);
  }
}

TEST_SUITE("cuda-fails") {
  TEST_CASE("a failing graphics processor costs nothing but time, and the context stays on the processor") {
    const Context any(HEXODUS_COMPUTE_ANY);
    const Context cpu(HEXODUS_COMPUTE_CPU);
    CHECK(std::string(hexodus_compute_backend_name(any.get)) == "cuda");
    CHECK(std::string(hexodus_compute_backend_name(cpu.get)) == "cpu");
    const Picture picture = square();
    const auto first = features(any.get, picture.view(), 50, 19.5F);
    REQUIRE(first.size() == 1);
    CHECK(first[0].x == 20);  // the threshold as a whole number, and the count
    CHECK(first[0].y == 50);
    for (int i = 0; i < 2; ++i) {
      const auto second = features(any.get, picture.view());
      const auto expected = features(cpu.get, picture.view());
      CHECK(same(second, expected));
      CHECK(std::string(hexodus_compute_backend_name(any.get)) == "cpu");
      CHECK(std::string(hexodus_compute_last_error(any.get)).find("fell off the bus") != std::string::npos);
    }
    // A refused call has a reason of its own and does not wipe out why the graphics processor is not used.
    const hexodus_compute_features_options wrong{0, 20.0F};
    const hexodus_compute_gray8 view = picture.view();
    int32_t count = 0;
    CHECK(hexodus_compute_features(any.get, &view, &wrong, nullptr, 0, &count) == HEXODUS_COMPUTE_BAD_ARGUMENT);
    CHECK(std::string(hexodus_compute_last_error(any.get)).find("max_count") != std::string::npos);
    (void)features(any.get, picture.view());
    CHECK(std::string(hexodus_compute_last_error(any.get)).find("fell off the bus") != std::string::npos);
  }
}

namespace {

void only_the_processor(const std::string& reason) {
  const Context any(HEXODUS_COMPUTE_ANY);
  CHECK(std::string(hexodus_compute_backend_name(any.get)) == "cpu");
  CHECK(std::string(hexodus_compute_last_error(any.get)).find(reason) != std::string::npos);
  CHECK_FALSE(features(any.get, square().view()).empty());
  hexodus_compute_context* cuda = nullptr;
  CHECK(hexodus_compute_open(HEXODUS_COMPUTE_CUDA, &cuda) == HEXODUS_COMPUTE_NOT_AVAILABLE);
  CHECK(cuda == nullptr);
  CHECK(std::string(hexodus_compute_last_error(nullptr)).find(reason) != std::string::npos);
}

}  // namespace

TEST_SUITE("cuda-absent") {
  TEST_CASE("without a graphics processor") { only_the_processor("no graphics processor"); }
}

TEST_SUITE("cuda-old") {
  TEST_CASE("with a CUDA part of another version") { only_the_processor("another version"); }
}
