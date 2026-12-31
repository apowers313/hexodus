// The driver of the ROSpider's board against real bytes on a pseudo terminal. Expected bytes come from the public
// hardware specification.
#include "drivers/rospider_board/board.hpp"

#include <doctest.h>
#include <fcntl.h>
#include <poll.h>
#include <pty.h>
#include <termios.h>
#include <unistd.h>

#include <cmath>
#include <cstring>
#include <functional>
#include <numbers>

#include "world.hpp"

using namespace rospider::guard;
using board::Bytes;

namespace {

struct Heard final : EventSink {
  void heard(Time) override { ++packets; }
  void reading(const Reading& reading) override {
    readings.push_back(reading);
    if (then) then();
  }
  void imu(const ImuSample& sample) override { samples.push_back(sample); }
  void battery(double value, Time) override { volts.push_back(value); }
  void supply(Supply supply) override { supplies.push_back(supply); }
  void stop_button(Time) override { ++stops; }
  void gamepad(const Gamepad& pad) override { pads.push_back(pad); }
  void fault(Fault) override { ++faults; }
  std::function<void()> then;  // what the guard does at once
  int packets = 0, faults = 0;
  std::vector<Reading> readings;
  std::vector<ImuSample> samples;
  std::vector<double> volts;
  std::vector<Supply> supplies;
  std::size_t stops = 0;
  std::vector<Gamepad> pads;
};

Bytes seal(Bytes body) {  // as the board sends: without the driver's list of what may be sent
  Bytes result = {0xAA, 0x55};
  result.insert(result.end(), body.begin(), body.end());
  result.push_back(board::crc8(body));
  return result;
}

// The other end of the cable.
struct Cable {
  Cable() : robot(make_robot(test_robot(), test_settings())), limiter(robot), health(robot) {
    char name[256];  // NOLINT(cppcoreguidelines-pro-type-member-init): filled by openpty
    REQUIRE(::openpty(&board_side, &keep_open, name, nullptr, nullptr) == 0);
    termios raw{};
    tcgetattr(keep_open, &raw);
    cfmakeraw(&raw);
    tcsetattr(keep_open, TCSANOW, &raw);
    driver = std::make_unique<RospiderBoard>(clock, name, test_robot(), std::vector<double>(4, 0.0));
    std::string why;
    REQUIRE_MESSAGE(driver->open(why), why);
  }
  ~Cable() {
    driver.reset();
    if (board_side >= 0) ::close(board_side);
    if (keep_open >= 0) ::close(keep_open);
  }
  Bytes sent() {  // what the driver wrote; empty after 20 ms of nothing
    Bytes all;
    pollfd wait{board_side, POLLIN, 0};
    while (::poll(&wait, 1, 20) > 0 && wait.revents == POLLIN) {
      std::uint8_t buffer[512];  // NOLINT(cppcoreguidelines-pro-type-member-init): filled by read
      const ssize_t count = ::read(board_side, buffer, sizeof buffer);
      if (count <= 0) break;
      all.insert(all.end(), buffer, buffer + count);
    }
    return all;
  }
  void answer(const Bytes& bytes) {
    REQUIRE(::write(board_side, bytes.data(), bytes.size()) == static_cast<ssize_t>(bytes.size()));
    pollfd wait{driver->fd(), POLLIN, 0};
    ::poll(&wait, 1, 100);
    ::usleep(2000);  // the whole packet is there
    driver->on_data(heard);
  }
  SafeTargets targets(double angle) {
    for (JointIndex j = 0; j < 4; ++j) health.add(Reading{j, What::position, angle, 1});
    JointSet changed;
    JointSet all(0b1111);
    ++round;
    return limiter.check({round, Angles(4, angle), all}, health, round, changed);
  }

  HandClock clock;
  Robot robot;
  Limiter limiter;
  Health health;
  RoundNumber round = 0;
  int board_side = -1, keep_open = -1;
  std::unique_ptr<RospiderBoard> driver;
  Heard heard;
};

}  // namespace

