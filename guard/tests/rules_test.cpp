// Every row of the table in section 10.4, with artificial time.
#include <doctest.h>

#include "world.hpp"

using namespace hexodus::guard;

namespace {

bool warns(const TestClient& client, const std::string& code, const std::string& part = "") {
  const json state = client.state();
  for (const json& warning : state.at("warnings"))
    if (warning.at("code") == code && (part.empty() || warning.value("part", "") == part)) return true;
  return false;
}

void turn_off(Walking& world, const char* joint) {
  json command = {{"t", "motors_off"}, {"joints", {joint}}};
  command["code"] = world.page.ask(command).at("code");
  REQUIRE(world.page.ask(command)["ok"] == true);
}

struct Folder {  // for notes
  explicit Folder(const char* name) : path(std::filesystem::path(HEXODUS_ROOT) / "tmp/guard" / name) {
    std::filesystem::remove_all(path);
    std::filesystem::create_directories(path);
  }
  Folder(const Folder&) = delete;
  Folder& operator=(const Folder&) = delete;
  ~Folder() {
    std::error_code ignored;
    std::filesystem::remove_all(path, ignored);
  }
  std::filesystem::path path;
};

void keep_for(World& world, TestClient& client, double seconds) {  // stands still, in control
  for (const Time end = world.clock.time + seconds; world.clock.time < end; world.run(0.5))
    client.tell({{"t", "keep"}});
}

}  // namespace

TEST_CASE("a warm leg servo: warning and no new walking; who walks goes on") {
  Walking world;
  world.walk(1);
  world.board.servos[1].temperature = 71;
  world.walk(3);
  CHECK(world.status() == "moving");
  CHECK(warns(world.page, "servo_warm", "leg_b"));
  world.wish_for(world.page, 1, json::object());
  CHECK(world.status() == "ready");
  json refused = world.page.ask({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}});
  CHECK(refused["error"] == "locked_hot");
  CHECK(refused["part"] == "leg_b");
  CHECK(world.page.state()["cannot"]["walk"] == "locked_hot");
  CHECK(world.page.ask({{"t", "wish"}, {"joints", {{"hand", 0.2}}}})["ok"] == true);
  world.board.servos[1].temperature = 60;
  world.wish_for(world.page, 2, json::object());
  CHECK_FALSE(warns(world.page, "servo_warm"));
  CHECK(world.page.ask({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}})["ok"] == true);
}

TEST_CASE("a hot leg servo: rest, sound, lie down, locked until 15 C cooler") {
  Walking world;
  world.walk(1);
  world.board.servos[1].temperature = 81;
  while (world.status() == "moving" && world.clock.time < 1100) world.walk(0.05);
  CHECK(world.status() == "settling");
  CHECK(world.page.state()["last_end"]["reason"] == "hot");
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }));
  REQUIRE(world.until([&] { return world.status() == "watching"; }));
  CHECK(world.board.pitches() == world.tones(Chime::must_lie_down));
  CHECK(world.page.state()["force"] == "limp");
  CHECK(warns(world.page, "servo_hot", "leg_b"));
  world.page.lease.clear();
  world.page.take();
  CHECK(world.page.ask({{"t", "arm"}})["error"] == "locked_hot");
  world.board.servos[1].temperature = 66;
  keep_for(world, world.page, 3);
  CHECK(world.page.ask({{"t", "arm"}})["part"] == "leg_b");
  world.board.servos[1].temperature = 65;
  keep_for(world, world.page, 3);
  world.page.arm();
}

TEST_CASE("one wrong reading of a temperature does nothing") {
  Walking world;
  world.board.servos[1].temperature = 120;
  REQUIRE(world.until([&] { return world.page.state()["temperature"][1] == 120.0; }));
  world.board.servos[1].temperature = 30;
  world.page.tell({{"t", "keep"}});
  world.run(2);
  world.page.tell({{"t", "keep"}});
  CHECK(world.status() == "ready");
}

TEST_CASE("the limit stored in the servo counts when it is lower than that of the file") {
  World world;
  world.board.servos[1].switch_off = 70;  // so 55 and 65
  world.start();
  world.start_motion();
  TestClient page = world.new_page();
  world.run(3);
  world.stand_up(page);
  world.board.servos[1].temperature = 56;
  keep_for(world, page, 3);
  CHECK(warns(page, "servo_warm", "leg_b"));
  world.board.servos[1].temperature = 66;
  REQUIRE(world.until([&] { return page.state()["status"] == "lying_down"; }, 3));
}

TEST_CASE("a hot servo of the hand alone rests first, then the robot lies down") {
  Walking world;
  world.wish_for(world.page, 1, {{"joints", {{"hand", 0.8}}}});
  world.board.servos[3].temperature = 66;
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 4));
  REQUIRE(world.until([&] { return world.page.state().value("playing", "") == "rest_limb"; }, 3));
  CHECK(world.board.servos[1].goal == doctest::Approx(0));
  REQUIRE(world.until([&] { return world.page.state().value("playing", "") == "lie_down"; }, 3));
  CHECK(world.board.servos[3].goal == doctest::Approx(0.1));
  REQUIRE(world.until([&] { return world.status() == "watching"; }));
}

TEST_CASE("no temperature: walking refused after 5 s, lying down after 30 s") {
  Walking world;
  world.board.servos[2].no_temperature = true;
  keep_for(world, world.page, 7);
  json refused = world.page.ask({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}});
  CHECK(refused["error"] == "part_missing");
  CHECK(refused["part"] == "leg_c");
  CHECK(warns(world.page, "no_temperature", "leg_c"));
  keep_for(world, world.page, 18);
  CHECK(world.status() == "ready");
  keep_for(world, world.page, 10);
  CHECK(world.page.state()["last_end"]["reason"] == "no_temperature");
}

TEST_CASE("the battery is judged over 10 s: below 10.0 V no new walking, below 9.6 V lie down, locked until 11.1 V") {
  Walking world;
  world.board.volts = 9.0;  // a dip under load
  keep_for(world, world.page, 1);
  world.board.volts = 11.5;
  keep_for(world, world.page, 12);
  CHECK(world.status() == "ready");
  CHECK_FALSE(warns(world.page, "battery_low"));
  const auto charge = [&] { return world.page.state()["battery"].value("charge", -1); };
  CHECK(charge() > 40);
  CHECK(charge() < 60);

  world.board.volts = 9.9;
  keep_for(world, world.page, 14);
  CHECK(warns(world.page, "battery_low"));
  CHECK(world.page.ask({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}})["error"] == "locked_battery");
  CHECK(world.status() == "ready");

  world.board.volts = 9.5;
  keep_for(world, world.page, 14);
  CHECK(world.page.state()["last_end"]["reason"] == "battery");
  REQUIRE(world.until([&] { return world.status() == "watching"; }));
  CHECK(world.page.state()["force"] == "limp");
  CHECK(warns(world.page, "battery_empty"));
  CHECK(charge() == 0);  // where it must lie down, whatever the voltage does then
  world.board.volts = 11.0;
  world.run(15);
  CHECK(charge() == 0);
  world.page.lease.clear();
  world.page.take();
  CHECK(world.page.ask({{"t", "arm"}})["error"] == "locked_battery");
  world.board.volts = 11.2;
  keep_for(world, world.page, 15);
  world.page.arm();
  CHECK(charge() > 0);
}

TEST_CASE("the battery warning comes below the owner's percent, 10 without a setting, and does not flicker") {
  json settings = test_settings();
  int percent = 10;
  SUBCASE("left out") {}
  SUBCASE("20") { settings["owner"]["battery_warning"] = percent = 20; }
  Walking world(test_robot(), settings);
  const auto charge = [&] { return world.page.state()["battery"].value("charge", -1); };
  const auto warned = [&] { return warns(world.page, "battery_warning"); };
  keep_for(world, world.page, 12);
  CHECK_FALSE(warned());
  world.board.volts = 10.5;
  for (int i = 0; i < 1200 && !warned(); ++i) {
    CHECK(charge() >= percent);
    keep_for(world, world.page, 1);
  }
  REQUIRE(warned());
  CHECK(charge() == percent - 1);
  CHECK(world.status() == "ready");
  CHECK_FALSE(warns(world.page, "battery_low"));  // it rules nothing

  // It walks and rests by turns, and the charge goes up and down across the limit.
  int least = 100, most = 0;
  for (int i = 0; i < 12; ++i) {
    world.board.volts = charge() < percent ? 11.4 : 10.5;
    for (int j = 0; j < 100 && (charge() < percent) == (world.board.volts > 11); ++j) keep_for(world, world.page, 1);
    least = std::min(least, charge());
    most = std::max(most, charge());
    CHECK(warned());
  }
  CHECK(least < percent);
  CHECK(most >= percent);

  world.board.volts = 12.6;  // charged
  for (int i = 0; i < 1200 && warned(); ++i) keep_for(world, world.page, 1);
  CHECK_FALSE(warned());
  CHECK(charge() >= percent + 5);
  CHECK(charge() <= percent + 7);
}

