#define DOCTEST_CONFIG_IMPLEMENT_WITH_MAIN
#include <doctest.h>
#include <unistd.h>

#include <atomic>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <new>
#include <nlohmann/json.hpp>

#include "capture.hpp"
#include "errors.hpp"
#include "picture.hpp"
#include "request.hpp"
#include "watch.hpp"

using namespace hexodus::camera;
namespace error = hexodus::error;

namespace {

PictureSet flat(int width, int height, uint8_t y, uint8_t cb, uint8_t cr) {
  PictureSet set;
  set.width = width;
  set.height = height;
  set.color.assign(set.pixels(), y);
  for (std::size_t i = 0; i < set.pixels() / 4; ++i) {
    set.color.push_back(cb);
    set.color.push_back(cr);
  }
  set.depth.assign(set.pixels() * 2, 0);
  set.taken = now();
  return set;
}

// True once `condition` holds. False after a minute, which only ends a hang: no time here is a target.
template <typename Condition>
bool soon(Condition condition) {
  for (const double until = now() + 60; now() < until;) {
    if (condition()) return true;
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
  }
  return false;
}

struct Script {  // what the source of the tests does, and what was done to it
  std::atomic<bool> plugged = true;
  std::atomic<int> opened = 0;
  std::atomic<int> closed = 0;
};

class Scripted : public Source {
 public:
  explicit Scripted(Script& script) : script_(script) {
    if (!script_.plugged) throw SourceError(error::sensor_missing, "not plugged in");
    ++script_.opened;
  }
  ~Scripted() override { ++script_.closed; }
  Set next(double /*seconds*/) override {
    std::this_thread::sleep_for(std::chrono::milliseconds(10));
    if (!script_.plugged) throw SourceError(error::sensor_missing, "unplugged");
    return std::make_shared<PictureSet>(flat(16, 16, 1, 128, 128));
  }

 private:
  Script& script_;
};

}  // namespace

TEST_CASE("requests are read as the examples in contracts/ say") {
  std::ifstream file(std::filesystem::path(HEXODUS_ROOT) / "contracts/examples/sensors.in.json");
  const auto examples = nlohmann::ordered_json::parse(file).at("examples");
  CHECK(examples.size() > 8);
  for (const auto& example : examples) {
    CAPTURE(example.at("name").get<std::string>());
    const std::string line =
        example.contains("text") ? example.at("text").get<std::string>() : example.at("message").dump();
    std::string code;
    try {
      (void)parse_request(line);
    } catch (const Refusal& refusal) {
      code = refusal.code;
    }
    CHECK(code == (example.at("error").is_null() ? "" : example.at("error").get<std::string>()));
  }
}

TEST_CASE("the fields of a request") {
  const auto request = parse_request(R"({"want":{"gray":"raw","color":"jpeg"},"after":412,"wait_ms":20})");
  REQUIRE(request.want.size() == 2);
  CHECK(request.want[0] == std::pair<std::string, std::string>("gray", "raw"));  // the order asked
  CHECK(request.after == 412);
  CHECK(request.wait_ms == 20);
  CHECK(parse_request(R"({"want":{"gray":"raw"},"taken_after":5})").taken_after == 5.0);
  CHECK(parse_request(R"({"want":{"gray":"raw"}})").wait_ms == 500);
  for (const char* const line :
       {R"({"want":{"gray":"raw"},"after":null})", R"({"want":{"gray":"raw"},"after":-1})", R"([])", R"(5)", "",
        R"({"want":{"gray":"raw"},"after":9007199254740992})", R"({"want":{"gray":"raw"},"wait_ms":true})",
        R"({"want":{"gray":"raw"},"taken_after":1e999})", R"({"want":{"Gray":"raw"}})", R"({"want":["gray"]})",
        R"({"want":{"gray":"raw"},"taken_after":"5"})", "{\"want\":{\"gray\":\"raw\"},\"\xff\":1}",
        R"({"want":{"a":"raw","b":"raw","c":"raw","d":"raw","e":"raw","f":"raw","g":"raw","h":"raw","i":"raw"}})"}) {
    CAPTURE(line);
    CHECK_THROWS_AS((void)parse_request(line), Refusal);
  }
  CHECK_THROWS_AS((void)parse_request(std::string(4000, '[')), Refusal);
}