TEST_CASE("checksum and packets as in the specification") {
  const std::string digits = "123456789";
  CHECK(board::crc8(Bytes(digits.begin(), digits.end())) == 0xA1);
  CHECK(board::packet(board::kServoBus, Bytes{0x05, 0x01}) == Bytes{0xAA, 0x55, 0x05, 0x02, 0x05, 0x01, 0x6F});
  CHECK(board::packet(board::kServoBus, Bytes{0x01, 0x32, 0x00, 0x01, 0x17, 0xF4, 0x01}).size() == 12);
}

TEST_CASE("only what is on the short list can be sent") {
  const auto ok = [](std::uint8_t function, const Bytes& payload) { return board::allowed(function, payload); };
  // Every servo command with one byte of target: only the eight of the list.
  int count = 0;
  for (int command = 0; command < 256; ++command) count += ok(5, {static_cast<std::uint8_t>(command), 1}) ? 1 : 0;
  CHECK(count == 8);
  for (int function = 0; function < 256; ++function)
    if (function != 2 && function != 5 && function != 10) CHECK_FALSE(ok(static_cast<std::uint8_t>(function), {5, 1}));
  CHECK_FALSE(ok(5, {0x0B, 254}));  // all servos at once
  CHECK_FALSE(ok(5, {0x05, 0}));
  CHECK(ok(5, {0x01, 33, 0, 1, 1, 0xE8, 0x03}));
  CHECK_FALSE(ok(5, {0x01, 33, 0, 1, 1, 0xE9, 0x03}));   // position 1001
  CHECK_FALSE(ok(5, {0x01, 101, 0, 1, 1, 0xE8, 0x03}));  // longer than 100 ms
  CHECK_FALSE(ok(5, {0x01, 33, 0, 2, 1, 0xE8, 0x03}));   // says two, holds one
  CHECK_FALSE(ok(2, {1, 1, 1, 0, 0, 0, 1, 0}));          // sound without end
  CHECK_FALSE(ok(2, {1, 1, 1, 0, 1, 0, 0, 0}));
  CHECK_FALSE(ok(10, {3, 1, 'a'}));
  CHECK(board::packet(5, Bytes{0x10, 1}).empty());
}

TEST_CASE("a round: moves in one packet, then one reading after the other") {
  Cable cable;
  const double angle = 100 * 0.24 * std::numbers::pi / 180;
  const ReadOrder order = {{0, What::position}, {1, What::temperature}, {2, What::holding}};
  cable.driver->begin_round(cable.targets(angle), order);
  Bytes sent = cable.sent();
  // Nobody knows yet where the servos are, so the first move takes the longest time, 100 ms instead of 50.
  Bytes moves = {0x05, 16, 0x01, 100, 0, 4, 11, 0x58, 0x02, 12, 0x58, 0x02, 13, 0x58, 0x02, 14, 0x90, 0x01};
  Bytes expected = seal(moves);  // 600 for three joints, 400 for the one that turns the other way
  const Bytes ask = seal({5, 2, 0x05, 11});
  expected.insert(expected.end(), ask.begin(), ask.end());
  CHECK(sent == expected);

  cable.clock.time += 0.006;
  cable.answer(seal({5, 5, 11, 0x05, 0, 0xF4, 0x01}));
  REQUIRE(cable.heard.readings.size() == 1);
  CHECK(cable.heard.readings[0].value == doctest::Approx(0));
  CHECK(cable.sent() == seal({5, 2, 0x09, 12}));
  cable.answer(seal({5, 4, 12, 0x09, 0, 41}));
  CHECK(cable.heard.readings[1].value == 41);
  CHECK(cable.sent() == seal({5, 2, 0x0D, 13}));
  cable.answer(seal({5, 4, 13, 0x0D, 0xFF, 0}));  // no answer from the servo
  REQUIRE(cable.heard.readings.size() == 3);
  CHECK_FALSE(cable.heard.readings[2].value.has_value());
  CHECK_FALSE(cable.heard.readings[2].lost);  // the board said so
  CHECK(cable.driver->deadline() > 1e9);

  // The same targets once more, then they are not repeated.
  cable.clock.time += 0.05;
  moves[3] = 50;
  cable.driver->begin_round(cable.targets(angle), {});
  CHECK(cable.sent() == seal(moves));
  cable.driver->begin_round(cable.targets(angle), {});
  CHECK(cable.sent().empty());
  // A servo that went limp or was moved meanwhile gets it again, and time to return without a jerk.
  cable.driver->forget(JointSet(0b0001));
  cable.driver->begin_round(cable.targets(angle), {});
  CHECK(cable.sent() == seal({0x05, 7, 0x01, 100, 0, 1, 11, 0x58, 0x02}));
}