TEST_CASE("what protects the battery does not depend on the warning") {
  json settings = test_settings();
  for (const int percent : {5, 50}) {
    settings["owner"]["battery_warning"] = percent;
    Walking world(test_robot(), settings);
    world.board.volts = 9.9;
    keep_for(world, world.page, 14);
    CHECK(world.page.ask({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}})["error"] == "locked_battery");
    CHECK(world.status() == "ready");
    world.board.volts = 9.5;
    keep_for(world, world.page, 14);
    CHECK(world.page.state()["last_end"]["reason"] == "battery");
  }
}

TEST_CASE("a battery warning that the settings may not hold is a mistake in them") {
  for (const json& percent : {json(4), json(51), json(10.5), json("10"), json(true)}) {
    json settings = test_settings();
    settings["owner"]["battery_warning"] = percent;
    const Robot robot = make_robot(test_robot(), settings);
    CHECK(robot.settings_refused);
    CHECK(robot.battery_warning == 10);
  }
}

TEST_CASE("the charge is not known without servo supply, nor on a bench supply") {
  json settings = test_settings();
  bool bench = false;
  SUBCASE("battery") {}
  SUBCASE("bench supply") { bench = true; }
  if (bench) settings["owner"]["power"] = "bench";
  World world(test_robot(), settings);
  world.start();
  TestClient page = world.new_page();
  world.run(12);
  CHECK(page.state()["battery"].contains("charge") == !bench);
  world.board.power = Supply::off;
  world.run(3);
  CHECK_FALSE(page.state()["battery"].contains("charge"));
}

TEST_CASE("a flat battery while lying: sound and warning after 5 minutes; never with a bench supply") {
  json settings = test_settings();
  bool bench = false;
  SUBCASE("battery") {}
  SUBCASE("bench") {
    bench = true;
    settings["owner"]["power"] = "bench";
  }
  World world(test_robot(), settings);
  world.board.volts = 9.2;
  world.start();
  TestClient page = world.new_page();
  world.run(5, 0.01);
  world.board.sounds.clear();
  world.run(300, 0.01);
  CHECK_FALSE(warns(page, "battery_flat"));
  world.run(12, 0.01);
  CHECK(warns(page, "battery_flat") == !bench);
  CHECK(world.board.pitches() == (bench ? std::vector<double>{} : world.tones(Chime::must_lie_down)));
}

TEST_CASE("servo supply off: said, control ends, arming refused, nothing jumps when it returns") {
  Walking world;
  world.walk(1);
  world.board.power = Supply::off;
  world.walk(1.5);
  CHECK(world.status() == "watching");
  CHECK(world.page.state()["supply"] == "off");
  CHECK(world.page.state()["force"] == "limp");
  CHECK(world.page.state()["last_end"]["reason"] == "supply_off");
  CHECK(warns(world.page, "supply_off"));
  world.page.lease.clear();
  world.page.take();
  CHECK(world.page.ask({{"t", "arm"}})["error"] == "supply_off");
  CHECK(world.page.state()["cannot"]["arm"] == "supply_off");
  const auto moves = world.board.moves.size();
  world.board.power = Supply::on;
  world.run(20);
  CHECK(world.page.state()["supply"] == "on");
  CHECK(world.board.moves.size() == moves);
  CHECK(world.status() == "watching");
  // Armed again, every servo gets its target, also one that stands where it was told to stand before.
  world.page.tell({{"t", "keep"}});
  world.page.lease.clear();
  world.page.take();
  world.page.arm();
  world.run(0.3);
  for (const auto& servo : world.board.servos) CHECK(servo.holding);
  keep_for(world, world.page, 5);
  CHECK(world.status() == "ready");
}

TEST_CASE("servos that lost their power for a moment get no target from before") {
  double gap = 0;
  bool walks = false;
  SUBCASE("0.05 s, standing") { gap = 0.05; }
  SUBCASE("0.3 s, standing") { gap = 0.3; }
  SUBCASE("1 s, standing") { gap = 1; }
  SUBCASE("0.05 s, walking") { gap = 0.05, walks = true; }
  SUBCASE("0.3 s, walking") { gap = 0.3, walks = true; }
  SUBCASE("1 s, walking") { gap = 1, walks = true; }
  Walking world;
  if (walks) world.walk(0.7);
  world.board.power = Supply::off;  // the board goes on, and has not told of it when the power is back
  world.run(gap);
  world.lay();  // it fell
  const auto moves = world.board.moves.size();
  world.board.power = Supply::on;
  world.wish_for(world.page, 3, {{"velocity", {0.1, 0.0, 0.0}}});
  CHECK(world.board.moves.size() == moves);
  CHECK(world.status() == "watching");
  CHECK(world.page.state()["posture"] == "lying");
  CHECK(world.page.state()["force"] == "limp");
  CHECK(world.page.state()["last_end"]["reason"] == "supply_off");
  world.page.lease.clear();
  world.stand_up(world.page);
}

TEST_CASE("no servo that lost its power for some milliseconds gets a target, whenever that was") {
  std::string doing;
  SUBCASE("standing") { doing = "stand"; }
  SUBCASE("walking") { doing = "walk"; }
  SUBCASE("standing up") { doing = "rise"; }
  SUBCASE("lying down") { doing = "lie"; }
  bool twice = false;
  bool stalled = false;  // the guard, so that it hears nothing meanwhile and has no question open
  SUBCASE("once") {}
  SUBCASE("twice") { twice = true; }
  SUBCASE("while the guard could not run") { stalled = true; }
  for (const double gap : {0.02, 0.03, 0.05})
    for (int phase = 0; phase < 10; ++phase) {  // in a round of 50 ms
      CAPTURE(gap);
      CAPTURE(phase);
      Walking world;
      if (doing == "walk") world.walk(0.7);
      if (doing == "rise") {
        REQUIRE(world.page.ask({{"t", "stand"}})["ok"] == true);
        world.run(0.3);
      }
      if (doing == "lie") {
        REQUIRE(world.page.ask({{"t", "lie_down"}})["ok"] == true);
        world.run(0.3);
      }
      world.run(phase * 0.005);
      const auto lose_power = [&] {
        world.board.power = Supply::off;
        if (stalled) {
          for (auto& servo : world.board.servos) servo.holding = false;
          world.clock.time += gap;
        } else {
          world.run(gap);
        }
        world.board.power = Supply::on;
      };
      lose_power();
      const auto moves = world.board.moves.size();
      if (twice) {
        world.run(0.02);
        lose_power();
      }
      world.run(2);
      CHECK(world.board.moves.size() == moves);
      CHECK(world.status() == "watching");  // no stop is latched: nothing is wrong with a joint
      CHECK(world.page.state()["force"] == "limp");
    }
}

TEST_CASE("a servo that alone lost its power for a moment gets no target from before") {
  for (int phase = 0; phase < 10; ++phase) {
    CAPTURE(phase);
    Walking world;
    world.walk(0.7);
    world.run(phase * 0.005);
    TestBoard::Servo& servo = world.board.servos[0];
    servo.silent = true;
    servo.holding = false;
    const auto unanswered = [&] { return world.page.state()["lost"].at(0).get<int>(); };
    const int before = unanswered();
    REQUIRE(world.until([&] { return unanswered() > before; }, 1));
    servo.silent = false;
    const auto moves = world.board.moves.size();
    world.walk(1);
    for (std::size_t i = moves; i < world.board.moves.size(); ++i) CHECK_FALSE(world.board.moves[i].woke);
    CHECK(world.page.state()["last_stop"]["part"] == "leg_a");
  }
}

// While answers get lost, targets wait for the answer whether a servo still holds. Counted in questions.
void lose_answers(bool motion_gone, const std::string& what) {
  Walking world;
  world.walk(0.7);
  if (motion_gone) {
    world.board.no_imu = true;
    world.run(0.02);
  } else {
    TestBoard::Servo& servo = world.board.servos[0];
    servo.silent = true;
    REQUIRE(world.until([&] { return world.page.state()["lost"][0] > 0; }, 1));
    servo.silent = false;
  }
  world.board.answers_lost = true;
  if (what == "stopped") world.page.tell({{"t", "stop"}});
  if (what == "hot")
    for (int i = 0; i < 2; ++i) world.core->reading({1, What::temperature, 85, world.clock.time});
  int most = 0;
  RoundNumber round = world.round();
  int before = world.board.asked_before_round;
  REQUIRE(world.until(
      [&] {
        if (world.round() != round) before = world.board.asked_before_round;
        round = world.round();
        most = std::max(most, world.board.asked_before_round - before);
        return world.status() != "moving" && world.board.brakes > 0;
      },
      5));
  if (what == "silent")
    CHECK(world.page.state().contains("holder"));  // for some seconds more
  else
    CHECK(world.page.state()["last_end"]["reason"] == what);
  CHECK(most > 0);
  CHECK(most <= 3);
}

