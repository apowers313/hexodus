// Limiter, robot files, tilt, battery, rounds and notes, each alone.
#include <doctest.h>

#include <fstream>

#include "world.hpp"

using namespace hexodus::guard;

TEST_CASE("what the servos said before the battery was first measured counts; after an outage it does not") {
  const Robot robot = make_robot(test_robot(), test_settings());
  Health health(robot);
  for (JointIndex j = 0; j < robot.joints.size(); ++j) health.add(Reading{j, What::holding, 1.0, 1});
  CHECK(health.force() == Force::holding);
  health.set_supply(Supply::on, 1.5);
  CHECK(health.force() == Force::holding);
  health.set_supply(Supply::off, 2);
  CHECK(health.force() == Force::limp);
  health.set_supply(Supply::on, 3);
  CHECK(health.force() == Force::not_known);
}

TEST_CASE("the limiter lets good targets pass and corrects others, saying so") {
  const Robot robot = make_robot(test_robot(), test_settings());
  Health health(robot);
  Limiter limiter(robot);
  for (JointIndex j = 0; j < 4; ++j) health.add(Reading{j, What::position, 0.0, 1});
  JointSet all(0b1111);
  JointSet changed;
  SafeTargets safe = limiter.check({1, {0.19, 0, 0, 0}, all}, health, 1, changed);
  CHECK(changed.none());
  CHECK(safe.targets().size() == 4);
  SUBCASE("limit") {
    safe = limiter.check({2, {1.3, 0, 0, 0}, all}, health, 2, changed);
    CHECK(changed == JointSet(1));
    CHECK(safe.targets()[0].angle < 0.4);
  }
  SUBCASE("found outside the limits") {
    limiter.forget(all);
    health.add(Reading{0, What::position, 1.5, 2});
    CHECK(limiter.check({2, {1.0, 0, 0, 0}, all}, health, 2, changed).targets()[0].angle > 1.29);  // not at once
    CHECK(changed == JointSet(1));
    changed.reset();
    limiter.forget(all);
    CHECK(limiter.check({3, {1.5, 0, 0, 0}, all}, health, 3, changed).targets()[0].angle == 1.5);
    CHECK(limiter.check({4, {1.4, 0, 0, 0}, all}, health, 4, changed).targets()[0].angle == 1.4);
    CHECK(changed.none());
    CHECK(limiter.check({5, {1.45, 0, 0, 0}, all}, health, 5, changed).targets()[0].angle == 1.4);  // never out again
    CHECK(changed == JointSet(1));
  }
  SUBCASE("jump") {
    safe = limiter.check({2, {0.19, -0.9, 0, 0}, all}, health, 2, changed);
    CHECK(changed == JointSet(2));
    CHECK(safe.targets()[1].angle == doctest::Approx(-0.202));
  }
  SUBCASE("old") {
    CHECK(limiter.check({1, {0.19, 0, 0, 0}, all}, health, 2, changed).targets().empty());
    CHECK(changed == all);
  }
  SUBCASE("not a number") {
    safe = limiter.check({2, {std::nan(""), 0, 0, 0}, all}, health, 2, changed);
    CHECK(changed == JointSet(1));
    CHECK(safe.targets().size() == 3);
  }
}

TEST_CASE("the robot files of this repository load") {
  const std::string root = HEXODUS_ROOT;
  json file;
  const Robot robot = load_robot(root + "/robots/rospider/robot.json", root + "/does-not-exist.json", file);
  CHECK(robot.joints.size() == 24);
  CHECK(robot.settings_refused);
  CHECK(robot.power.lie_down == doctest::Approx(9.6));
  CHECK(robot.carrying.count() == 18);
  CHECK(robot.find("gripper").has_value());
  CHECK_THROWS(load_robot(root + "/README.md", root + "/does-not-exist.json", file));
}

TEST_CASE("mistakes in the robot file end the program; in the settings they forbid arming") {
  json file = test_robot();
  SUBCASE("format") { file["format"] = 2; }
  SUBCASE("limits") { file["joint"][0]["limits"] = {1.0, -1.0}; }
  SUBCASE("kind") { file["joint"][0]["kind"] = "torque"; }
  SUBCASE("pose list outside") { file["pose_list"]["stand"][0]["joints"]["leg_a"] = 1.5; }
  SUBCASE("unknown joint") { file["pose_list"]["stand"][0]["joints"]["tail"] = 0.5; }
  CHECK_THROWS(make_robot(file, test_settings()));
}

TEST_CASE("the zero point of a knee may be one tooth off, that of a hip hardly") {
  const json file = json::parse(std::ifstream(std::string(HEXODUS_ROOT) + "/robots/rospider/robot.json"));
  json settings = {{"owner", {{"robot", "rospider"}, {"power", "lipo-3s"}}}, {"speed", file["body"]["max_speed"]}};
  for (const json& joint : file["joint"])
    settings["joint"][joint["name"].get<std::string>()] = {{"limits", joint["limits"]}, {"zero", 0.0}};
  settings["joint"]["lf_lower"]["zero"] = 0.2513;
  Robot robot = make_robot(file, settings);
  CHECK_FALSE(robot.settings_refused);
  CHECK_FALSE(robot.settings_disagree);
  CHECK(robot.joints[2].zero == 0.2513);
  settings["joint"]["lf_hip"]["zero"] = 0.0349;
  robot = make_robot(file, settings);
  CHECK(robot.settings_disagree);
  CHECK(robot.joints[0].zero == 0);
}