TEST_CASE("the limits stored in a servo are angles, the smaller one first") {
  Cable cable;
  const auto answered = [&](JointIndex joint, const Bytes& answer) {
    const auto number = static_cast<std::uint8_t>(11 + joint);
    cable.driver->begin_round({}, {{joint, What::limits}});
    CHECK(cable.sent() == seal({5, 2, 0x32, number}));
    Bytes packet = {5, static_cast<std::uint8_t>(3 + answer.size()), number, 0x32, 0};
    packet.insert(packet.end(), answer.begin(), answer.end());
    cable.answer(seal(packet));
    return cable.heard.readings.back();
  };
  constexpr double kCount = 0.24 * std::numbers::pi / 180;
  const Bytes from_100_to_950 = {100, 0, 0xB6, 0x03};
  Reading reading = answered(0, from_100_to_950);
  CHECK(reading.value == doctest::Approx(-400 * kCount));
  CHECK(reading.high == doctest::Approx(450 * kCount));
  reading = answered(3, from_100_to_950);  // it turns the other way
  CHECK(reading.value == doctest::Approx(-450 * kCount));
  CHECK(reading.high == doctest::Approx(400 * kCount));
  CHECK_FALSE(answered(0, {100, 0, 0xE9, 0x03}).value);  // 1001
  CHECK_FALSE(answered(0, {100, 0, 100, 0}).value);
  CHECK_FALSE(answered(0, {100, 0, 0xB6}).value);  // a byte is missing
}

TEST_CASE("an answer that is missing: new moves wait for it, then the newest go; a brake does not wait") {
  Cable cable;
  cable.driver->begin_round({}, {{0, What::position}});
  CHECK(cable.sent().size() == 7);
  cable.driver->begin_round(cable.targets(0.0), {});
  cable.driver->begin_round(cable.targets(0.1), {});
  CHECK(cable.sent().empty());
  SUBCASE("time is up") {
    cable.clock.time = cable.driver->deadline() + 0.001;
    cable.driver->on_data(cable.heard);
    REQUIRE(cable.heard.readings.size() == 1);
    CHECK_FALSE(cable.heard.readings[0].value.has_value());
    CHECK(cable.heard.readings[0].lost);
    const Bytes sent = cable.sent();
    REQUIRE(sent.size() == 21);
    CHECK(sent[9] + 256 * sent[10] == 500 + std::lround(0.1 * 180 / std::numbers::pi / 0.24));
  }
  SUBCASE("brake") {
    for (int i = 0; i < 5; ++i) cable.driver->brake(cable.targets(0.15 + 0.01 * i));
    CHECK(cable.sent().size() == 3 * 21);  // at most three sets
  }
}