TEST_CASE("lost answers put off a round by three questions at most: also a stop, the end of control and a lie-down") {
  for (const bool motion_gone : {false, true})
    for (const char* what : {"stopped", "silent", "hot"}) {
      CAPTURE(motion_gone);
      CAPTURE(what);
      lose_answers(motion_gone, what);
    }
}

TEST_CASE("interrupted motion data does not stop servos that say that they hold") {
  Walking world;
  world.walk(0.7);
  for (int i = 0; i < 10; ++i) {
    world.board.no_imu = true;
    world.walk(0.05);
    world.board.no_imu = false;
    world.walk(0.1);
  }
  CHECK(world.status() == "moving");
  CHECK(world.page.state()["counters"]["plans_missed"] == 0);
}

TEST_CASE("after a pause in motion data one question left open does not count as lost power, two do") {
  bool walks = false;
  int open = 1;
  SUBCASE("lying down") {}
  SUBCASE("walking") { walks = true; }
  SUBCASE("two servos silent, lying down") { open = 2; }
  Walking world;
  const auto go = [&](double seconds) { walks ? world.walk(seconds) : world.run(seconds); };
  if (walks) {
    world.walk(0.7);
  } else {
    REQUIRE(world.page.ask({{"t", "lie_down"}})["ok"] == true);
    world.run(0.3);
  }
  world.board.no_imu = true;
  world.run(0.02);
  world.board.no_imu = false;
  const int before = world.board.asked_before_round;
  REQUIRE(world.until([&] { return world.board.asked_before_round > before; }, 0.1));
  for (int j = 0; j < open; ++j) world.board.servos[static_cast<std::size_t>(j)].silent = true;
  world.run(0.005 * open);  // one answer each
  for (auto& servo : world.board.servos) servo.silent = false;
  go(0.5);
  if (open == 2) {  // too much for chance: perhaps they are not awake yet, and the next target would throw them
    CHECK(world.status() == "watching");
    CHECK(world.page.state()["last_end"]["reason"] == "supply_off");
    return;
  }
  CHECK(world.status() == (walks ? "moving" : "lying_down"));
  CHECK_FALSE(world.page.state().contains("last_end"));
  if (walks) return;
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }, 5));
  CHECK(world.page.state()["posture"] == "lying");
}

TEST_CASE("a lie-down that the guard began ends with a short loss of power, and does not begin again") {
  double gap = 0;
  bool warm = false;
  SUBCASE("0.05 s, battery") { gap = 0.05; }
  SUBCASE("0.3 s, battery") { gap = 0.3; }
  SUBCASE("0.9 s, battery") { gap = 0.9; }
  SUBCASE("0.3 s, a warm servo") { gap = 0.3, warm = true; }
  SUBCASE("0.9 s, a warm servo") { gap = 0.9, warm = true; }
  Walking world;
  if (warm)
    world.board.servos[1].temperature = 82;
  else
    world.board.volts = 9.2;
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 20));
  world.board.power = Supply::off;
  world.run(gap);
  world.lay();
  const auto moves = world.board.moves.size();
  world.board.power = Supply::on;
  world.run(10);
  CHECK(world.board.moves.size() == moves);
  CHECK(world.status() == "watching");
  CHECK(world.page.state()["force"] == "limp");
}

TEST_CASE("servos that kept their power although none answered for a moment are held where they stand") {
  Walking world;
  world.board.no_imu = true;
  for (auto& servo : world.board.servos) servo.silent = true;
  world.run(0.2);
  world.board.no_imu = false;
  for (auto& servo : world.board.servos) servo.silent = false;
  const auto moves = world.board.moves.size();
  world.run(2);
  CHECK(world.board.moves.size() == moves);
  CHECK(world.page.state()["force"] == "holding");
  CHECK(world.status() == "watching");
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }, 30));  // nobody comes: it lies down
  CHECK(world.page.state()["posture"] == "lying");
}

TEST_CASE("no tilt data for 0.5 s: no new walking") {
  Walking world;
  world.board.no_imu = true;
  world.page.tell({{"t", "keep"}});
  world.run(0.7);
  CHECK(world.page.ask({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}})["error"] == "part_missing");
  CHECK(warns(world.page, "no_tilt"));
  CHECK_FALSE(world.page.state().contains("tilt"));
  CHECK(world.page.ask({{"t", "wish"}, {"joints", {{"hand", 0.2}}}})["ok"] == true);
}

TEST_CASE("a blocked joint: stop, name it, and hold it where it is") {
  Walking world;
  SUBCASE("a leg that should swing") { world.board.servos[0].blocked = true; }
  SUBCASE("a joint that should stand still and was forced away") {
    world.board.servos[0].blocked = true;
    world.board.servos[0].angle = 0.3;
  }
  const Time begin = world.clock.time;
  while (world.status() != "stopped" && world.status() != "settling" && world.clock.time < begin + 10) world.walk(0.05);
  CHECK(world.clock.time - begin < 5);
  REQUIRE(world.until([&] { return world.status() == "stopped"; }));
  CHECK(world.page.state()["last_stop"]["reason"] == "joint_blocked");
  CHECK(world.page.state()["last_stop"]["part"] == "leg_a");
  world.run(0.5);
  CHECK(world.board.servos[0].goal == doctest::Approx(world.board.servos[0].angle).epsilon(0.01));
}

TEST_CASE("a leg that is held in the middle of its swing is blocked, although it is hardly ever far from its target") {
  json file = test_robot();
  double blocked_at = 0.13;  // it swings by 0.2 to both sides, in the mean 0.127
  SUBCASE("") {}
  SUBCASE("as little as a middle leg at full speed") { blocked_at = 0.27; }  // 9 degrees in all, for a limit of 5 to 6
  for (json& joint : file["joint"]) joint["blocked_at"] = blocked_at;
  Walking world(file);
  world.walk(5);
  CHECK(world.status() == "moving");  // moving freely it is not blocked
  TestBoard::Servo& leg = world.board.servos[0];
  for (double side = leg.angle; side * leg.angle > 0;) world.walk(0.05);
  leg.blocked = true;
  for (int i = 0; i < 60 && world.status() != "stopped"; ++i) world.walk(0.05);
  REQUIRE(world.status() == "stopped");
  CHECK(world.page.state()["last_stop"]["reason"] == "joint_blocked");
  CHECK(world.page.state()["last_stop"]["part"] == "leg_a");
}

TEST_CASE("a lie-down takes a leg where a hand left it, and does not count how far it was from its target before") {
  json file = test_robot();
  file["pose_list"]["lie_down"][0]["seconds"] = 6.0;
  file["pose_list"]["lie_down"][0]["joints"]["leg_a"] = 0.2;  // where the hand leaves it
  Walking world(file);
  world.page.tell({{"t", "release"}});
  TestClient program = world.join(Door::ros);
  program.take();
  TestBoard::Servo& leg = world.board.servos[0];
  leg.blocked = true;
  leg.angle = 0.2;
  REQUIRE(program.ask({{"t", "lie_down"}})["ok"] == true);  // after a second of sound
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 1));
  REQUIRE(world.until([&] { return std::abs(leg.goal - leg.angle) < 0.01; }, 3));
  leg.blocked = false;
  world.run(3);
  CHECK(std::ranges::find(world.logged, "leg_a does not follow its target") == world.logged.end());
  CHECK(world.status() == "lying_down");
}

TEST_CASE("a blocked joint that is pushed is held where it is now, not where it was read some rounds before") {
  json file = test_robot();
  file["pose_list"]["lie_down"][0]["seconds"] = 6.0;
  Walking world(file);
  TestBoard::Servo& servo = world.board.servos[0];
  REQUIRE(world.page.ask({{"t", "lie_down"}})["ok"] == true);
  world.run(0.1);
  servo.blocked = true;
  servo.angle += 0.3;
  world.run(1.5);  // just before the sum of errors is judged
  REQUIRE(world.status() == "lying_down");
  world.board.answers_lost = true;  // nobody knows yet where something pushes it
  servo.angle += 0.3;
  REQUIRE(world.until([&] { return world.status() == "stopped"; }, 0.5));
  CHECK(world.page.state()["last_stop"]["reason"] == "joint_blocked");
  world.run(0.2);
  world.board.answers_lost = false;
  world.run(0.5);
  CHECK(servo.goal == doctest::Approx(servo.angle).epsilon(0.01));
}

TEST_CASE("a leg that follows with its ordinary delay is not blocked") {
  Walking world;
  world.walk(20);
  CHECK(world.status() == "moving");
}

