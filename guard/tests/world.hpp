// A tiny robot for tests, with a clock that the test moves: servos that follow, a board that reports, clients that
// speak and hear, and a walking program. A year passes in a second.
#pragma once

#include <deque>
#include <filesystem>
#include <functional>
#include <map>
#include <memory>
#include <nlohmann/json.hpp>
#include <string>
#include <vector>

#include "core/core.hpp"

namespace hexodus::guard {

using nlohmann::json;

class HandClock final : public Clock {
 public:
  Time now() const override { return time; }
  Time time = 1000;
};

json test_robot();     // leg_a, leg_b, leg_c and hand; 20 rounds a second
json test_settings();  // with a calibration for each servo, and with the battery "pack"

// The scripted board: it stands in for driver and hardware together. Packets have their own tests.
class TestBoard final : public BoardDriver {
 public:
  struct Servo {
    double angle = 0, goal = 0;
    double sag = 0;  // how far below its goal a load keeps it
    bool holding = false, silent = false, blocked = false;
    double temperature = 30, voltage = 11.5;
    bool no_temperature = false;
    int offset = 3;
    double switch_off = 85;
    double low = -2.0944, high = 2.0944;  // stored in it, 0 and 1000 counts: it cuts every target to them
    bool tells_limits = true;
    double least = -9, most = 9;  // where metal ends the joint
    std::optional<double> sent;   // the driver's memory: what it sent last, and how often still
    int repeats = 0;
    bool read = true;  // where it is, since it was last told to let go
  };
  struct Move {
    Time time;
    JointIndex joint;
    double angle;
    bool woke;   // the servo was limp
    bool blind;  // nobody had asked where it is since it was told to let go
  };

  TestBoard(const HandClock& clock, const Robot& robot);
  int fd() const override { return opened ? 0 : -1; }
  Time deadline() const override { return 1e18; }
  bool open(std::string& why_not) override;
  void close() override { opened = false; }
  bool on_data(EventSink& out) override;
  void begin_round(const SafeTargets& targets, const ReadOrder& wanted) override;
  void brake(const SafeTargets& targets) override;
  void forget(const JointSet& joints) override;
  void let_go(const JointSet& joints, const LimpPermit& permit) override;
  void sound(Sound sound) override { sounds.emplace_back(clock_.now(), sound); }
  std::vector<double> pitches() const {
    std::vector<double> all;
    all.reserve(sounds.size());
    for (const auto& [time, sound] : sounds) all.push_back(sound.pitch);
    return all;
  }
  void show(std::string_view line1, std::string_view line2) override {
    lines = {std::string(line1), std::string(line2)};
  }

  void pass(double seconds, EventSink& out);  // servos move, the board reports
  void press_stop() { stop_pressed_ = true; }

  std::vector<Servo> servos;
  std::vector<Move> moves;
  std::map<JointIndex, Range> touch;  // joints that the test lets pass their limits, so far
  std::vector<std::pair<Time, Sound>> sounds;
  std::vector<std::pair<Time, JointSet>> releases;
  std::array<std::string, 2> lines;
  double volts = 11.5;
  Supply power = Supply::on;
  bool silent = false, no_port = false, opened = false, no_imu = false;
  bool answers_lost = false;  // the servos answer, but it does not arrive in time
  std::array<double, 3> pull = {0, 0, 9.81};
  int opens = 0, brakes = 0, readings_in_round = 5;
  int asked_before_round = 0;  // rounds of the driver that hold one question and nothing else

 private:
  void send(const SafeTargets& targets);
  std::optional<double> read(const Wanted& what) const;

  const HandClock& clock_;
  const Robot& robot_;
  std::deque<Wanted> answers_;
  bool stop_pressed_ = false;
  Time next_imu_ = 0, next_battery_ = 0;
};

class World;

struct TestClient {
  World* world = nullptr;
  ClientNumber number = 0;
  Door door = Door::web;
  std::string lease;
  std::int64_t next_id = 1;

  json ask(json command);              // sends with an id and returns the result; null when it waits
  void tell(json command);             // sends without one
  json result(std::int64_t id) const;  // null: not yet
  json state() const;                  // the newest
  std::vector<json> events(const std::string& what = "") const;
  bool closed() const;
  std::string take(bool from_other = false);
  void arm();
};

class World : public Outbox {
 public:
  explicit World(const json& robot = test_robot(), const json& settings = test_settings(),
                 std::filesystem::path folder = {});
  ~World() override;

  void start();  // the guard alone; the hardware stays as it is
  void run(double seconds, double step = 0.005);
  bool until(const std::function<bool()>& condition, double seconds = 30);
  TestClient join(Door door, const std::string& kind = "", const std::string& name = "", bool state = true);
  TestClient new_page(const std::string& name = "Laptop") { return join(Door::web, "page", name); }
  void line(ClientNumber client, const std::string& text);
  void stand_up(TestClient& client);                             // from lying, through take, arm and stand
  void wish_for(TestClient& client, double seconds, json wish);  // repeats it every 50 ms
  std::vector<double> tones(Chime chime, int times = 1) const;   // as board.pitches() gives them
  JointIndex joint(const std::string& name) const { return robot.find(name).value_or(kMaxJoints); }
  void lay();  // the robot lies, limp
  RoundNumber round() const { return core->round(); }

  // Outbox
  void send(ClientNumber client, const std::string& text, Kind kind) override;
  void close(ClientNumber client) override { closed.push_back(client); }
  std::int64_t skipped() const override { return 0; }
  void log(const std::string& text) override { logged.push_back(text); }

  HandClock clock;
  Robot robot;
  TestBoard board;
  std::filesystem::path folder;
  std::string boot = "01234567-89ab-cdef-0123-456789abcdef";
  std::unique_ptr<Notes> notes;
  std::unique_ptr<Core> core;
  std::map<ClientNumber, std::vector<json>> heard;
  std::map<ClientNumber, Door> doors;
  std::vector<ClientNumber> closed;
  std::vector<std::string> logged;

  // The walking program. `motion_makes` turns `round` into a plan; null: no answer. The first version steps in place.
  std::optional<TestClient> motion;
  void start_motion();
  std::function<json(const json& round)> motion_makes;
  json make_plan(const json& round);
  std::vector<json> rounds_for_motion;

 private:
  ClientNumber last_ = 0;
  std::deque<json> unanswered_;
  double phase_ = 0;
};

struct Walking : World {  // up, with a page in control and the walking program connected
  explicit Walking(const json& robot_file = test_robot(), const json& settings = test_settings(),
                   std::filesystem::path notes_in = {})
      : World(robot_file, settings, std::move(notes_in)) {
    start();
    start_motion();
    page = new_page();
    run(2);
    stand_up(page);
    board.sounds.clear();  // it said that it is ready
  }
  void walk(double seconds) { wish_for(page, seconds, {{"velocity", {0.1, 0.0, 0.0}}}); }
  std::string status() const { return page.state()["status"]; }
  TestClient page;
};

}  // namespace hexodus::guard