TEST_CASE("targets that never left are not caught up in the time of one round") {
  Cable cable;
  const auto settle = [&](double angle) {
    for (int i = 0; i < 2; ++i) cable.driver->begin_round(cable.targets(angle), {});
    cable.sent();
  };
  const auto milliseconds = [&] {
    const Bytes sent = cable.sent();
    REQUIRE(sent.size() == 21);
    return sent[5] + 256 * sent[6];
  };
  settle(0);
  cable.driver->begin_round({}, {{0, What::position}});
  cable.sent();
  cable.driver->begin_round(cable.targets(0.1), {});  // waits for the answer
  CHECK(cable.sent().empty());
  SUBCASE("a stop comes first") { cable.driver->brake(cable.targets(0.2)); }
  SUBCASE("the next round comes first") {
    cable.driver->begin_round(cable.targets(0.2), {});
    cable.clock.time = cable.driver->deadline() + 0.001;
    cable.driver->on_data(cable.heard);
  }
  SUBCASE("a round without targets, as after each brake, does not forget the set that was dropped") {
    cable.driver->begin_round(cable.targets(0.2), {});
    cable.driver->begin_round({}, {});
    cable.clock.time = cable.driver->deadline() + 0.001;
    cable.driver->on_data(cable.heard);
  }
  CHECK(milliseconds() == 100);  // two rounds of 50 ms
  cable.answer(seal({5, 5, 11, 0x05, 0, 0xF4, 0x01}));
  cable.driver->begin_round(cable.targets(0.3), {});
  CHECK(milliseconds() == 50);
}

TEST_CASE("reports: battery, supply, motion, buttons, gamepad") {
  Cable cable;
  cable.answer(seal({0, 3, 0x04, 0xE0, 0x2E}));
  CHECK(cable.heard.volts == std::vector<double>{12.0});
  CHECK(cable.heard.supplies == std::vector<Supply>{Supply::on});
  Bytes imu = {7, 24};
  const float raw[6] = {0.0F, 0.1F, 1.0F, 10.0F, 0.0F, -20.0F};
  imu.resize(2 + sizeof raw);
  std::memcpy(imu.data() + 2, raw, sizeof raw);
  cable.answer(seal(imu));
  REQUIRE(cable.heard.samples.size() == 1);
  CHECK(cable.heard.samples[0].acceleration[2] == doctest::Approx(9.80665));
  CHECK(cable.heard.samples[0].turn[0] == doctest::Approx(10 * std::numbers::pi / 180));
  cable.answer(seal({6, 2, 1, 1}));
  for (const Bytes& held : {Bytes{6, 2, 2, 1}, Bytes{6, 2, 2, 2}, Bytes{6, 2, 2, 4}, Bytes{6, 2, 2, 8}})
    cable.answer(seal(held));  // K2 held
  CHECK(cable.heard.stops == 1);
  cable.answer(seal({8, 7, 0x01, 0x80, 9, 0x81, 127, 0, 64}));
  REQUIRE(cable.heard.pads.size() == 1);
  CHECK(cable.heard.pads[0].axes == std::vector<double>{-1, 1, 0, 64.0 / 127, -1, 0});
  CHECK(cable.heard.pads[0].buttons[0]);
  CHECK(cable.heard.pads[0].buttons[15]);
  // 3.4 V: with motion data a moment ago it is a mistake, without it the servos have no power.
  cable.answer(seal({0, 3, 0x04, 0x48, 0x0D}));
  CHECK(cable.heard.supplies.size() == 1);
  cable.clock.time += 1;
  cable.answer(seal({0, 3, 0x04, 0x48, 0x0D}));
  CHECK(cable.heard.supplies.back() == Supply::off);
}

TEST_CASE("one press of K1 is one stop, also when any of its reports is lost") {
  for (const Bytes& press :
       {Bytes{0x01, 0x10, 0x20}, Bytes{0x01, 0x10, 0x20, 0x40}, Bytes{0x01, 0x02, 0x04, 0x04, 0x08}}) {
    for (std::size_t lost = 0; lost <= press.size(); ++lost) {
      Cable cable;
      for (std::size_t times = 1; times <= 2; ++times) {
        cable.clock.time += 1;
        for (std::size_t i = 0; i < press.size(); ++i) {
          cable.clock.time += press[i] == 0x20 || press[i] == 0x40 ? 0.001 : 0.4;
          if (i != lost) cable.answer(seal({6, 2, 1, press[i]}));
        }
        CHECK(cable.heard.stops == times);
      }
    }
  }
}