TEST_CASE("a servo silent three times in a row: stop and name it; twice does nothing") {
  Walking world;
  world.board.servos[2].silent = true;
  world.run(0.06);
  world.board.servos[2].silent = false;
  world.page.tell({{"t", "keep"}});
  world.run(1);
  CHECK(world.status() == "ready");
  CHECK(world.page.state()["lost"][2].get<int>() >= 1);  // counted also when it is no fault
  CHECK(world.page.state()["lost"][1] == 0);
  world.board.servos[2].silent = true;
  world.page.tell({{"t", "keep"}});
  REQUIRE(world.until([&] { return world.status() == "stopped"; }, 2));
  CHECK(world.page.state()["last_stop"]["reason"] == "joint_silent");
  CHECK(world.page.state()["last_stop"]["part"] == "leg_c");
  world.run(0.2);
  CHECK(warns(world.page, "part_missing", "leg_c"));
  // Clearing asks every servo first.
  const auto id = world.page.next_id;
  world.page.ask({{"t", "clear_stop"}});
  world.run(4);
  CHECK(world.page.result(id)["error"] == "joint_silent");
  CHECK(world.status() == "stopped");
}

TEST_CASE("answers that are late for a moment are no silent servo; when it goes on, the robot stops") {
  Walking world;
  world.board.answers_lost = true;
  world.walk(0.9);
  CHECK(world.status() == "moving");
  world.board.answers_lost = false;
  world.walk(1);
  CHECK(world.status() == "moving");
  world.board.answers_lost = true;
  const Time begin = world.clock.time;
  while (world.status() == "moving" && world.clock.time < begin + 10) world.walk(0.05);
  CHECK(world.clock.time - begin < 1.5);  // motion data goes on, so it is not the supply
  CHECK(world.page.state()["last_stop"]["reason"] == "joint_silent");
}

TEST_CASE("missing plans: second target, ending, stop; and the robot is at rest") {
  Walking world;
  world.walk(1);
  world.run(0.02);
  world.motion_makes = nullptr;
  std::vector<std::string> used;
  const Time begin = world.clock.time;
  while (world.status() == "moving" && world.clock.time < begin + 1) world.walk(0.05);
  for (std::size_t i = world.rounds_for_motion.size() - 4; i < world.rounds_for_motion.size(); ++i)
    used.push_back(world.rounds_for_motion[i]["last_plan"]["used"]);
  CHECK(world.page.state()["last_stop"]["reason"] == "walking_silent");
  CHECK(world.clock.time - begin <= 0.31);
  CHECK(std::ranges::find(used, "second") != used.end());
  CHECK(std::ranges::find(used, "ending") != used.end());
  REQUIRE(world.until([&] { return world.status() == "stopped"; }, 2));
  CHECK(world.board.servos[0].goal == doctest::Approx(0));
  CHECK(world.page.state()["counters"]["plans_missed"].get<int>() >= 3);
  CHECK(world.page.state()["counters"]["held_up"] == 1);
}

TEST_CASE("two missing plans in a row hold a walk up, and that is counted") {
  Walking world;
  world.walk(1);
  world.motion_makes = [&, n = 0](const json& round) mutable -> json {
    ++n;
    return n == 10 || n == 11 || n == 30 || n == 31 || n == 40 ? json(nullptr) : world.make_plan(round);
  };
  world.wish_for(world.page, 2, {{"velocity", {0.1, 0.0, 0.0}}});
  CHECK(world.status() == "moving");
  CHECK(world.page.state()["counters"]["plans_missed"] == 5);
  CHECK(world.page.state()["counters"]["held_up"] == 2);
}

TEST_CASE("one missing plan is bridged") {
  Walking world;
  world.walk(1);
  world.motion_makes = [&, n = 0](const json& round) mutable -> json {
    return ++n % 5 == 0 ? json(nullptr) : world.make_plan(round);
  };
  world.wish_for(world.page, 3, {{"velocity", {0.1, 0.0, 0.0}}});
  CHECK(world.status() == "moving");
  CHECK(world.page.state()["counters"]["plans_missed"].get<int>() >= 5);
  CHECK(world.page.state()["counters"]["held_up"] == 0);
}

TEST_CASE("without motion while standing: nothing is latched, walking is refused") {
  World world;
  world.start();
  TestClient page = world.new_page();
  world.run(2);
  world.stand_up(page);
  keep_for(world, page, 2);
  CHECK(page.state()["status"] == "ready");
  CHECK(page.ask({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}})["error"] == "motion_missing");
  CHECK(page.state()["cannot"]["walk"] == "motion_missing");
  CHECK(warns(page, "motion_missing"));
}

TEST_CASE("tilted: stop; clearing, lying down and turning off wait until it was level for 2 s") {
  Walking world;
  world.board.pull = {9.81 * std::sin(0.7), 0, 9.81 * std::cos(0.7)};
  world.page.tell({{"t", "keep"}});
  REQUIRE(world.until([&] { return world.status() == "stopped"; }, 3));
  CHECK(world.page.state()["last_stop"]["reason"] == "tilted");
  world.page.lease.clear();
  world.run(2);
  CHECK(world.page.state()["tilt"][1].get<double>() == doctest::Approx(-0.7).epsilon(0.02));
  for (const char* command : {"clear_stop", "lie_down", "motors_off"}) {
    CHECK(world.page.ask({{"t", command}})["error"] == "tilted");
    CHECK(world.page.state()["cannot"][command] == "tilted");
  }
  world.board.pull = {0, 0, 9.81};
  world.run(1.5);
  CHECK(world.page.ask({{"t", "clear_stop"}})["error"] == "tilted");
  world.run(2.5);
  const auto id = world.page.next_id;
  world.page.ask({{"t", "clear_stop"}});
  world.run(1);
  CHECK(world.page.result(id)["ok"] == true);
}

TEST_CASE("a silent board: not known, one new opening, and stopped when it answers again") {
  Walking world;
  world.walk(1);
  world.board.silent = true;
  const int opens = world.board.opens;
  world.run(0.35);
  CHECK(world.status() == "not_known");
  CHECK(world.page.state()["last_end"]["reason"] == "board_silent");
  CHECK(world.page.ask({{"t", "take"}})["error"] == "board_not_known");
  CHECK(warns(world.page, "board_silent"));
  CHECK(world.page.ask({{"t", "stop"}})["ok"] == true);
  world.run(20);
  CHECK(world.status() == "not_known");
  CHECK(world.board.opens == opens + 1);
  world.board.silent = false;
  const auto moves = world.board.moves.size();
  world.run(1);
  CHECK(world.status() == "stopped");
  CHECK(world.board.moves.size() == moves);
}

TEST_CASE("a board that was away without anybody's stop is stopped for that reason") {
  Walking world;
  world.board.silent = true;
  world.run(2);
  world.board.silent = false;
  world.run(1);
  CHECK(world.status() == "stopped");
  CHECK(world.page.state()["last_stop"]["reason"] == "board_silent");
}

TEST_CASE("a port that is gone is looked for every 2 s") {
  World world;
  world.board.no_port = true;
  world.start();
  TestClient page = world.new_page();
  world.run(9);
  CHECK(world.board.opens == 5);
  CHECK(page.state()["status"] == "not_known");
  world.board.no_port = false;
  world.run(4);
  CHECK(page.state()["status"] == "watching");

  world.board.opened = false;  // unplugged
  world.board.no_port = true;
  world.core->port_gone(world.clock.time);
  world.run(1);
  CHECK(page.state()["status"] == "not_known");
  world.board.no_port = false;
  world.run(4);
  CHECK(page.state()["status"] == "stopped");
}

TEST_CASE("told to end: rest, 2 s of sound, down, limp, gone") {
  Walking world;
  bool stopped = false;
  SUBCASE("in control") {}
  SUBCASE("walking") { world.walk(1); }
  SUBCASE("after a person's stop") {
    world.page.tell({{"t", "stop"}});
    world.run(0.5);
    stopped = true;
  }
  world.core->end(world.clock.time);
  REQUIRE(world.until([&] { return world.core->ended(); }, 20));
  CHECK(world.board.pitches() == world.tones(Chime::sleep, stopped ? 3 : 1));  // for 5 s, or for 2
  CHECK(world.page.state()["force"] == "limp");
  CHECK(world.page.state()["posture"] == "lying");
  CHECK(world.page.state()["last_end"]["reason"] == (stopped ? "stopped" : "shutting_down"));
}

TEST_CASE("told to end, and stopped on the way: it holds and ends") {
  Walking world;
  world.core->end(world.clock.time);
  world.run(3);
  CHECK(world.status() == "lying_down");
  world.page.tell({{"t", "stop"}});
  REQUIRE(world.until([&] { return world.core->ended(); }, 1));
  CHECK(world.board.servos[0].holding);
}

TEST_CASE("told to end with limp servos, without supply or with a silent board: at once") {
  World world;
  SUBCASE("limp") { world.start(); }
  SUBCASE("no supply") {
    world.board.power = Supply::off;
    world.start();
  }
  SUBCASE("silent") {
    world.board.silent = true;
    world.start();
  }
  world.run(4);
  world.core->end(world.clock.time);
  CHECK(world.until([&] { return world.core->ended(); }, 0.1));
}

