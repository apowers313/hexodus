// Every row of the table in section 10.4, with artificial time.
#include <doctest.h>

#include "world.hpp"

using namespace rospider::guard;

namespace {

bool warns(const TestClient& client, const std::string& code, const std::string& part = "") {
  const json state = client.state();
  for (const json& warning : state.at("warnings"))
    if (warning.at("code") == code && (part.empty() || warning.value("part", "") == part)) return true;
  return false;
}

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
  CHECK(world.board.sounds.back().second == 2);
  REQUIRE(world.until([&] { return world.status() == "watching"; }));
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
  world.board.volts = 11.0;
  world.run(15);
  world.page.lease.clear();
  world.page.take();
  CHECK(world.page.ask({{"t", "arm"}})["error"] == "locked_battery");
  world.board.volts = 11.2;
  keep_for(world, world.page, 15);
  world.page.arm();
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
  world.run(305, 0.01);
  CHECK_FALSE(warns(page, "battery_flat"));
  world.run(12, 0.01);
  CHECK(warns(page, "battery_flat") == !bench);
  CHECK(world.board.sounds.size() == (bench ? 0 : 1));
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
  CHECK(world.clock.time - begin < 3);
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
  CHECK(world.board.sounds.back().second == (stopped ? 5 : 2));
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
  Walking world;
  world.page.tell({{"t", "stop"}});
  world.run(0.5);
  world.board.servos[1].temperature = 82;
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 3));
  CHECK(world.board.sounds.back().second == 5);
  CHECK(world.page.state()["lie_down_in"].get<double>() > 4);
  const Time begin = world.clock.time;
  REQUIRE(world.until([&] { return world.page.state().contains("playing"); }));
  CHECK(world.clock.time - begin == doctest::Approx(5).epsilon(0.03));
  world.page.tell({{"t", "stop"}});
  world.run(60);
  CHECK(world.status() == "stopped");
  CHECK(world.page.state()["force"] == "holding");
  // Asked for, it goes down.
  world.page.lease.clear();
  CHECK(world.page.ask({{"t", "lie_down"}})["ok"] == true);
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }));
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

TEST_CASE("not calibrated: arming is refused, unless a page says that the robot is on a stand") {
  json settings = test_settings();
  bool all = false;
  SUBCASE("one joint") { settings["joint"]["leg_b"]["calibrated"] = false; }
  SUBCASE("another servo was fitted") { settings["joint"]["leg_b"]["offset"] = -9; }
  SUBCASE("no joint") {
    all = true;
    for (auto& joint : settings["joint"]) joint["calibrated"] = false;
  }
  World world(test_robot(), settings);
  world.start();
  TestClient page = world.new_page();
  TestClient ros = world.join(Door::ros);
  world.run(5);
  CHECK(warns(page, "not_calibrated", all ? "" : "leg_b"));
  page.take();
  json refused = page.ask({{"t", "arm"}});
  CHECK(refused["error"] == "not_calibrated");
  CHECK(refused.contains("part") == !all);
  page.arm(true);
  CHECK(page.state()["status"] == "ready");
  world.run(0.1);
  CHECK(page.state()["on_stand"].get<double>() == doctest::Approx(3600).epsilon(0.01));
  page.tell({{"t", "release"}});
  world.run(0.1);
  ros.take();
  CHECK(ros.ask({{"t", "arm"}, {"on_stand", true}})["error"] == "not_allowed");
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

TEST_CASE("a servo that was turned off does not jump to its old target when heat lies the robot down") {
  Walking world;
  world.page.tell({{"t", "stop"}});
  world.run(0.3);
  const json first = world.page.ask({{"t", "motors_off"}, {"joints", {"hand"}}});
  world.page.ask({{"t", "motors_off"}, {"joints", {"hand"}}, {"code", first.at("code")}});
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
  CHECK(before == doctest::Approx(0.1));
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

TEST_CASE("K2 clears a stop from K1 only when the robot is level and at rest") {
  Walking world;
  const auto cleared = [&] { return world.page.events("stop_cleared").size(); };
  SUBCASE("tilted") {
    world.board.pull = {9.0, 0, 3.0};
    world.run(3);
    world.board.press(Button::stop);
    world.run(0.5);
    world.board.press(Button::clear);
    world.run(3);
    CHECK(cleared() == 0);
    CHECK(world.page.state()["last_stop"]["reason"] == "button_k1");
    world.board.pull = {0, 0, 9.81};
    world.run(4);
  }
  SUBCASE("tilted while the servos are asked") {
    world.board.press(Button::stop);
    world.run(0.5);
    world.board.servos[1].silent = true;
    world.board.press(Button::clear);
    world.board.pull = {9.0, 0, 3.0};
    world.run(0.1);
    world.board.servos[1].silent = false;
    world.run(3);
    CHECK(cleared() == 0);
    world.board.pull = {0, 0, 9.81};
    world.run(4);
  }
  SUBCASE("settling") {
    world.walk(1.02);
    world.board.press(Button::stop);
    world.run(0.02);
    REQUIRE(world.status() == "settling");
    world.board.press(Button::clear);
    world.run(2);
    CHECK(cleared() == 0);
    CHECK(world.page.events("ending_played").size() == 1);
  }
  SUBCASE("lying down") {
    world.board.press(Button::stop);
    world.run(0.5);
    world.page.lease.clear();
    REQUIRE(world.page.ask({{"t", "lie_down"}})["ok"] == true);
    world.run(0.8);
    world.board.press(Button::clear);
    REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }, 10));
    CHECK(cleared() == 0);
    world.run(1);
  }
  CHECK(world.status() == "stopped");
  world.board.press(Button::clear);
  world.run(1);
  CHECK(world.status() == "watching");
}

TEST_CASE("K2 clears a stop from K1 without servo supply, as a page clears its own") {
  Walking world;
  world.board.press(Button::stop);
  world.run(0.5);
  world.board.power = Supply::off;
  world.run(3);
  world.board.press(Button::clear);
  world.run(1);
  CHECK(world.status() == "watching");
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
    world.run(0.8);
  }
  SUBCASE("asked, with a stop latched") {
    world.page.tell({{"t", "stop"}});
    world.run(0.3);
    world.page.lease.clear();
    world.page.ask({{"t", "lie_down"}});
    world.run(0.8);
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