TEST_CASE("damaged packets are counted, and the good one behind is not lost") {
  Cable cable;
  Bytes bytes = seal({0, 3, 0x04, 0xE0, 0x2E});
  Bytes damaged = bytes;
  damaged[5] = 0xF0;
  damaged.insert(damaged.end(), {0x00, 0xAA, 0xAA, 0x55, 0x07, 0xFF});  // noise, a start, an impossible length
  damaged.insert(damaged.end(), bytes.begin(), bytes.end());
  for (const std::uint8_t byte : damaged) cable.answer({byte});
  CHECK(cable.heard.faults == 1);
  CHECK(cable.heard.volts == std::vector<double>{12.0});
}

TEST_CASE("sound, display and letting go") {
  Cable cable;
  cable.driver->sound({1900, 0.1});  // once. A pause of 0 would be a tone without end
  CHECK(cable.sent() == seal({2, 8, 0x6C, 0x07, 100, 0, 0x84, 0x03, 1, 0}));
  cable.driver->show("Ready", "");
  CHECK(cable.sent().size() == 5 + 7 + 5 + 2);
  cable.driver->show("Ready", "");
  CHECK(cable.sent().empty());
  cable.clock.time += 11;
  cable.driver->show("Ready", "");
  CHECK_FALSE(cable.sent().empty());
}

TEST_CASE("a port that disappears, and one that is not there") {
  Cable cable;
  ::close(cable.board_side);
  cable.board_side = -1;
  CHECK_FALSE(cable.driver->on_data(cable.heard));
  CHECK(cable.driver->fd() == -1);
  RospiderBoard missing(cable.clock, "/dev/does-not-exist", test_robot(), std::vector<double>(4, 0.0));
  std::string why;
  CHECK_FALSE(missing.open(why));
  CHECK(why.find("does-not-exist") != std::string::npos);
}

TEST_CASE("a robot file that does not fit the board") {
  HandClock clock;
  json file = test_robot();
  SUBCASE("servo twice") { file["joint"][1]["wire"]["servo"] = 11; }
  SUBCASE("beyond the range") { file["joint"][1]["limits"] = {-3.0, 3.0}; }
  SUBCASE("axes") { file["device"]["board"]["imu_axes"] = {"x", "x", "z"}; }
  CHECK_THROWS(RospiderBoard(clock, "", file, std::vector<double>(4, 0.0)));
}

TEST_CASE("targets that wait for an answer do not reach servos that were given up meanwhile") {
  Cable cable;
  cable.driver->begin_round(cable.targets(0.0), {});
  cable.driver->begin_round({}, {{0, What::position}});
  cable.sent();
  cable.driver->begin_round(cable.targets(0.1), {});  // waits for the answer
  CHECK(cable.sent().empty());
  JointSet limp = ~JointSet{};
  std::size_t still = 0;
  SUBCASE("all") {}
  SUBCASE("one of them: the others get theirs, or they would miss a step") {
    limp = JointSet(0b0001);
    still = 3;
  }
  bool lost = false;
  SUBCASE("the answer comes") {}
  SUBCASE("it does not") { lost = true; }
  cable.heard.then = [&] { cable.driver->forget(limp); };
  if (lost) {
    cable.clock.time = cable.driver->deadline() + 0.001;
    cable.driver->on_data(cable.heard);
  } else {
    cable.answer(seal({5, 4, 11, 0x05, 0xFF, 0}));
  }
  REQUIRE(cable.heard.readings.size() == 1);
  const Bytes sent = cable.sent();
  CHECK(sent.size() == (still == 0 ? 0 : 9 + 3 * still));
  if (still > 0) CHECK(sent[8] == 12);
}

TEST_CASE("a battery report that no pack can give is not passed on") {
  Cable cable;
  cable.answer(seal({0, 3, 0x04, 0xFF, 0xFF}));
  cable.answer(seal({0, 3, 0x04, 0x21, 0x4E}));  // 20.001 V
  CHECK(cable.heard.volts.empty());
  CHECK(cable.heard.supplies.empty());
  cable.answer(seal({0, 3, 0x04, 0xE0, 0x2E}));
  CHECK(cable.heard.volts == std::vector<double>{12.0});
}