TEST_CASE("heat moves a robot that a person stopped, after 5 s of sound; stopped again it holds for good") {
  const Folder folder("heat");
  Walking world(test_robot(), test_settings(), folder.path);
  world.page.tell({{"t", "stop"}});
  world.run(0.5);
  world.board.servos[1].temperature = 82;
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 3));
  CHECK(world.page.state()["lie_down_in"].get<double>() > 4);
  const Time begin = world.clock.time;
  REQUIRE(world.until([&] { return world.page.state().contains("playing"); }));
  CHECK(world.clock.time - begin == doctest::Approx(5).epsilon(0.03));
  world.page.tell({{"t", "stop"}});
  world.run(0.05);
  world.board.sounds.clear();  // silent from then on: see the end

  SUBCASE("the guard goes on") {}
  SUBCASE("the guard restarts") {
    world.run(0.1);
    world.start();
    world.page = world.new_page();
  }
  world.run(60);
  CHECK(world.status() == "stopped");
  CHECK(world.board.sounds.empty());
  CHECK(world.page.state()["force"] == "holding");
  // Asked for, it goes down.
  world.page.lease.clear();
  const auto id = world.page.next_id;
  world.page.ask({{"t", "lie_down"}});
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }));
  CHECK(world.page.result(id)["ok"] == true);
}

TEST_CASE("a servo that lets go by itself: stop, and it gets no target until it is armed again") {
  Walking world;
  world.board.servos[1].holding = false;
  world.page.tell({{"t", "keep"}});
  REQUIRE(world.until([&] { return world.status() == "stopped"; }, 3));
  CHECK(world.page.state()["last_stop"]["part"] == "leg_b");
  const auto moves = world.board.moves.size();
  world.board.servos[1].angle = 0.4;
  world.run(8);
  CHECK(world.board.moves.size() == moves);
  CHECK(world.page.state()["force"] == "mixed");
  CHECK(warns(world.page, "motor_off", "leg_b"));
}

TEST_CASE("without a calibration the robot stands up and lies down, and nothing is said about it") {
  json settings = test_settings();
  for (auto& joint : settings["joint"]) joint.erase("offset");
  Walking world(test_robot(), settings);
  CHECK(world.page.state()["warnings"] == json::array());
  world.page.tell({{"t", "lie_down"}});
  CHECK(world.until([&] { return world.page.state()["force"] == "limp"; }));
}

TEST_CASE("another servo than the one calibrated is named, and forbids nothing") {
  json settings = test_settings();
  settings["joint"]["leg_b"]["offset"] = -9;
  World world(test_robot(), settings);
  world.start();
  TestClient page = world.new_page();
  world.run(5);
  CHECK(warns(page, "servo_exchanged", "leg_b"));
  CHECK_FALSE(warns(page, "servo_exchanged", "leg_a"));
  page.take();
  page.arm();
  CHECK(page.state()["status"] == "ready");
}

TEST_CASE("settings with a mistake, looser settings and a release on trial forbid arming") {
  json settings = test_settings();
  std::string error = "settings_refused";
  SUBCASE("mistake") { settings["refused"] = {{{"line", 3}}}; }
  SUBCASE("looser") { settings["joint"]["leg_a"]["limits"] = {-1.2, 1.0}; }
  SUBCASE("none") { settings = json(); }
  SUBCASE("trial") { error = "on_trial"; }
  World world(test_robot(), settings);
  world.start();
  world.core->set_on_trial(error == "on_trial");
  TestClient page = world.new_page();
  world.run(3);
  page.take();
  CHECK(page.ask({{"t", "arm"}})["error"] == error);
  CHECK(page.state()["cannot"]["arm"] == error);
}

TEST_CASE("an expected servo that never answered: arming refused, named") {
  World world;
  world.board.servos[3].silent = true;
  world.start();
  TestClient page = world.new_page();
  world.run(5);
  CHECK(page.state()["status"] == "watching");
  CHECK(warns(page, "part_missing", "hand"));
  page.take();
  CHECK(page.ask({{"t", "arm"}})["error"] == "part_missing");
  CHECK(page.ask({{"t", "arm"}})["part"] == "hand");
}

TEST_CASE("a servo that is limp when heat lies the robot down: no jump, and none at all where a person turned it off") {
  Walking world;
  bool person = false;
  SUBCASE("it let go by itself") {
    world.board.servos[3].holding = false;
    REQUIRE(world.until([&] { return world.status() == "stopped"; }, 3));
  }
  SUBCASE("a person turned it off") {
    person = true;
    world.page.tell({{"t", "stop"}});
    world.run(0.3);
    turn_off(world, "hand");
  }
  world.run(0.5);
  world.board.servos[3].angle = 0.8;
  world.run(0.5);
  const auto moves = world.board.moves.size();
  world.board.servos[1].temperature = 82;
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 3));
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }));
  double before = 0.8;
  for (std::size_t i = moves; i < world.board.moves.size(); ++i) {
    if (world.board.moves[i].joint != 3) continue;
    CHECK(std::abs(world.board.moves[i].angle - before) <= 0.2 + 1e-6);
    before = world.board.moves[i].angle;
  }
  CHECK(before == doctest::Approx(person ? 0.8 : 0.1));
  CHECK(world.board.servos[1].angle == doctest::Approx(0.7).epsilon(0.01));
}

TEST_CASE("a motor that a person turned off stays off: nobody's absence moves the robot, also after a restart") {
  const Folder folder("off");
  Walking world(test_robot(), test_settings(), folder.path);
  world.board.servos[0].blocked = true;
  while (world.status() != "stopped" && world.clock.time < 1100) world.walk(0.05);
  REQUIRE(world.page.state()["last_stop"]["reason"] == "joint_blocked");
  world.run(1);
  turn_off(world, "leg_a");
  world.run(0.5);
  const auto moves = world.board.moves.size();
  SUBCASE("the guard goes on") {}
  SUBCASE("the guard restarts") {
    world.start();
    world.page = world.new_page();
  }
  world.run(60);
  CHECK(world.board.moves.size() == moves);
  CHECK(world.status() == "stopped");
  CHECK(world.page.state()["last_stop"]["reason"] == "joint_blocked");
  // The stop is cleared, nobody arms, and the page leaves: the others bring the robot down.
  world.page.ask({{"t", "clear_stop"}});
  world.run(20);
  CHECK(world.page.state()["force"] == "limp");
  for (std::size_t i = moves; i < world.board.moves.size(); ++i) CHECK(world.board.moves[i].joint != 0);
}

TEST_CASE("lying down with a joint outside its limits: it comes back as slowly as any other") {
  // Of the hand, left there by other software; of a leg, because a calibration is narrower than where it stands.
  for (const JointIndex joint : {JointIndex{3}, JointIndex{0}})
    for (const std::string cause : {"asked", "told to end", "heat", "nobody in control"})
      for (const bool stops : {false, true}) {
        CAPTURE(joint);
        CAPTURE(cause);
        CAPTURE(stops);
        json settings = test_settings();
        const double limit = joint == 3 ? 1.0 : 0.75;
        settings["joint"][joint == 3 ? "hand" : "leg_a"]["limits"] = {-0.1, limit};
        World world(test_robot(), settings);
        for (TestBoard::Servo& servo : world.board.servos) servo.holding = true;
        world.board.servos[joint].angle = limit + 0.4;
        for (TestBoard::Servo& servo : world.board.servos) servo.goal = servo.angle;
        world.start();
        TestClient page = world.new_page();
        world.run(2);
        if (cause == "asked") page.ask({{"t", "lie_down"}});
        if (cause == "told to end") world.core->end(world.clock.time);
        if (cause == "heat") world.board.servos[1].temperature = 90;
        if (cause == "nobody in control" && page.state()["status"] == "stopped") {
          const auto id = page.next_id;
          page.ask({{"t", "clear_stop"}});
          world.run(1);
          page.tell({{"t", "release"}, {"lease", page.result(id)["lease"]}});
        }
        const auto& moves = world.board.moves;
        REQUIRE(world.until([&] { return world.board.servos[joint].angle < limit + 0.39; }));
        if (stops) {  // it holds on the way
          page.tell({{"t", "stop"}});
          world.run(3);
          CHECK(world.board.servos[joint].angle > limit);
          CHECK(world.board.servos[joint].holding);
          const auto id = page.next_id;
          page.ask({{"t", "clear_stop"}});
          world.run(1);
          page.lease = page.result(id)["lease"];
          page.ask({{"t", "arm"}});
          world.run(1);
          if (cause != "heat")  // which lies it down again
            CHECK(page.result(id + 1)["ok"] == true);
        } else {
          REQUIRE(world.until([&] { return page.state()["force"] == "limp"; }));
        }
        double before = limit + 0.4;
        for (const TestBoard::Move& move : moves) {
          if (move.joint != joint) continue;
          CHECK(move.angle <= before + 1e-9);
          CHECK(before - move.angle < 0.14);  // the whole way takes the time of the first step, at least 0.5 s
          before = move.angle;
        }
        if (!stops) CHECK(before == doctest::Approx(joint == 3 ? 0.1 : 0.7));
        CHECK(std::ranges::none_of(world.logged, [](const std::string& line) { return line.starts_with("the last"); }));
      }
}