TEST_CASE("colors are those of JPEG, with the full range") {
  struct Color {
    uint8_t y, cb, cr;
    int red, green, blue;
  };
  for (const auto& [y, cb, cr, red, green, blue] : std::vector<Color>{{0, 128, 128, 0, 0, 0},
                                                                      {255, 128, 128, 255, 255, 255},
                                                                      {76, 85, 255, 254, 0, 0},
                                                                      {149, 43, 21, 0, 255, 0}}) {
    const auto rgb = to_rgb(flat(18, 10, y, cb, cr));
    REQUIRE(rgb.size() == 18 * 10 * 3);
    CHECK(std::abs(rgb[0] - red) <= 2);
    CHECK(std::abs(rgb[1] - green) <= 2);
    CHECK(std::abs(rgb[2] - blue) <= 2);
    CHECK(std::equal(rgb.begin(), rgb.end() - 3, rgb.begin() + 3));
  }
}

TEST_CASE("a JPEG gives back nearly the same brightness and color") {
  PictureSet set = flat(64, 48, 0, 90, 170);
  for (std::size_t i = 0; i < set.pixels(); ++i) set.color[i] = static_cast<uint8_t>(i % 64 * 4);
  PictureSet back;
  from_jpeg(to_jpeg(set), back);
  CHECK(back.width == 64);
  CHECK(back.height == 48);
  REQUIRE(back.color.size() == set.color.size());
  for (std::size_t i = 0; i < set.color.size(); ++i) CHECK(std::abs(back.color[i] - set.color[i]) <= 6);
  CHECK_THROWS((void)from_jpeg({1, 2, 3}, back));
}

TEST_CASE("only sets with the right number of bytes pass") {
  PictureSet set = flat(16, 16, 0, 0, 0);
  CHECK(well_formed(set));
  set.depth.pop_back();
  CHECK_FALSE(well_formed(set));
  CHECK_FALSE(well_formed(flat(0, 0, 0, 0, 0)));
}

TEST_CASE("the source runs only while somebody asks") {
  Watch watch([](Watch::Call) { FAIL("nothing hangs here"); });
  Script script;
  Capture capture([&] { return std::make_unique<Scripted>(script); }, watch, 0.3);
  std::this_thread::sleep_for(std::chrono::milliseconds(50));
  CHECK(script.opened == 0);
  REQUIRE(soon([&] {
    capture.ask();
    return capture.newest().number >= 3;
  }));
  CHECK(capture.newest().set != nullptr);
  REQUIRE(soon([&] { return capture.resting(); }));
  CHECK(script.opened == script.closed);
  const int opened = script.opened;
  const auto before = capture.newest().number;
  CHECK(soon([&] {
    capture.ask();
    return capture.newest().number > before;  // the count goes on
  }));
  CHECK(script.opened > opened);
}

TEST_CASE("a camera that is unplugged and comes back") {
  Watch watch([](Watch::Call) { FAIL("nothing hangs here"); });
  Script script;
  Capture capture([&] { return std::make_unique<Scripted>(script); }, watch);
  capture.ask();
  REQUIRE(soon([&] { return capture.newest().set != nullptr; }));
  script.plugged = false;
  REQUIRE(soon([&] { return !capture.newest().error.empty(); }));
  CHECK(capture.newest().error == error::sensor_missing);
  CHECK(capture.newest().text == "unplugged");
  CHECK(capture.newest().set == nullptr);
  CHECK(script.closed == 1);
  script.plugged = true;
  CHECK(soon([&] { return capture.newest().set != nullptr && capture.newest().error.empty(); }));
}