TEST_CASE("narrower settings count, looser ones do not") {
  json settings = test_settings();
  settings["speed"]["x"] = 0.05;
  settings["joint"]["hand"]["limits"] = {-0.5, 0.5};
  settings["joint"]["leg_a"]["zero"] = 0.015;
  Robot robot = make_robot(test_robot(), settings);
  CHECK(robot.max_speed[0] == 0.05);
  CHECK(robot.joints[3].high == 0.5);
  CHECK(robot.joints[0].zero == 0.015);
  CHECK_FALSE(robot.settings_disagree);
  settings["speed"]["x"] = 0.5;
  CHECK(make_robot(test_robot(), settings).settings_disagree);
  CHECK(make_robot(test_robot(), settings).max_speed[0] == 0.2);
  settings = test_settings();
  settings["joint"]["leg_a"]["zero"] = 0.3;
  CHECK(make_robot(test_robot(), settings).settings_disagree);
  settings = test_settings();
  settings["tilt"] = {{"acceleration", {0.0, 0.9, 9.77}}, {"turn", {0.0, 0.0, 0.0}}};  // 5 degrees
  CHECK_FALSE(make_robot(test_robot(), settings).settings_disagree);
  CHECK(make_robot(test_robot(), settings).level_acceleration.has_value());
  for (const json& slope : {json{0.0, 2.2, 9.5}, json{0.0, 6.93, 6.93}, json{0.0, 0.0, -9.81}, json{0.0, 0.0, 0.0}}) {
    settings["tilt"]["acceleration"] = slope;
    CHECK(make_robot(test_robot(), settings).settings_disagree);
    CHECK_FALSE(make_robot(test_robot(), settings).level_acceleration.has_value());
  }
  settings["tilt"]["acceleration"] = {0.0, 0.0, 9.81};
  for (const auto& [turn, at_rest] : {std::pair{json{0.0, -0.35, 0.0}, true}, std::pair{json{0.6, 0.0, 0.0}, false},
                                      std::pair{json{-0.3, 0.3, 0.0}, false}}) {
    settings["tilt"]["turn"] = turn;
    CHECK(make_robot(test_robot(), settings).settings_disagree == !at_rest);
    CHECK(make_robot(test_robot(), settings).level_turn.has_value() == at_rest);
  }
  settings = test_settings();
  settings["joint"]["leg_a"]["limits"] = {-0.5, 0.5};  // the stored motions need 0.7
  CHECK(make_robot(test_robot(), settings).settings_disagree);
}

TEST_CASE("tilt: gravity corrected by the calibration, turn rates in between, shocks hardly count") {
  json settings = test_settings();
  settings["tilt"] = {{"acceleration", {0.5, -0.3, 9.7}}, {"turn", {0.01, 0.0, -0.02}}};
  const Robot robot = make_robot(test_robot(), settings);
  Tilt tilt(robot);
  Time now = 10;
  const auto feed = [&](std::array<double, 3> pull, std::array<double, 3> turn, double seconds) {
    for (int i = 0; i < static_cast<int>(seconds * 100); ++i) tilt.add({now += 0.01, turn, pull});
  };
  CHECK_FALSE(tilt.fresh(now));
  feed({0.5, -0.3, 9.7}, {0.01, 0, -0.02}, 3);
  CHECK(tilt.fresh(now));
  CHECK_FALSE(tilt.fresh(now + 0.6));
  CHECK(tilt.angle() < 0.001);
  feed({30, 0, 9.7}, {0.01, 0, -0.02}, 0.03);  // a foot hits the floor
  CHECK(tilt.angle() < 0.15);
  feed({0.5, -0.3, 9.7}, {0.01, 0, -0.02}, 3);
  feed({0.5, -0.3, 9.7}, {5.01, 0, -0.02}, 0.1);  // it turns to the right while gravity has not said so yet
  CHECK(tilt.roll_pitch()[0] == doctest::Approx(0.5).epsilon(0.2));
}

TEST_CASE("tilt without a calibration: what the sensor of a real robot reads at rest is far from the limit") {
  Tilt tilt(make_robot(test_robot(), test_settings()));
  constexpr double kDegree = 0.0174533;
  // Medians of a robot on a box, 2026-12-30. The filter adds about half a second of the turn rate at rest.
  for (int i = 0; i < 500; ++i)
    tilt.add({i * 0.01, {3.59 * kDegree, 4.77 * kDegree, -0.37 * kDegree}, {0.43, 0.096, 9.84}});
  CHECK(tilt.angle() < 6 * kDegree);
}