TEST_CASE("the board was silent while the servos lost their power: the robot lies, and does not walk off") {
  Walking world;
  world.board.silent = true;
  world.run(0.5);
  world.board.power = Supply::off;
  world.run(0.5);
  world.lay();  // it fell
  world.board.power = Supply::on;
  world.run(0.5);
  world.board.silent = false;
  bool stood = false;
  for (int i = 0; i < 300; ++i) {
    world.run(0.01);
    stood = stood || world.page.state()["posture"] == "standing";
  }
  CHECK(world.page.state()["posture"] == "lying");
  const auto id = world.page.next_id;
  world.page.ask({{"t", "clear_stop"}});
  world.run(1);
  world.page.lease = world.page.result(id)["lease"];
  world.page.arm();
  CHECK(world.page.ask({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}})["error"] == "wrong_posture");
}

TEST_CASE("after a silent board the posture is not known before every leg servo said that it holds") {
  Walking world;
  world.board.silent = true;
  world.run(0.5);
  CHECK(world.page.state()["posture"] == "not_known");
  world.board.servos[2].silent = true;
  world.board.silent = false;
  world.run(3);
  CHECK(world.page.state()["posture"] == "not_known");
  world.board.servos[2].silent = false;
  world.run(1);
  CHECK(world.page.state()["posture"] == "standing");
}

TEST_CASE("tilted, then a silent tilt sensor: after 5 s a person decides, and nothing moves by itself") {
  Walking world;
  world.board.pull = {9.81, 0, 0};
  world.run(1);
  REQUIRE(warns(world.page, "tilted"));
  world.board.no_imu = true;
  world.board.pull = {0, 0, 9.81};
  world.page.lease.clear();
  world.run(4);
  for (const char* command : {"clear_stop", "lie_down", "motors_off"})
    CHECK(world.page.ask({{"t", command}})["error"] == "tilted");
  const auto moves = world.board.moves.size();
  world.run(60);
  CHECK(world.board.moves.size() == moves);
  CHECK(world.page.state()["force"] == "holding");
  CHECK(warns(world.page, "no_tilt"));
  CHECK_FALSE(warns(world.page, "tilted"));
  SUBCASE("a motor can be turned off") {
    turn_off(world, "leg_a");
    CHECK_FALSE(world.board.servos[0].holding);
  }
  SUBCASE("it can lie down") {
    CHECK(world.page.ask({{"t", "lie_down"}})["ok"] == true);
    CHECK(world.until([&] { return world.page.state()["force"] == "limp"; }, 10));
  }
  SUBCASE("the stop can be cleared, but the robot does not walk; left alone it lies down") {
    const auto id = world.page.next_id;
    world.page.ask({{"t", "clear_stop"}});
    world.run(1);
    REQUIRE(world.page.result(id)["ok"] == true);
    CHECK(world.page.state()["cannot"]["walk"] == "part_missing");
    CHECK(world.until([&] { return world.page.state()["force"] == "limp"; }, 25));
  }
  SUBCASE("the sensor is back, and the robot is tilted") {
    world.board.pull = {9.81, 0, 0};
    world.board.no_imu = false;
    world.run(0.5);
    CHECK(world.page.state()["cannot"]["clear_stop"] == "tilted");
  }
}

TEST_CASE("a board that was away for longer than temperatures count: nothing moves when it returns") {
  Walking world;
  bool person = true;
  SUBCASE("cable pulled after a person's stop") {
    world.page.tell({{"t", "stop"}});
    world.run(0.5);
    world.board.opened = false;
    world.board.no_port = true;
    world.core->port_gone(world.clock.time);
  }
  SUBCASE("silent after a person's stop, with a servo that was hot before") {
    world.page.tell({{"t", "stop"}});
    world.board.servos[1].temperature = 82;
    REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 5));
    world.board.silent = true;
    world.run(1);
    world.board.servos[1].temperature = 60;  // it cooled meanwhile
  }
  SUBCASE("silent, nobody stopped it") {
    person = false;
    world.board.silent = true;
  }
  world.run(40);
  CHECK(world.status() == "not_known");
  const auto moves = world.board.moves.size();
  world.board.silent = world.board.no_port = false;
  world.run(person ? 60 : 11);
  CHECK(world.status() == "stopped");
  CHECK(world.board.moves.size() == moves);
  CHECK(world.page.state()["force"] == "holding");
  // A temperature that is missing from now on counts from now on.
  world.board.servos[2].no_temperature = true;
  CHECK(world.until([&] { return world.status() == "lying_down"; }, 40));
}

TEST_CASE("tilted: nobody's absence lies the robot down before it was level again") {
  Walking world;
  world.board.pull = {9.0, 0, 3.0};
  world.run(40);
  CHECK(world.status() == "stopped");
  CHECK(world.page.state()["force"] == "holding");
  CHECK_FALSE(world.page.state().contains("lie_down_in"));
  world.board.pull = {0, 0, 9.81};
  world.run(11);
  CHECK(world.status() == "stopped");
  CHECK(world.until([&] { return world.page.state()["force"] == "limp"; }, 10));
}

TEST_CASE("tilted while lying down: it stops, but not when heat lies it down") {
  Walking world;
  bool heat = false;
  SUBCASE("asked") {
    world.page.ask({{"t", "lie_down"}});
    world.run(0.3);
  }
  SUBCASE("asked, with a stop latched") {
    world.page.tell({{"t", "stop"}});
    world.run(0.3);
    world.page.lease.clear();
    world.page.ask({{"t", "lie_down"}});
    world.run(0.3);
  }
  SUBCASE("heat") {
    heat = true;
    world.board.servos[1].temperature = 82;
    REQUIRE(world.until([&] { return world.page.state().value("playing", "") == "lie_down"; }, 10));
  }
  REQUIRE(world.status() == "lying_down");
  world.board.pull = {9.5, 0, -2.0};
  world.run(6);
  CHECK(world.status() == (heat ? "watching" : "stopped"));
  CHECK(world.page.state()["force"] == (heat ? "limp" : "holding"));
}

TEST_CASE("a joint that is blocked or falls silent stops a lie-down, whoever had stopped the robot before") {
  json file = test_robot();
  file["pose_list"]["lie_down"][0]["seconds"] = 6.0;
  Walking world(file);
  world.page.tell({{"t", "stop"}});
  world.run(0.5);
  world.page.lease.clear();
  const char* reason = "";
  SUBCASE("blocked") {
    world.board.servos[1].blocked = true;
    reason = "leg_b does not follow its target";
    REQUIRE(world.page.ask({{"t", "lie_down"}})["ok"] == true);
    world.run(0.2);
  }
  SUBCASE("silent") {
    REQUIRE(world.page.ask({{"t", "lie_down"}})["ok"] == true);
    world.run(1);
    world.board.servos[2].silent = true;
  }
  REQUIRE(world.until([&] { return world.status() == "stopped"; }, 6));
  CHECK(world.board.releases.empty());
  CHECK(world.page.state()["last_stop"]["by"]["kind"] == "page");  // still the person's
  CHECK(world.page.events("stopped").back()["part"] == (*reason != 0 ? "leg_b" : "leg_c"));
  if (*reason != 0) {
    CHECK(std::ranges::find(world.logged, reason) != world.logged.end());
    return;
  }
  // Whoever asks again knows of the silent servo: the others bring the robot down.
  CHECK(world.page.ask({{"t", "lie_down"}})["ok"] == true);
  world.run(12);
  CHECK(world.board.releases.size() > 0);
}

TEST_CASE("what a joint missed before a lie-down began does not stop it") {
  Walking world;
  world.page.tell({{"t", "stop"}});
  world.run(1.5);
  world.page.lease.clear();
  TestBoard::Servo& servo = world.board.servos[1];
  servo.silent = servo.blocked = true;
  servo.angle += 0.3;
  world.run(2);
  servo.silent = false;
  world.run(0.7);  // not long enough to be judged
  servo.blocked = false;
  REQUIRE(world.page.ask({{"t", "lie_down"}})["ok"] == true);
  CHECK(world.until([&] { return world.page.state()["force"] == "limp"; }, 15));
  CHECK(world.page.state()["last_stop"]["by"]["kind"] == "page");
  CHECK(std::ranges::find(world.logged, "leg_b does not follow its target") == world.logged.end());
}

TEST_CASE("a program cannot make its stop a person's by the words it sends") {
  Walking world;
  TestClient program = world.join(Door::ros);
  program.tell({{"t", "stop"}, {"reason", "restarted"}});
  world.run(20);
  CHECK(world.page.state()["force"] == "limp");
}

TEST_CASE("told to end just after a start: it looks first, and lies down when servos hold") {
  Walking world;
  world.start();
  SUBCASE("after its first look began") { world.run(0.1); }
  SUBCASE("before the board said anything") {}
  world.core->end(world.clock.time);
  REQUIRE(world.until([&] { return world.core->ended(); }, 20));
  CHECK_FALSE(world.board.servos[0].holding);
  CHECK(world.board.servos[0].angle == doctest::Approx(0.7).epsilon(0.01));
}