TEST_CASE("the camera that falls off its USB cable is missed at once, not after the silence of its library") {
  const auto folder = std::filesystem::temp_directory_path() / ("camera-usb-" + std::to_string(::getpid()));
  const auto device = folder / "1-2.3";
  std::filesystem::create_directories(device);
  std::filesystem::create_directories(folder / "usb1");  // others say other things, or nothing
  const auto say = [](const std::filesystem::path& file, const char* text) { std::ofstream(file) << text << '\n'; };
  say(device / "idVendor", "3251");
  say(device / "idProduct", "1930");
  say(device / "busnum", "1");
  say(device / "devnum", "7");
  say(folder / "camera", "works");
  REQUIRE(::setenv("CAMERA_STAND_IN", folder.c_str(), 1) == 0);
  const auto camera = open_aurora930(CAMERA_ADAPTER_STAND_IN, folder);
  const Set set = camera->next(0.2);
  REQUIRE(set != nullptr);
  const auto facts = set->facts;
  CHECK((facts && facts->rgb_exposure == 1234));
  // an adapter that the owner compiled before there were facts goes on giving pictures
  const Set older = open_aurora930(CAMERA_ADAPTER_STAND_IN "-before-facts", folder)->next(0.2);
  REQUIRE(older != nullptr);
  CHECK_FALSE(older->facts.has_value());
  say(folder / "camera", "silent");
  CHECK(camera->next(0.05) == nullptr);  // it is still there, so it may only be slow
  say(device / "devnum", "8");           // it came back: the library holds a device that is no more
  CHECK_THROWS_WITH_AS(camera->next(0.05), "The camera was unplugged", SourceError);
  const auto again = open_aurora930(CAMERA_ADAPTER_STAND_IN, folder);
  CHECK(again->next(0.05) == nullptr);
  std::filesystem::remove_all(device);
  CHECK_THROWS_AS(again->next(0.05), SourceError);
  CHECK(open_aurora930(CAMERA_ADAPTER_STAND_IN, folder / "none")->next(0.05) ==
        nullptr);  // nothing can be read: as before
  std::filesystem::remove_all(folder);
}

TEST_CASE("any other failure of a source is an answer too, not the end of the program") {
  Watch watch([](Watch::Call) { FAIL("nothing hangs here"); });
  Capture capture([]() -> std::unique_ptr<Source> { throw std::bad_alloc(); }, watch);
  capture.ask();
  REQUIRE(soon([&] { return !capture.newest().error.empty(); }));
  CHECK(capture.newest().error == error::internal);
}

TEST_CASE("a source that has nothing and does not wait is not asked without a pause") {
  struct Hasty : Source {
    explicit Hasty(std::atomic<int>& count) : asked(count) {}
    Set next(double /*seconds*/) override {
      ++asked;
      return nullptr;
    }
    std::atomic<int>& asked;
  };
  Watch watch([](Watch::Call) { FAIL("nothing hangs here"); });
  std::atomic<int> asked = 0;
  Capture capture([&] { return std::make_unique<Hasty>(asked); }, watch);
  const double begun = now();
  capture.ask();
  REQUIRE(soon([&] { return asked > 0; }));
  std::this_thread::sleep_for(std::chrono::milliseconds(500));
  const int before = asked;  // read first: what comes while this thread waits does not count
  CHECK(before <= 1 + 10 * (now() - begun));
}

TEST_CASE("a call that takes too long is noticed, one that ends in time is not") {
  std::atomic<int> hung = -1;
  Watch watch([&](Watch::Call call) { hung = call; });
  {
    const Watch::Limit limit(watch, Watch::kSource, 3);
  }
  std::this_thread::sleep_for(std::chrono::milliseconds(3300));
  CHECK(hung == -1);
  const Watch::Limit limit(watch, Watch::kGpu, 0.1);
  CHECK(soon([&] { return hung == Watch::kGpu; }));
}

TEST_CASE("two hangs within ten minutes are too many") {
  const std::string path = std::filesystem::temp_directory_path() / ("camera-hangs-" + std::to_string(::getpid()));
  const HangNotes notes(path);
  CHECK_FALSE(notes.too_many());
  std::ofstream(path) << std::fixed << now() - 601 << '\n'
                      << now() + 1000 << '\n';  // too long ago, and before a restart
  notes.add();
  CHECK_FALSE(notes.too_many());
  notes.add();
  CHECK(notes.too_many());
  std::filesystem::remove(path);
}