TEST_CASE("the battery is judged from ten seconds") {
  Battery battery;
  for (int i = 0; i < 9; ++i) battery.add(12, i);
  CHECK_FALSE(battery.judged(8).has_value());
  for (int i = 9; i < 20; ++i) battery.add(10, i);
  CHECK(battery.judged(19).value_or(0) == doctest::Approx(10));
  CHECK(battery.voltage().value_or(0) == 10);
}

TEST_CASE(
    "the charge is worked out from the voltage at rest, stays calm under load, and is not known without a table") {
  Power power;
  power.battery = true;
  power.charge = {{9.6, 0}, {11.0, 10}, {11.5, 50}, {12.6, 100}};
  Battery battery(power);
  battery.add(11.5, 0);
  CHECK_FALSE(battery.charge(0).has_value());  // as long as there is no mean of ten seconds
  for (int i = 1; i <= 60; ++i) battery.add(11.5, i);
  CHECK(battery.charge(60) == 50);

  // It walks: the voltage sinks by the usual 0.4 V, and once by more. Without the load that would be 32 points.
  for (int i = 61; i <= 90; ++i) battery.add(11.1, i, 0.4);
  CHECK(battery.charge(90) == 50);
  for (int i = 91; i <= 100; ++i) battery.add(11.0, i, 0.4);
  CHECK(battery.charge(100).value_or(0) >= 49);

  // it really sinks: the number follows within some minutes
  for (int i = 101; i <= 900; ++i) battery.add(11.0, i);
  CHECK(battery.charge(900) == 10);
  for (int i = 901; i <= 1800; ++i) battery.add(9.0, i);
  CHECK(battery.charge(1800) == 1);  // 0 is for the guard to say: then the robot lies down

  battery.clear();
  for (int i = 1801; i <= 1812; ++i) battery.add(13.0, i);
  CHECK(battery.charge(1812) == 100);  // another pack: nothing is left of the one before

  Battery unknown;
  for (int i = 0; i < 20; ++i) unknown.add(11.5, i);
  CHECK_FALSE(unknown.charge(19).has_value());
}

TEST_CASE("which round began when") {
  Rounds rounds;
  rounds.set_first(1000);
  CHECK_FALSE(rounds.start_of(1000).has_value());
  for (int i = 1; i <= 300; ++i) rounds.begin(i);
  CHECK(rounds.number() == 1300);
  CHECK(rounds.start_of(1300) == 300);
  CHECK(rounds.start_of(1100) == 100);
  CHECK_FALSE(rounds.start_of(1301).has_value());
  CHECK_FALSE(rounds.start_of(1000).has_value());
  CHECK_FALSE(rounds.start_of(-1).has_value());
}

TEST_CASE("notes: damaged ones are no notes, a damaged stop is a stop, those of another start do not count") {
  const auto folder = std::filesystem::path(HEXODUS_ROOT) / "tmp/guard/parts-notes";
  std::filesystem::remove_all(folder);
  std::filesystem::create_directories(folder);
  const StopRecord stop{7, 12.5, {"page", "Laptop"}, "page_stop", 2};
  {
    Notes notes(folder, "one");
    CHECK_FALSE(notes.read(4).any);
    notes.round(9, 13, Path{{0.1, 0, 0, 0}, {{2, {0, 0, 0, 0}}}, 0});
    notes.stop(&stop, {true, JointSet(0b1000)});
    Notes::Found found = notes.read(4);
    CHECK(found.will.no_lying);
    CHECK(found.will.off == JointSet(0b1000));
    CHECK(found.any);
    CHECK(found.round == 9);
    REQUIRE(found.ending.has_value());
    const Path ending = found.ending.value_or(Path{});
    CHECK(ending.from[0] == 0.1);
    CHECK(ending.length() == 2);
    REQUIRE(found.stop.has_value());
    CHECK(found.stop.value_or(StopRecord{}).by.name == "Laptop");
    CHECK(found.stop.value_or(StopRecord{}).part == 2);
    for (const auto& [old, now] : {std::pair{"stop_button", "page_stop"}, std::pair{"button_k1", "robot_button"}}) {
      const StopRecord before{7, 12.5, {"page", "Laptop"}, old, {}};
      notes.stop(&before);  // as a release before the new words left it
      CHECK(notes.read(4).stop.value_or(StopRecord{}).reason == now);
    }
    CHECK_FALSE(notes.read(3).ending.has_value());
    notes.round(10, 14, std::nullopt);  // shorter than the line before
    CHECK_FALSE(notes.read(4).ending.has_value());
    CHECK(notes.read(4).round == 10);
    CHECK_FALSE(Notes(folder, "two").read(4).any);
    std::ofstream(folder / "guard-stop.json") << "{\"boot\":\"one\",";
    CHECK(notes.read(4).stop.value_or(StopRecord{}).reason == "restarted");
    std::ofstream(folder / "guard-round.json") << "[1,2";
    CHECK_FALSE(notes.read(4).ending.has_value());
    CHECK(notes.stop(nullptr));
    CHECK_FALSE(notes.read(4).stop.has_value());
    std::filesystem::create_directories(folder / "guard-stop.json/in the way");
    CHECK_FALSE(notes.stop(&stop));
    CHECK_FALSE(notes.stop(nullptr));
  }
  std::filesystem::remove_all(folder);
}