TEST_CASE("a servo that let go a moment before arming ended is made to hold again") {
  int saved = 0;
  for (int k = 0; k < 160; ++k) {  // the moment lies between two answers of the servo; one of these hits it
    Walking world;
    world.page.tell({{"t", "release"}});
    world.run(1 + 0.05 * (k / 20));  // NOLINT(bugprone-integer-division)
    world.page.lease.clear();
    world.page.take();
    const auto id = world.page.next_id;
    world.page.ask({{"t", "arm"}});
    world.run(0.005 * (k % 20));
    if (!world.page.result(id).is_null()) continue;
    world.board.servos[1].holding = false;
    world.run(1);
    if (world.page.result(id)["ok"] != true || world.status() != "ready") continue;
    CHECK(world.board.servos[1].holding);
    ++saved;
  }
  CHECK(saved > 0);
}

TEST_CASE("the robot is heard before it moves by itself or for a program, never for what a page asks") {
  for (const bool sounds : {true, false}) {
    CAPTURE(sounds);
    json settings = test_settings();
    if (!sounds) settings["owner"]["sounds"] = false;
    Walking world(test_robot(), settings);
    CHECK(world.tones(Chime::about_to_move).empty() != sounds);
    CHECK(world.board.sounds.empty());
    world.walk(1);
    const Time asked = world.clock.time;
    REQUIRE(world.page.ask({{"t", "lie_down"}})["ok"] == true);
    REQUIRE(world.until([&] { return world.status() == "lying_down"; }));
    CHECK(world.clock.time - asked < 1);
    const double hand = world.board.servos[1].goal;
    world.run(0.15);
    CHECK(world.board.servos[1].goal != hand);  // at once
    REQUIRE(world.until([&] { return world.status() == "watching"; }));
    CHECK(world.board.sounds.empty());

    TestClient ros = world.join(Door::ros);
    ros.take();
    ros.arm();
    REQUIRE(ros.ask({{"t", "stand"}})["ok"] == true);
    for (int i = 0; i < 80; ++i) {
      ros.tell({{"t", "keep"}});
      world.run(0.05);
    }
    CHECK(world.board.pitches() == world.tones(Chime::about_to_move));
    world.board.sounds.clear();
    REQUIRE(ros.ask({{"t", "lie_down"}})["ok"] == true);
    const double goal = world.board.servos[1].goal;
    world.run(0.4);
    CHECK(world.board.servos[1].goal == goal);  // the time to step back stays, with or without a sound
    world.run(1);
    CHECK(world.board.pitches() == world.tones(Chime::about_to_move));
  }
}

TEST_CASE("alone it stands for the time of the owner's setting: 60 s without one") {
  json settings = test_settings();
  double after = 60;
  SUBCASE("left out") { settings["owner"].erase("lie_down_after"); }
  SUBCASE("90 s") { settings["owner"]["lie_down_after"] = after = 90; }
  Walking world(test_robot(), settings);
  world.page.ask({{"t", "release"}});
  REQUIRE(world.until([&] { return world.page.state().contains("lie_down_in"); }, 5));
  CHECK(world.page.state()["lie_down_in"].get<double>() == doctest::Approx(after + 2).epsilon(0.01));
  world.run(after - 1);
  CHECK(world.status() == "watching");
  CHECK(world.board.sounds.empty());
  world.run(4);
  CHECK(world.status() == "lying_down");
}

TEST_CASE("the time alone that the page sets counts at once") {
  Walking world;
  TestClient web = world.join(Door::web);
  world.page.ask({{"t", "release"}});
  REQUIRE(world.until([&] { return world.page.state().contains("lie_down_in"); }, 5));
  const auto left = [&] { return world.page.state()["lie_down_in"].get<double>(); };
  CHECK(web.ask({{"t", "lie_down_after"}, {"seconds", 90}})["ok"] == true);
  world.run(0.2);
  CHECK(left() == doctest::Approx(92).epsilon(0.02));
  world.run(30);
  CHECK(world.status() == "watching");
  SUBCASE("a shorter one that is over already: it still says so first") {
    CHECK(web.ask({{"t", "lie_down_after"}, {"seconds", 10}})["ok"] == true);
    world.run(1);
    CHECK(world.status() == "watching");
    CHECK_FALSE(world.board.sounds.empty());
    CHECK(world.until([&] { return world.status() == "lying_down"; }, 3));
  }
  SUBCASE("a longer one while its melody plays: it stands on, and plays it again before it lies down") {
    CHECK(web.ask({{"t", "lie_down_after"}, {"seconds", 40}})["ok"] == true);
    REQUIRE(world.until([&] { return !world.board.sounds.empty(); }, 30));
    CHECK(web.ask({{"t", "lie_down_after"}, {"seconds", 60}})["ok"] == true);
    world.run(3);
    CHECK(world.status() == "watching");
    world.board.sounds.clear();
    REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 30));
    CHECK_FALSE(world.board.sounds.empty());
  }
  SUBCASE("one that the settings may not hold changes nothing, and nobody else may set it") {
    CHECK(web.ask({{"t", "lie_down_after"}, {"seconds", 9.9}})["error"] == "bad_message");
    CHECK(web.ask({{"t", "lie_down_after"}, {"seconds", 601}})["error"] == "bad_message");
    CHECK(world.page.ask({{"t", "lie_down_after"}, {"seconds", 20}})["error"] == "not_allowed");
    CHECK(left() > 55);
  }
}

TEST_CASE("a time alone that the settings may not hold is a mistake in them") {
  for (const double after : {0.0, 9.0, 601.0}) {
    json settings = test_settings();
    settings["owner"]["lie_down_after"] = after;
    const Robot robot = make_robot(test_robot(), settings);
    CHECK(robot.settings_refused);
    CHECK(robot.lie_down_after == 60);
  }
}

TEST_CASE("who comes back while it plays its melody ends it") {
  Walking world;
  world.page.ask({{"t", "release"}});
  REQUIRE(world.until([&] { return !world.board.sounds.empty(); }, 20));
  world.page.take();
  world.run(0.1);
  const auto played = world.board.sounds.size();
  CHECK(played < world.tones(Chime::sleep).size());
  world.run(3);
  CHECK(world.board.sounds.size() == played);
  CHECK(world.status() == "watching");
}

TEST_CASE("heat while it already plays because nobody is in control: the chime of heat takes its place") {
  Walking world;
  world.page.ask({{"t", "release"}});
  REQUIRE(world.until([&] { return !world.board.sounds.empty(); }, 20));
  world.board.servos[1].temperature = 81;
  REQUIRE(world.until([&] { return world.status() == "watching" && world.page.state()["force"] == "limp"; }, 20));
  const std::vector<double> all = world.board.pitches();
  const std::vector<double> heat = world.tones(Chime::must_lie_down);
  REQUIRE(all.size() > heat.size());
  CHECK(std::vector<double>(all.end() - static_cast<std::ptrdiff_t>(heat.size()), all.end()) == heat);
}

TEST_CASE("a stop ends the melody") {
  Walking world;
  world.board.servos[1].temperature = 81;
  REQUIRE(world.until([&] { return !world.board.sounds.empty(); }, 20));
  world.page.tell({{"t", "stop"}});
  world.run(1.5);  // the robot would try again later
  CHECK(world.status() == "stopped");
  CHECK(world.board.sounds.size() < world.tones(Chime::must_lie_down).size());
}

// Raises the body first, as the list of the ROSpider does.
json robot_that_rises_to_lie_down() {
  json file = test_robot();
  file["pose_list"]["lie_down"] =
      json::parse(R"([{"seconds": 0.5, "joints": {"leg_a": 0.0, "leg_b": 0.0, "leg_c": 0.0}},
                      {"seconds": 1.0, "joints": {"leg_a": 0.7, "leg_b": 0.7, "leg_c": 0.7, "hand": 0.1}}])");
  return file;
}

TEST_CASE("a silent servo does not keep the guard from reading the temperatures of the others") {
  Walking world;
  world.board.servos[1].silent = true;
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }, 60));
  world.run(20);
  CHECK(warns(world.page, "part_missing", "leg_b"));
  CHECK_FALSE(warns(world.page, "no_temperature"));
}

// It lay down once, became limp, and nothing has moved since, for longer than any rule waits.
void lies_for_good(Walking& world) {
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }, 60));
  REQUIRE(world.until([&] { return world.status() == "stopped"; }, 5));
  const auto moves = world.board.moves.size();
  const auto sounds = world.board.sounds.size();
  const auto lists = world.page.events("lying_down").size();
  world.run(120);
  CHECK(world.board.moves.size() == moves);
  CHECK(world.board.sounds.size() == sounds);
  CHECK(world.page.events("lying_down").size() == lists);
  CHECK(world.page.state()["force"] == "limp");
  world.core->end(world.clock.time);
  world.run(0.2);
  CHECK(world.core->ended());
  CHECK(world.page.events("lying_down").size() == lists);
}

TEST_CASE("servos that stay silent: the robot lies down once and becomes limp") {
  std::vector<std::size_t> dead;
  SUBCASE("a leg") { dead = {1}; }
  SUBCASE("the hand") { dead = {3}; }
  SUBCASE("two legs") { dead = {0, 2}; }
  SUBCASE("a leg and the hand") { dead = {1, 3}; }
  Walking world(robot_that_rises_to_lie_down());
  for (const std::size_t j : dead) world.board.servos[j].silent = true;
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 40));
  lies_for_good(world);
  CHECK(world.page.events("lying_down").size() == 1);
  CHECK(warns(world.page, "part_missing"));  // it is still named
}

TEST_CASE("a servo that is silent only sometimes does not keep the robot from becoming limp") {
  for (const double silent : {0.1, 0.3, 1.0, 4.0})
    for (const double answers : {0.05, 0.2, 1.0}) {
      CAPTURE(silent);
      CAPTURE(answers);
      Walking world(robot_that_rises_to_lie_down());
      world.page.tell({{"t", "stop"}});  // so that only the protection of the servos lies it down
      world.board.volts = 9.2;
      const auto flicker = [&](double seconds) {
        for (const Time end = world.clock.time + seconds; world.clock.time < end;) {
          world.board.servos[1].silent = true;
          world.run(silent);
          world.board.servos[1].silent = false;
          world.run(answers);
        }
      };
      flicker(40);
      CHECK(world.page.state()["force"] == "limp");
      const auto moves = world.board.moves.size();
      flicker(60);
      CHECK(world.board.moves.size() == moves);
      CHECK(world.page.events("lying_down").size() == 1);
    }
}

TEST_CASE("a silent servo that answers again while the robot lies down, or afterward, becomes limp with the others") {
  double after = 0;
  SUBCASE("during the sound") { after = 1; }
  SUBCASE("on the way") { after = 2.5; }
  SUBCASE("just before the others let go") { after = 3.4; }
  SUBCASE("while they let go") { after = 3.7; }
  SUBCASE("while they let go, later") { after = 5; }
  SUBCASE("when the robot has lain down") { after = 15; }
  SUBCASE("much later") { after = 100; }
  Walking world(robot_that_rises_to_lie_down());
  world.board.servos[1].silent = true;
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 40));
  world.run(after);
  world.board.servos[1].silent = false;
  world.run(2);
  lies_for_good(world);
  CHECK_FALSE(world.board.servos[1].holding);
  CHECK(world.page.events("lying_down").size() == 1);
  // It takes part again.
  world.start();
  world.start_motion();
  world.page = world.new_page();
  world.lay();
  world.run(3);
  world.page.ask({{"t", "clear_stop"}});
  world.run(1);
  world.page.lease.clear();
  world.stand_up(world.page);
}

TEST_CASE("a servo that answers again and still holds is let go, whichever of its answers comes first") {
  for (int phase = 0; phase < 60; ++phase) {
    CAPTURE(phase);
    Walking world;
    world.board.servos[1].silent = true;
    REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }, 60));
    world.run(40 + phase * 0.02);
    REQUIRE(world.board.servos[1].holding);
    world.board.servos[1].silent = false;
    world.run(5);
    CHECK_FALSE(world.board.servos[1].holding);
    CHECK(world.page.events("lying_down").size() == 1);
  }
}

// The simulated board refuses the same: src/hexodus_robot/sim/judge.py.
TEST_CASE("one answer that a limp servo leaves open while arming reads all: no target before it was read again") {
  const Walking standing;  // only for the number of joints
  for (JointIndex joint = 0; joint < standing.robot.joints.size(); ++joint)
    for (int k = 6; k < 19; ++k) {  // the second reading of all is at 10 to 14
      CAPTURE(joint);
      CAPTURE(k);
      Walking world;
      world.page.ask({{"t", "lie_down"}});
      REQUIRE(world.until([&] { return world.page.state()["force"] == "limp" && world.status() == "watching"; }));
      world.run(1);
      const std::size_t before = world.board.moves.size();
      world.page.lease.clear();
      world.page.take();
      const auto id = world.page.next_id;
      world.page.ask({{"t", "arm"}});
      world.run(0.005 * k);
      world.board.servos[joint].silent = true;
      world.run(0.005);
      world.board.servos[joint].silent = false;
      world.run(1);
      CHECK(world.page.result(id)["ok"] == true);
      CHECK(world.board.moves.size() > before);
      for (std::size_t i = before; i < world.board.moves.size(); ++i) CHECK_FALSE(world.board.moves[i].blind);
    }
}

TEST_CASE("a servo that never answers does not keep the guard from noticing that another let go") {
  Walking world;
  world.board.servos[3].silent = true;
  world.start();
  world.page = world.new_page();
  world.run(5);
  REQUIRE(world.page.state()["holding"][0] == true);
  world.board.servos[0].holding = false;
  CHECK(world.until([&] { return world.page.state()["holding"][0] == false; }, 5));
}

TEST_CASE("a standing robot lies down for a person although a servo is silent") {
  const Folder folder("silent");
  Walking world(test_robot(), test_settings(), folder.path);
  world.page.tell({{"t", "stop"}});
  world.run(0.5);
  world.board.servos[1].silent = true;
  world.run(1);
  SUBCASE("after the board was silent") {
    world.board.silent = true;
    world.run(0.4);
    world.board.silent = false;
    world.run(1);
  }
  SUBCASE("after a restart of the guard, which never heard that servo") {
    world.start();
    world.page = world.new_page();
    world.run(5);
    const auto clear = world.page.next_id;
    world.page.ask({{"t", "clear_stop"}});
    world.run(5);
    CHECK(world.page.result(clear)["error"] == "part_missing");
  }
  world.page.lease.clear();
  const auto id = world.page.next_id;
  world.page.ask({{"t", "lie_down"}});
  REQUIRE(world.until([&] { return !world.page.result(id).is_null(); }));
  CHECK(world.page.result(id)["ok"] == true);
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }));
  CHECK(world.board.servos[0].angle == doctest::Approx(0.7).epsilon(0.05));
  CHECK(world.board.servos[2].angle == doctest::Approx(0.7).epsilon(0.05));
  world.run(120);
  CHECK(world.page.events("lying_down").size() == 1);
}

TEST_CASE("limp servos do not take hold for a lie-down while one is silent") {
  World world;
  world.board.servos[0].angle = 0.2;
  world.start();
  TestClient page = world.new_page();
  SUBCASE("it never answered") { world.board.servos[1].silent = true; }
  SUBCASE("it fell silent") {}
  world.run(4);
  world.board.servos[1].silent = true;
  world.run(1);
  const auto id = page.next_id;
  page.ask({{"t", "lie_down"}});
  world.run(5);
  CHECK(page.result(id)["ok"] == false);
  CHECK(world.board.moves.empty());
}

TEST_CASE("a servo that falls silent before the robot stands up: refused, and nothing moves") {
  World world;
  world.start();
  TestClient page = world.new_page();
  world.run(2);
  world.board.servos[1].silent = true;
  world.run(1);
  page.take();
  const auto id = page.next_id;
  page.ask({{"t", "arm"}});
  world.run(5);
  CHECK(page.result(id)["error"] == "joint_silent");
  world.run(120);
  CHECK(world.board.moves.empty());
  CHECK(page.state()["force"] == "limp");
}

TEST_CASE("a robot that lies is not raised to lie down because a silent leg was last read while it stood") {
  Walking world(robot_that_rises_to_lie_down());
  world.board.servos[1].silent = true;
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }, 60));
  world.run(5);
  CHECK(world.page.state()["posture"] == "lying");
  for (const std::size_t j : {0, 2, 3}) {  // the board made them hold by itself
    world.board.servos[j].holding = true;
    world.board.servos[j].goal = world.board.servos[j].angle;
  }
  const auto moves = world.board.moves.size();
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 30));
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }, 30));
  for (std::size_t i = moves; i < world.board.moves.size(); ++i)
    if (world.board.moves[i].joint != 3) CHECK(world.board.moves[i].angle == doctest::Approx(0.7).epsilon(0.05));
}

TEST_CASE("a refused request to lie down does not take back that a person stopped it") {
  Walking world;
  world.board.volts = 9.2;
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 20));
  world.page.tell({{"t", "stop"}});
  world.run(1);
  turn_off(world, "hand");
  world.run(1);
  const auto id = world.page.next_id;
  world.page.lease.clear();
  world.page.ask({{"t", "lie_down"}});
  for (int i = 0; i < 1000 && world.page.result(id).is_null(); ++i) {  // somebody turns the hand
    world.board.servos[3].angle -= 0.0015;
    world.run(0.005);
  }
  REQUIRE(world.page.result(id)["error"] == "joint_moving");
  world.run(60);
  CHECK(world.page.events("lying_down").size() == 1);
  CHECK(world.status() == "stopped");
  // A request that is carried out ends it.
  world.page.ask({{"t", "lie_down"}});
  CHECK(world.until([&] { return world.page.state()["force"] == "limp"; }));
}
