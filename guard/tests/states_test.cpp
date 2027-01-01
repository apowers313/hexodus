// Every arrow of the state table (10.3), and its finer rules.
#include <doctest.h>

#include <cmath>
#include <utility>

#include "errors.hpp"
#include "world.hpp"

using namespace hexodus;
using namespace hexodus::guard;

TEST_CASE("watched, stand up, walk, rest, lie down") {
  Walking world;
  CHECK(world.status() == "ready");
  CHECK(world.board.servos[0].angle == doctest::Approx(0).epsilon(0.01));
  world.walk(2);
  CHECK(world.status() == "moving");
  CHECK(world.page.state()["moved"][0].get<double>() > 0.15);
  world.wish_for(world.page, 1, json::object());
  CHECK(world.status() == "ready");
  REQUIRE(world.page.ask({{"t", "lie_down"}})["ok"] == true);
  REQUIRE(world.until([&] { return world.status() == "watching"; }));
  CHECK(world.page.state()["force"] == "limp");
  CHECK(world.page.state()["posture"] == "lying");
  CHECK_FALSE(world.page.state().contains("holder"));
  CHECK(world.page.state()["last_end"]["reason"] == "lay_down");
}

TEST_CASE("nothing is sent before arming, and arming moves nothing") {
  World world;
  world.start();
  TestClient page = world.new_page();
  world.run(5);
  CHECK(world.board.moves.empty());
  world.board.servos[0].angle = 0.65;
  page.take();
  world.run(0.5);
  CHECK(world.board.moves.empty());
  page.arm();
  world.run(0.3);
  REQUIRE(world.board.moves.size() >= 4);
  for (const auto& move : world.board.moves) CHECK(move.angle == doctest::Approx(world.board.servos[move.joint].angle));
  CHECK(page.state()["status"] == "ready");
  CHECK(world.board.sounds.empty());
}

TEST_CASE("arming waits for the limb that still falls after a lie-down, and never pulls it back") {
  Walking world;
  REQUIRE(world.page.ask({{"t", "lie_down"}})["ok"] == true);
  REQUIRE(world.until([&] { return world.status() == "watching"; }));
  world.page.take();
  world.board.moves.clear();
  TestBoard::Servo& hand = world.board.servos[3];
  hand.angle = 0.8;
  const auto id = world.page.next_id;
  world.page.ask({{"t", "arm"}});
  for (int i = 0; i < 120; ++i) {  // 0.6 s, at 2 rad/s
    if (!hand.holding) hand.angle -= 0.01;
    world.run(0.005);
  }
  CHECK(world.board.moves.empty());
  CHECK(world.page.result(id).is_null());
  world.run(1);
  CHECK(world.page.result(id)["ok"] == true);
  CHECK_FALSE(world.board.moves.empty());
  for (const auto& move : world.board.moves)
    if (move.joint == 3) CHECK(move.angle == doctest::Approx(hand.angle));
}

TEST_CASE("arming names a limp joint that does not come to rest, as when somebody turns it") {
  World world;
  world.start();
  TestClient page = world.new_page();
  world.run(2);
  page.take();
  const auto id = page.next_id;
  page.ask({{"t", "arm"}});
  world.board.servos[3].angle = -0.9;
  for (int i = 0; i < 800; ++i) {  // 4 s, at 0.25 rad/s
    world.board.servos[3].angle += 0.00125;
    if (i % 20 == 0) page.tell({{"t", "keep"}});
    world.run(0.005);
  }
  CHECK(page.result(id)["error"] == "joint_moving");
  CHECK(page.result(id)["part"] == "hand");
  CHECK(world.board.moves.empty());
}

TEST_CASE("arming keeps the last target of a joint that sagged a little") {
  Walking world;
  world.page.tell({{"t", "release"}});
  world.run(0.2);
  CHECK(world.status() == "watching");
  world.board.servos[1].sag = 0.015;
  world.board.servos[2].blocked = true;
  world.board.servos[2].angle = -0.15;  // something holds it far away
  world.run(0.5);
  world.page.lease.clear();
  world.page.take();
  world.page.arm();
  world.run(0.1);
  CHECK(world.page.state()["commanded"][1].get<double>() == doctest::Approx(0));
  CHECK(world.page.state()["commanded"][2].get<double>() == doctest::Approx(-0.15));
}

TEST_CASE("a robot whose servos give way under its weight does not sink with every Stop, Clear stop and arming") {
  Walking world;
  // The hand is limp and was turned: a servo that does not hold is held where it is found.
  world.page.tell({{"t", "stop"}});
  world.run(0.3);
  const json code = world.page.ask({{"t", "motors_off"}, {"joints", {"hand"}}})["code"];
  REQUIRE(world.page.ask({{"t", "motors_off"}, {"joints", {"hand"}}, {"code", code}})["ok"] == true);
  world.board.servos[3].angle += 0.05;
  const double found = world.board.servos[3].angle;
  // On a real floor the load is uneven: one stood 0.04 rad below its target and at times 0.070, others 0.006.
  const std::vector<double> sags = {0.070, 0.040, 0.006};
  for (JointIndex j = 0; j < 3; ++j) world.board.servos[j].sag = sags[j];
  for (int i = 0; i < 6; ++i) {
    world.page.tell({{"t", "stop"}});
    world.run(1);
    const auto id = world.page.next_id;
    world.page.ask({{"t", "clear_stop"}});
    REQUIRE(world.until([&] { return !world.page.result(id).is_null(); }));
    world.page.lease = world.page.result(id)["lease"];
    world.page.arm();
    world.wish_for(world.page, 0.3, json::object());
    for (JointIndex j = 0; j < 3; ++j) {
      CHECK(world.page.state()["commanded"][j].get<double>() == doctest::Approx(0));
      CHECK(world.board.servos[j].angle == doctest::Approx(-sags[j]));
    }
    CHECK(world.page.state()["commanded"][3].get<double>() == doctest::Approx(found));
  }
}

TEST_CASE("a servo that was silent missed its targets: it is held where it is found, and is not called blocked") {
  Walking world;
  world.walk(0.7);
  TestBoard::Servo& servo = world.board.servos[2];
  servo.silent = true;
  REQUIRE(world.until([&] { return world.status() == "stopped"; }, 2));
  CHECK(world.page.state()["last_stop"]["reason"] == "joint_silent");
  const double off = world.page.state()["commanded"][2].get<double>() + 0.12;
  servo.goal = servo.angle = off;
  servo.silent = false;
  world.run(1);
  CHECK(std::abs(servo.angle - off) < 0.001);  // nothing moves while the robot is stopped
  CHECK(std::abs(world.page.state()["commanded"][2].get<double>() - off) < 0.001);
  world.page.ask({{"t", "clear_stop"}});
  REQUIRE(world.until([&] { return world.status() == "watching"; }));
  world.page.ask({{"t", "lie_down"}});
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }));
  CHECK(world.page.state()["last_stop"]["reason"] == "joint_silent");
  CHECK(world.page.state()["posture"] == "lying");
}

TEST_CASE("when somebody else moves the servos of a robot at rest, the guard sends its own targets again") {
  Walking world;
  SUBCASE("ready") {}
  SUBCASE("stopped") { world.page.tell({{"t", "stop"}}); }
  world.run(0.3);
  const std::string status = world.status();
  const double goal = world.board.servos[1].goal;
  double away = 0;
  for (int i = 0; i < 200; ++i) {
    if (i % 10 == 0) world.board.servos[1].goal = goal + (i % 20 == 0 ? 0.2 : -0.2);
    world.page.tell({{"t", "keep"}});
    world.run(0.05);
    away += std::abs(world.board.servos[1].angle - goal) / 200;
  }
  CHECK(away < 0.05);
  CHECK(world.status() == status);
  world.run(1);
  CHECK(world.board.servos[1].angle == doctest::Approx(goal));
  // One that something holds back is still held where it is.
  world.board.servos[1].blocked = true;
  const double found = world.board.servos[1].angle = goal + 0.2;
  world.run(6);
  CHECK(world.status() == (status == "ready" ? "watching" : "stopped"));  // the page went silent; nothing else ended it
  CHECK(world.page.state()["commanded"][1].get<double>() == doctest::Approx(found));
}

TEST_CASE("missed answers do not let a resting robot sag bit by bit: a joint near its target keeps it") {
  Walking world;
  world.page.tell({{"t", "stop"}});
  REQUIRE(world.until([&] { return world.status() == "stopped"; }, 2));
  TestBoard::Servo& servo = world.board.servos[2];
  const double goal = world.page.state()["commanded"][2].get<double>();
  double sag = 0;
  SUBCASE("a stiff servo") { sag = 0.015; }
  SUBCASE("a soft servo, or a heavy load") { sag = 0.04; }
  for (int i = 0; i < 5; ++i) {
    servo.silent = true;
    world.run(0.15);
    servo.goal = servo.angle = world.page.state()["commanded"][2].get<double>() - sag;  // the weight of the robot
    servo.silent = false;
    world.run(0.3);
  }
  CHECK(world.status() == "stopped");
  CHECK(world.page.state()["commanded"][2].get<double>() == doctest::Approx(goal));
}

TEST_CASE("lying down begins where a joint is found that is far from its target") {
  Walking world;
  TestBoard::Servo& servo = world.board.servos[2];
  servo.goal = servo.angle += 0.15;  // its foot is braced against the floor, say
  const double found = servo.angle;
  world.page.ask({{"t", "lie_down"}});
  REQUIRE(world.until([&] { return world.page.state().value("playing", "") == "lie_down"; }, 2));
  CHECK(std::abs(world.page.state()["commanded"][2].get<double>() - found) < 0.04);
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }));
  CHECK(world.page.state()["posture"] == "lying");
  CHECK_FALSE(world.page.state().contains("last_stop"));
}

TEST_CASE("a target that one short silence of a servo swallowed is sent again") {
  Walking world;
  TestBoard::Servo& servo = world.board.servos[2];
  const double goal = servo.goal;
  world.run(0.2);
  servo.silent = true;
  world.run(0.06);
  servo.goal = servo.angle = goal + 0.12;  // where it stood when the last target passed it by
  servo.silent = false;
  for (int i = 0; i < 40; ++i) {
    world.page.tell({{"t", "keep"}});
    world.run(0.1);
  }
  CHECK(world.status() == "ready");
  CHECK(servo.angle == doctest::Approx(goal));
}

TEST_CASE("after the board was silent in mid-step the robot lies down from where its joints are") {
  Walking world;
  world.walk(0.7);
  world.board.silent = true;  // the servos do not get the last targets
  world.walk(0.2);
  world.run(0.5);
  CHECK(world.status() == "not_known");
  double off = 0;
  SUBCASE("a little off") { off = 0.06; }
  SUBCASE("far off") { off = 0.15; }
  for (TestBoard::Servo& servo : world.board.servos) servo.goal = servo.angle += off;
  world.board.silent = false;
  REQUIRE(world.until([&] { return world.status() == "stopped"; }));
  world.run(2);  // everything has been read again
  CHECK(world.page.state()["last_stop"]["reason"] == "board_silent");
  CHECK(world.page.state()["posture"] == "standing");
  world.page.ask({{"t", "clear_stop"}});
  REQUIRE(world.until([&] { return world.status() == "watching"; }));
  const auto before = world.board.servos;
  world.board.moves.clear();
  world.page.ask({{"t", "lie_down"}});
  REQUIRE(world.until([&] { return !world.board.moves.empty(); }));
  for (const TestBoard::Move& move : world.board.moves)
    CHECK(std::abs(move.angle - before[move.joint].angle) < 0.05);  // of one round
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }));
  CHECK(world.page.state()["posture"] == "lying");
}

TEST_CASE("arming names the joint that does not answer") {
  World world;
  world.start();
  TestClient page = world.new_page();
  world.run(2);
  page.take();
  world.board.servos[2].silent = true;
  const auto id = page.next_id;
  CHECK(page.ask({{"t", "arm"}}).is_null());
  REQUIRE(world.until([&] { return !page.result(id).is_null(); }));
  CHECK(page.result(id)["error"] == "joint_silent");
  CHECK(page.result(id)["part"] == "leg_c");
  CHECK(page.state()["status"] == "watching");
}

TEST_CASE(
    "arming takes a joint however far outside its limits, holds it where it is, and pulls in one hardly outside") {
  json settings = test_settings();
  settings["joint"]["hand"]["limits"] = {-0.5, 0.5};
  json file = test_robot();
  file["pose_list"].erase("stand");
  for (const auto& [found, held] : {std::pair{0.6, 0.6}, std::pair{0.51, 0.5}}) {
    CAPTURE(found);
    World world(file, settings);
    world.start();
    TestClient page = world.new_page();
    world.board.servos[3].angle = found;
    world.run(2);
    page.take();
    page.arm();
    world.run(0.5);
    CHECK(page.state()["force"] == "holding");
    CHECK(world.board.servos[3].goal == doctest::Approx(held));
  }
}

TEST_CASE("a joint beyond the limits stored in its servo counts as standing at them: there the servo runs") {
  json settings = test_settings();
  settings["joint"]["hand"]["zero"] = 0.02;
  World world(test_robot(), settings);
  world.start();
  world.start_motion();
  TestBoard::Servo& hand = world.board.servos[3];
  hand.low = -0.8;
  hand.high = 0.9;
  hand.angle = 1.2;  // limp, and beyond the limit of the robot file too
  world.run(3);
  TestClient page = world.new_page();
  const json hello = world.heard[page.number].front();
  CHECK(hello["stored_limits"][3][0].get<double>() == doctest::Approx(-0.8));
  CHECK(hello["stored_limits"][3][1].get<double>() == doctest::Approx(0.9));
  page.take();
  SUBCASE("armed") {
    page.arm();
    for (int i = 0; i < 100; ++i) {
      page.tell({{"t", "keep"}});
      world.run(0.05);
    }
    CHECK(page.state()["status"] == "ready");
    CHECK(page.state()["commanded"][3].get<double>() == doctest::Approx(0.9));
  }
  SUBCASE("told to lie down") {
    world.board.servos[0].angle = 0;  // a leg is not where it lies
    world.run(1);
    page.ask({{"t", "lie_down"}});
    world.run(5);
    CHECK(world.board.servos[3].angle == doctest::Approx(0.1));
  }
  for (const TestBoard::Move& move : world.board.moves)
    if (move.joint == 3) CHECK(move.angle <= 0.9 + 1e-9);
  CHECK(page.events("stopped").empty());
  CHECK(page.events("warning").empty());
  for (const std::string& line : world.logged) CHECK(line.find("was moved at rest") == std::string::npos);
}

TEST_CASE("motors are turned on only when the limits stored in the servos are read, also just after they got power") {
  for (const std::string command : {"arm", "lie_down"})
    for (const bool tells : {true, false}) {
      CAPTURE(command);
      CAPTURE(tells);
      World world(test_robot(), test_settings());
      world.start();
      TestClient page = world.new_page();
      world.run(3);
      world.board.power = Supply::off;
      REQUIRE(world.until([&] { return page.state()["supply"] == "off"; }));
      TestBoard::Servo& hand = world.board.servos[3];
      hand.high = 0.9;
      hand.angle = 1.2;
      hand.tells_limits = tells;
      world.board.servos[0].angle = 0;  // a leg is not where it lies
      world.board.power = Supply::on;
      REQUIRE(world.until([&] { return page.state()["supply"] == "on"; }));
      page.take();
      const auto id = page.next_id;
      page.ask({{"t", command}});
      REQUIRE(world.until([&] {
        page.tell({{"t", "keep"}});
        return !page.result(id).is_null();
      }));
      CHECK(page.result(id)["ok"] == true);  // one that never tells them is no reason to refuse
      if (!tells) continue;
      for (int i = 0; i < 100; ++i) {
        page.tell({{"t", "keep"}});
        world.run(0.05);
      }
      for (const TestBoard::Move& move : world.board.moves)
        if (move.joint == 3) CHECK(move.angle <= 0.9 + 1e-9);
      CHECK(page.events("stopped").empty());
      for (const json& warning : page.events("warning")) CHECK(warning["warning"] != "joint_pushed");
      for (const std::string& line : world.logged) CHECK(line.find("hand") == std::string::npos);
    }
}

TEST_CASE("who said hello before the servos were read hears what they store") {
  World world(test_robot(), test_settings());
  world.board.servos[3].high = 0.9;
  world.start();
  const TestClient page = world.new_page();
  CHECK(world.heard[page.number].front()["stored_limits"][3].is_null());
  world.run(5);
  const std::vector<json> told = page.events("offsets");
  REQUIRE(told.size() == 1);
  CHECK(told[0]["offsets"][3] == 3);
  CHECK(told[0]["stored_limits"][3][1].get<double>() == doctest::Approx(0.9));
}

TEST_CASE(
    "a gripper found farther open than its limit may always close, whatever the robot does, and never opens more") {
  constexpr double kWide = 0.7;
  constexpr double kFound = 0.9;
  json file = test_robot();
  file["joint"][3]["limits"] = {-1.0, kWide};
  file["joint"][3]["gripper"] = {{"closed", -1.0}, {"open", kWide}, {"squeeze", 0.05}};
  json settings = test_settings();
  settings["joint"]["hand"]["limits"] = {-1.0, kWide};
  for (const double legs : {0.7, 0.0, 0.3}) {  // lying, standing, neither
    CAPTURE(legs);
    World world(file, settings);
    world.start();
    world.start_motion();
    TestClient page = world.new_page();
    for (JointIndex j = 0; j < 3; ++j) world.board.servos[j].angle = legs;
    TestBoard::Servo& hand = world.board.servos[3];
    hand.angle = kFound;
    world.run(2);
    page.take();
    page.arm();
    world.run(0.5);
    CHECK(hand.goal == doctest::Approx(kFound));  // arming moves nothing
    CHECK_FALSE(page.state()["cannot"].contains("joints"));
    CHECK(page.ask({{"t", "wish"}, {"joints", {{"hand", kFound + 0.05}}}})["error"] == "outside_limits");
    const std::size_t moves = world.board.moves.size();
    CHECK(page.ask({{"t", "wish"}, {"joints", {{"hand", 0.8}}}})["ok"] == true);  // the way there may be in steps
    world.wish_for(page, 1, {{"joints", {{"hand", 0.2}}}});
    CHECK(hand.goal == doctest::Approx(0.2));
    double before = kFound;
    for (std::size_t i = moves; i < world.board.moves.size(); ++i) {
      if (world.board.moves[i].joint != 3) continue;
      CHECK(world.board.moves[i].angle <= before + 1e-3);
      before = world.board.moves[i].angle;
    }
    CHECK(page.events("plan_refused").empty());
    CHECK(page.ask({{"t", "wish"}, {"joints", {{"hand", 0.8}}}})["error"] == "outside_limits");  // inside it stays
  }
}

TEST_CASE(
    "standing up, or an order for the arm, brings a joint inside that a lying robot has beyond its limit, slowly") {
  for (const JointIndex joint : {JointIndex{3}, JointIndex{1}})
    for (const bool stopped : {false, true}) {
      CAPTURE(joint);
      CAPTURE(stopped);
      const double limit = joint == 3 ? 0.5 : 0.75;
      const double begin = joint == 3 ? 0.8 : 0.88;
      json settings = test_settings();
      settings["joint"][joint == 3 ? "hand" : "leg_b"]["limits"] = {-0.5, limit};
      World world(test_robot(), settings);
      world.start();
      world.start_motion();
      TestClient page = world.new_page();
      world.board.servos[joint].angle = begin;
      world.run(2);
      REQUIRE(page.state()["posture"] == "lying");
      page.take();
      page.arm();
      world.run(0.5);  // it holds where it is, and nothing else may move it
      CHECK(world.board.servos[joint].goal == doctest::Approx(begin));
      CHECK_FALSE(page.state()["cannot"].contains("joints"));
      CHECK(page.state()["cannot"]["walk"] == "wrong_posture");
      CHECK_FALSE(page.state()["cannot"].contains("stand"));
      if (joint == 3) CHECK(page.ask({{"t", "wish"}, {"joints", {{"hand", 0.7}}}})["error"] == "outside_limits");
      CHECK(page.ask({{"t", "wish"}, {"joints", {{"hand", 0.2}}}})["ok"] == true);
      page.ask({{"t", "wish"}});
      CHECK(page.events("plan_refused").empty());

      const std::size_t moves = world.board.moves.size();
      REQUIRE(page.ask({{"t", "stand"}})["ok"] == true);
      if (stopped) {  // on the way: it holds there, and lying down is the way out
        world.run(0.2);
        page.tell({{"t", "stop"}});
        world.run(1);
        CHECK(world.board.servos[joint].angle > limit);
        CHECK(world.board.servos[joint].angle < begin);
      } else {
        for (int i = 0; i < 100 && page.state()["posture"] != "standing"; ++i) {
          page.tell({{"t", "keep"}});
          world.run(0.05);
        }
        CHECK(page.state()["posture"] == "standing");
        CHECK(world.board.servos[joint].angle <= limit + 1e-6);
      }
      double before = begin;
      for (std::size_t i = moves; i < world.board.moves.size(); ++i) {
        const TestBoard::Move& move = world.board.moves[i];
        if (move.joint != joint) continue;
        CHECK(before - move.angle < 0.08);  // the whole time of each step; its speed allows 0.2
        before = move.angle;
      }
      CHECK(std::ranges::none_of(world.logged, [](const std::string& line) { return line.starts_with("the last"); }));
    }
}

TEST_CASE("silence while walking: the ending, then watching, then a sound and lying down") {
  Walking world;
  world.walk(1);
  const Time last = world.clock.time;
  REQUIRE(world.until([&] { return world.status() == "settling"; }));
  CHECK(world.clock.time - last < 0.5);
  REQUIRE(world.until([&] { return world.status() == "watching"; }));
  CHECK(world.clock.time - last < 1.2);
  CHECK(std::abs(world.board.servos[0].goal) < 1e-3);
  CHECK(world.page.events("ending_played").size() == 1);
  REQUIRE(world.until([&] { return !world.page.state().contains("holder"); }));
  CHECK(world.page.state()["last_end"]["reason"] == "silent");
  CHECK(world.board.sounds.empty());
  const Time rest = world.clock.time;
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }));
  CHECK(world.clock.time - rest == doctest::Approx(12).epsilon(0.02));
  CHECK(world.board.pitches() == world.tones(Chime::sleep));
  CHECK(world.board.sounds[0].first - rest == doctest::Approx(10).epsilon(0.02));
  CHECK(world.board.sounds.back().first - world.board.sounds[0].first < 1);  // over before it moves
  REQUIRE(world.until([&] { return world.status() == "watching"; }));
  CHECK(world.page.state()["force"] == "limp");
  world.run(30);
  CHECK(world.status() == "watching");
  CHECK(world.board.pitches() == world.tones(Chime::sleep));
}

TEST_CASE("stop in mid-movement: a round of its own at once, end fixed, latched, cleared by a page that gets control") {
  Walking world;
  world.walk(1.02);
  TestClient program = world.join(Door::ros);
  const RoundNumber before = world.round();
  const auto asked = world.rounds_for_motion.size();
  const int brakes = world.board.brakes;
  CHECK(program.ask({{"t", "stop"}, {"reason", "enough"}})["ok"] == true);
  CHECK(world.round() == before + 1);
  CHECK(world.board.brakes == brakes + 1);
  REQUIRE(world.rounds_for_motion.size() == asked + 1);
  json round = world.rounds_for_motion.back();
  CHECK(round["wish"]["velocity"] == json{0.0, 0.0, 0.0});
  CHECK_FALSE(round["wish"]["pose"].contains("height"));
  const auto end_by = round["end_by"].get<RoundNumber>();
  const Time stopped = world.clock.time;
  REQUIRE(world.until([&] { return world.status() == "stopped"; }));
  CHECK(world.round() <= end_by + 1);
  for (const json& told : world.rounds_for_motion)  // in its last round no plan could be at rest in time
    if (told.contains("end_by")) CHECK(told["round"].get<RoundNumber>() < end_by);
  CHECK(world.clock.time - stopped < 0.75);
  json stop = world.page.state()["last_stop"];
  CHECK(stop["round"] == before + 1);
  CHECK(stop["by"] == json{{"kind", "ros"}, {"name", "ros"}});
  CHECK(stop["reason"] == "enough");
  CHECK(world.page.state()["holder"].is_null());
  CHECK(world.page.ask({{"t", "wish"}})["error"] == "stopped");
  CHECK(world.page.ask({{"t", "take"}})["error"] == "stopped");
  CHECK(world.page.ask({{"t", "take"}})["reason"] == "enough");

  // Clearing: only for somebody who has seen this stop. It moves nothing and gives control.
  CHECK(program.ask({{"t", "take"}})["error"] == "stopped");
  CHECK(world.page.ask({{"t", "clear_stop"}, {"seen", before}})["error"] == "newer_stop");
  const auto moves = world.board.moves.size();
  const auto id = world.page.next_id;
  world.page.ask({{"t", "clear_stop"}});
  REQUIRE(world.until([&] { return !world.page.result(id).is_null(); }));
  CHECK(world.page.result(id)["ok"] == true);
  CHECK(world.page.result(id)["lease"].is_string());
  world.run(0.2);
  CHECK(world.status() == "watching");
  CHECK(world.page.state()["holder"]["kind"] == "page");
  CHECK(world.board.moves.size() == moves);
  CHECK(world.page.ask({{"t", "clear_stop"}})["error"] == "not_stopped");
}

TEST_CASE("stop while standing still, while watched, and from somebody who said no hello") {
  Walking world;
  const ClientNumber stranger = 500;
  REQUIRE(world.core->connected(stranger, Door::watch, world.clock.time));
  world.line(stranger, R"({"t":"stop","v":1,"id":1})");
  world.run(0.1);
  CHECK(world.status() == "stopped");
  CHECK(world.heard[stranger].back()["ok"] == true);
  CHECK(world.page.state()["last_stop"]["reason"] == "asked");
}

TEST_CASE("a person's stop is not followed by lying down, another one is") {
  Walking world;
  SUBCASE("person") {
    world.page.tell({{"t", "stop"}, {"reason", "stop_button"}});
    world.run(60);
    CHECK(world.status() == "stopped");
    CHECK(world.page.state()["force"] == "holding");
  }
  SUBCASE("program") {
    TestClient program = world.join(Door::web, "program", "script");
    program.tell({{"t", "stop"}});
    world.run(20);
    CHECK(world.status() == "stopped");  // latched, but it lies
    CHECK(world.page.state()["force"] == "limp");
    CHECK(world.page.state()["posture"] == "lying");
  }
}

TEST_CASE("stop while standing up halts at once; standing up again folds the robot first") {
  World world;
  world.start();
  TestClient page = world.new_page();
  world.run(2);
  page.take();
  page.arm();
  CHECK(page.ask({{"t", "stand"}})["ok"] == true);
  for (int i = 0; i < 15; ++i) {
    page.tell({{"t", "keep"}});
    world.run(0.05);
  }
  CHECK(page.state()["status"] == "moving");
  CHECK(page.state()["playing"] == "stand");
  CHECK(page.ask({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}})["error"] == "busy");
  page.tell({{"t", "stop"}});
  world.run(0.2);
  CHECK(page.state()["status"] == "stopped");
  const double held = world.board.servos[0].angle;
  CHECK(held > 0.05);
  CHECK(held < 0.65);
  world.run(2);
  CHECK(world.board.servos[0].angle == doctest::Approx(held).epsilon(0.05));
  const auto id = page.next_id;
  page.ask({{"t", "clear_stop"}});
  world.run(1);
  page.lease = page.result(id)["lease"];
  page.arm();
  CHECK_FALSE(page.state()["cannot"].contains("stand"));
  CHECK(page.ask({{"t", "stand"}})["ok"] == true);
  CHECK(world.until([&] { return page.state()["playing"] == "lie_down"; }, 0.3));
}

// What each joint was told, from one position to the next: no step may be faster than lying down makes it.
double fastest(const World& world, JointIndex joint, std::size_t from) {
  double most = 0;
  std::optional<double> before;
  for (std::size_t i = from; i < world.board.moves.size(); ++i) {
    const TestBoard::Move& move = world.board.moves[i];
    if (move.joint != joint) continue;
    if (before) most = std::max(most, std::abs(move.angle - *before));
    before = move.angle;
  }
  return most;
}

TEST_CASE("standing up from anywhere first folds the limp robot, as slowly as lying down, and Stop halts that") {
  json settings = test_settings();
  settings["joint"]["hand"]["limits"] = {-0.5, 0.5};
  // Legs elsewhere, the hand beyond its limit, or both. Nobody has to touch the robot.
  for (const auto& [leg, hand] : {std::pair{0.2, 0.1}, std::pair{0.7, 0.8}, std::pair{0.2, 0.8}}) {
    CAPTURE(leg);
    CAPTURE(hand);
    const auto begin = [&](World& world) {
      world.board.servos[0].angle = leg;
      world.board.servos[1].angle = 0.7;
      world.board.servos[3].angle = hand;
      world.start();
      TestClient page = world.new_page();
      world.run(3);
      REQUIRE(page.state()["force"] == "limp");
      return page;
    };
    World down(test_robot(), settings);
    TestClient lies = begin(down);
    lies.take();
    if (leg == 0.7) lies.arm();  // limp and lying, there is nothing to lie down
    lies.ask({{"t", "lie_down"}, {"lease", lies.lease}});
    down.run(6);
    REQUIRE(lies.state()["posture"] == "lying");

    for (const char* way : {"to the end", "stop", "silence"}) {
      CAPTURE(way);
      World world(test_robot(), settings);
      TestClient page = begin(world);
      world.start_motion();
      CHECK_FALSE(page.state()["cannot"].contains("stand"));
      page.take();
      page.arm();
      REQUIRE(page.ask({{"t", "stand"}})["ok"] == true);
      page.tell({{"t", "keep"}});
      world.run(0.1);
      CHECK(page.state()["playing"] == (leg == 0.7 ? "rest_limb" : "lie_down"));
      CHECK(page.state()["status"] == "moving");
      if (std::string(way) == "to the end") {
        bool folded = false;
        for (int i = 0; i < 200 && page.state()["status"] != "ready"; ++i) {
          if (page.state()["playing"] == "stand" && !folded) {
            folded = true;
            CHECK(world.board.servos[0].angle == doctest::Approx(0.7).epsilon(0.1));
            CHECK(world.board.servos[3].angle == doctest::Approx(0.1).epsilon(0.1));
            CHECK(world.board.releases.empty());  // it never lets go in between
            CHECK(fastest(world, 0, 0) <= fastest(down, 0, 0) + 1e-6);
            CHECK(fastest(world, 3, 0) <= fastest(down, 3, 0) + 1e-6);
          }
          page.tell({{"t", "keep"}});
          world.run(0.05);
        }
        CHECK(folded);
        CHECK(page.state()["posture"] == "standing");
        CHECK_FALSE(page.state()["cannot"].contains("joints"));
      } else if (std::string(way) == "stop") {
        page.tell({{"t", "stop"}});
        world.run(0.2);
        CHECK(page.state()["status"] == "stopped");
        const double held = world.board.servos[0].goal;
        const double hand_held = world.board.servos[3].goal;
        world.run(1);
        CHECK(world.board.servos[0].goal == held);
        CHECK(world.board.servos[3].goal == hand_held);
      } else {
        CHECK(world.until([&] { return page.state()["status"] == "watching"; }, 1));
      }
    }
  }
}

TEST_CASE("a robot that stands is not made to fold: only an arm beyond its limit moves") {
  json settings = test_settings();
  settings["joint"]["hand"]["limits"] = {-0.5, 0.5};
  World world(test_robot(), settings);
  for (JointIndex leg = 0; leg < 3; ++leg) world.board.servos[leg].angle = 0;
  double hand = 0.1;
  SUBCASE("inside") {}
  SUBCASE("beyond") { hand = 0.8; }
  world.board.servos[3].angle = hand;
  world.start();
  TestClient page = world.new_page();
  world.run(3);
  REQUIRE(page.state()["posture"] == "standing");
  page.take();
  page.arm();
  REQUIRE(page.ask({{"t", "stand"}})["ok"] == true);
  for (int i = 0; i < 100; ++i) {
    page.tell({{"t", "keep"}});
    world.run(0.05);
    CHECK(page.state()["posture"] == "standing");
  }
  CHECK(world.board.servos[3].angle == doctest::Approx(0.1));
  for (JointIndex leg = 0; leg < 3; ++leg) CHECK(fastest(world, leg, 0) == 0);
}

TEST_CASE("standing up: keep stands in for the wish, silence halts it, an empty wish ends it with control kept") {
  World world;
  world.start();
  TestClient page = world.new_page();
  world.run(2);
  page.take();
  page.arm();
  page.ask({{"t", "stand"}});
  SUBCASE("silence") {
    REQUIRE(world.until([&] { return page.state()["status"] == "watching"; }, 1));
    CHECK(page.state()["holder"]["kind"] == "page");
  }
  SUBCASE("an empty wish") {
    world.run(0.3);
    CHECK(page.ask({{"t", "wish"}})["ok"] == true);
    world.run(0.1);
    CHECK(page.state()["status"] == "ready");
    CHECK(page.state()["holder"]["kind"] == "page");
  }
}

TEST_CASE("standing up brings a limb that sank back to its resting pose, slowly, once the body is up") {
  json file = test_robot();
  file["joint"][3]["speed"] = 0.3;
  World world(file);
  world.start();
  TestClient page = world.new_page();
  world.run(2);
  TestBoard::Servo& hand = world.board.servos[3];
  const auto stands = [&] { return std::abs(world.board.servos[0].angle) < 0.01; };
  const auto keep_until = [&](const std::function<bool()>& condition) {
    for (int i = 0; i < 200 && !condition(); ++i) {
      page.tell({{"t", "keep"}});
      world.run(0.05);
    }
    return condition();
  };
  SUBCASE("it sank") {
    hand.angle = 0.29;
    world.run(1);
    page.take();
    page.arm();
    REQUIRE(page.ask({{"t", "stand"}})["ok"] == true);
    REQUIRE(keep_until([&] { return hand.angle < 0.28; }));
    CHECK(stands());
    CHECK(page.state()["posture"] == "standing");
    CHECK(page.state()["playing"] == "stand");
    SUBCASE("to the end") {
      const auto moves = world.board.moves.size();
      double before = hand.goal;
      REQUIRE(keep_until([&] { return page.state()["status"] == "ready"; }));
      CHECK(hand.angle == doctest::Approx(0.1));
      for (std::size_t i = moves; i < world.board.moves.size(); ++i) {
        if (world.board.moves[i].joint != 3) continue;
        CHECK(before - world.board.moves[i].angle < 0.0076);  // half of its speed: 0.0075 a round
        before = world.board.moves[i].angle;
      }
      CHECK(page.events("stood_up").size() == 1);
    }
    SUBCASE("a stop halts it") {
      page.tell({{"t", "stop"}});
      world.run(0.2);
      const double held = hand.angle;
      CHECK(held > 0.15);
      world.run(1);
      CHECK(hand.angle == doctest::Approx(held));
    }
    SUBCASE("silence halts it") {
      world.run(1);
      CHECK(hand.angle > 0.11);
      CHECK(page.state()["status"] == "watching");
    }
  }
  SUBCASE("it is farther away than it sinks: it folds first, as an arm in the air may be in the way of anything") {
    hand.angle = 0.9;
    world.run(1);
    page.take();
    page.arm();
    REQUIRE(page.ask({{"t", "stand"}})["ok"] == true);
    page.tell({{"t", "keep"}});
    world.run(0.1);
    CHECK(page.state()["playing"] == "rest_limb");
    REQUIRE(keep_until([&] { return page.state()["playing"] == "stand"; }));
    CHECK(hand.angle == doctest::Approx(0.1).epsilon(0.1));
    CHECK_FALSE(stands());
    REQUIRE(keep_until([&] { return page.state()["status"] == "ready"; }));
    CHECK(stands());
  }
  SUBCASE("it rests already: no time is lost") {
    hand.angle = 0.11;
    world.run(1);
    page.take();
    page.arm();
    REQUIRE(page.ask({{"t", "stand"}})["ok"] == true);
    const Time begun = world.clock.time;
    REQUIRE(keep_until([&] { return page.state()["status"] == "ready"; }));
    CHECK(world.clock.time - begun < 1.3);
  }
}

TEST_CASE("a program that stands the robot up is heard first") {
  World world;
  world.start();
  TestClient ros = world.join(Door::ros);
  world.run(2);
  ros.take();
  ros.arm();
  const auto moves = world.board.moves.size();
  CHECK(ros.ask({{"t", "stand"}})["ok"] == true);
  world.run(0.4);
  CHECK(world.board.pitches() == world.tones(Chime::about_to_move));
  for (std::size_t i = moves; i < world.board.moves.size(); ++i)
    CHECK(world.board.moves[i].angle == doctest::Approx(world.board.servos[world.board.moves[i].joint].angle));
}

TEST_CASE("standing up while standing succeeds and moves nothing") {
  Walking world;
  const auto goal = world.board.servos[1].goal;
  CHECK(world.page.ask({{"t", "stand"}})["ok"] == true);
  world.run(0.2);
  CHECK(world.status() == "ready");
  CHECK(world.board.servos[1].goal == goal);
}

TEST_CASE("lying down out of a walk: first at rest, then down") {
  Walking world;
  world.walk(1);
  CHECK(world.page.ask({{"t", "lie_down"}})["ok"] == true);
  world.run(0.05);
  CHECK(world.status() == "settling");
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 2));
  REQUIRE(world.until([&] { return world.status() == "watching"; }));
  CHECK(world.page.state()["force"] == "limp");
  const auto events = world.page.events("lying_down");
  REQUIRE(events.size() == 1);
  CHECK(events[0]["reason"] == "asked");
  CHECK(events[0]["by"]["name"] == "Laptop");
}

TEST_CASE("a page may lie the robot down when nobody is in control; others may not; a stop stays latched") {
  Walking world;
  TestClient other = world.new_page("Desktop");
  TestClient program = world.join(Door::web, "program", "script");
  CHECK(other.ask({{"t", "lie_down"}})["error"] == "held_by_other");
  CHECK(other.ask({{"t", "lie_down"}})["holder"]["name"] == "Laptop");
  world.page.tell({{"t", "stop"}});
  world.run(0.2);
  CHECK(program.ask({{"t", "lie_down"}})["error"] == "no_lease");
  CHECK(other.ask({{"t", "lie_down"}})["ok"] == true);
  world.run(5);
  CHECK(world.status() == "stopped");
  CHECK(world.page.state()["force"] == "limp");
}

TEST_CASE("stop while lying down holds the robot") {
  Walking world;
  world.page.ask({{"t", "lie_down"}});
  world.run(1);
  CHECK(world.status() == "lying_down");
  CHECK(world.page.state()["playing"] == "lie_down");
  world.page.tell({{"t", "stop"}});
  world.run(0.1);
  CHECK(world.status() == "stopped");
  CHECK(world.board.releases.empty());
  world.run(30);
  CHECK(world.page.state()["force"] == "holding");
}

TEST_CASE("lying down with limp servos in the air: read all, hold, then down") {
  World world;
  world.board.servos[0].angle = 0.2;
  world.start();
  TestClient page = world.new_page();
  world.run(3);
  CHECK(page.state()["posture"] == "other");
  const auto id = page.next_id;
  page.ask({{"t", "lie_down"}});
  world.run(6);
  CHECK(page.result(id)["ok"] == true);
  INFO(page.state().dump());
  CHECK(page.state()["status"] == "watching");
  CHECK(page.state()["posture"] == "lying");
  CHECK(page.state()["force"] == "limp");
}

TEST_CASE("lying down when it lies limp already does nothing") {
  World world;
  world.start();
  TestClient page = world.new_page();
  world.run(3);
  CHECK(page.ask({{"t", "lie_down"}})["ok"] == true);
  world.run(3);
  CHECK(world.board.moves.empty());
}

TEST_CASE("a page clears a stop from K1 like its own, and nobody else does") {
  Walking world;
  world.board.press_stop();
  world.run(0.3);
  CHECK(world.page.state()["last_stop"]["by"]["kind"] == "button");
  CHECK_FALSE(world.page.state()["cannot"].contains("clear_stop"));
  for (TestClient other : {world.join(Door::ros), world.join(Door::web, "program"), world.join(Door::web, "assistant")})
    CHECK(other.ask({{"t", "clear_stop"}})["error"] == "not_allowed");
  world.run(20);
  CHECK(world.status() == "stopped");  // a person stopped it: nobody's absence lies it down
  const auto moves = world.board.moves.size();
  const auto id = world.page.next_id;
  world.page.ask({{"t", "clear_stop"}});
  REQUIRE(world.until([&] { return world.status() == "watching"; }, 3));
  CHECK(world.page.result(id)["ok"] == true);
  CHECK(world.board.moves.size() == moves);
}

TEST_CASE("turning off the motors: only stopped, only a page, only after a confirmation") {
  Walking world;
  TestClient ros = world.join(Door::ros);
  CHECK(world.page.ask({{"t", "motors_off"}})["error"] == "not_stopped");
  CHECK(ros.ask({{"t", "motors_off"}})["error"] == "not_allowed");
  world.page.tell({{"t", "stop"}});
  world.run(0.3);
  json first = world.page.ask({{"t", "motors_off"}});
  CHECK(first["ok"] == true);
  CHECK(first["drops"] == true);
  CHECK(first["joints"].size() == 4);
  world.run(0.2);
  CHECK(world.board.releases.empty());
  CHECK(world.page.ask({{"t", "motors_off"}, {"code", "00000000"}})["error"] == "too_old");
  first = world.page.ask({{"t", "motors_off"}});
  world.run(61);
  CHECK(world.page.ask({{"t", "motors_off"}, {"code", first["code"]}})["error"] == "too_old");

  json one = world.page.ask({{"t", "motors_off"}, {"joints", {"hand"}}});
  CHECK(one["drops"] == false);
  CHECK(world.page.ask({{"t", "motors_off"}, {"code", one["code"]}})["error"] == "too_old");  // for all joints now
  CHECK(world.page.ask({{"t", "motors_off"}, {"joints", {"hand"}}, {"code", one["code"]}})["ok"] == true);
  world.run(1);
  CHECK(world.page.state()["force"] == "mixed");
  CHECK(world.page.state()["holding"] == json{true, true, true, false});
  CHECK(world.page.state()["posture"] == "standing");

  first = world.page.ask({{"t", "motors_off"}});
  CHECK(world.page.ask({{"t", "motors_off"}, {"code", first["code"]}})["ok"] == true);
  world.run(1);
  CHECK(world.page.state()["force"] == "limp");
  CHECK(world.status() == "stopped");
  CHECK(world.page.events("motors_off").size() == 2);
  CHECK(world.page.ask({{"t", "motors_off"}, {"joints", {"tail"}}})["error"] == "not_supported");
}

TEST_CASE("walking and leaning need a finished stand-up; the hand does not") {
  World world;
  world.start();
  world.start_motion();
  TestClient page = world.new_page();
  world.run(2);
  page.take();
  CHECK(page.ask({{"t", "wish"}, {"joints", {{"hand", 0.2}}}})["error"] == "not_armed");
  page.arm();
  world.run(0.2);
  CHECK(page.ask({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}})["error"] == "wrong_posture");
  CHECK(page.ask({{"t", "wish"}, {"pose", {{"height", 0.1}}}})["error"] == "wrong_posture");
  CHECK(page.state()["cannot"]["walk"] == "wrong_posture");
  CHECK_FALSE(page.state()["cannot"].contains("joints"));
  world.wish_for(page, 1, {{"joints", {{"hand", 0.4}}}});
  CHECK(world.board.servos[3].angle == doctest::Approx(0.4).epsilon(0.01));
}

TEST_CASE("a restart with notes: a latched stop stays, and a step is finished once") {
  const auto folder = std::filesystem::path(HEXODUS_ROOT) / "tmp/guard/notes";
  std::filesystem::remove_all(folder);
  std::filesystem::create_directories(folder);
  json file = test_robot();
  for (json& joint : file["joint"]) joint["speed"] = 1.5;  // in one round less than a servo may give way
  World world(file, test_settings(), folder);
  world.start();
  world.start_motion();
  TestClient page = world.new_page();
  world.run(2);
  world.stand_up(page);
  world.board.sounds.clear();

  SUBCASE("walking") {
    world.wish_for(page, 1.3, {{"velocity", {0.1, 0.0, 0.0}}});
    const double in_the_air = world.board.servos[0].goal;
    REQUIRE(std::abs(in_the_air) > 0.02);
    world.start();
    page = world.new_page();
    REQUIRE(world.until([&] { return page.state()["status"] == "settling"; }));
    REQUIRE(world.until([&] { return page.state()["status"] == "watching"; }, 3));
    CHECK(world.board.pitches() == world.tones(Chime::about_to_move));
    CHECK(world.board.servos[0].goal == doctest::Approx(0));
    CHECK(page.events("ending_played").back()["reason"] == "robot_restarted");
    const auto moves = world.board.moves.size();
    world.start();  // a second restart plays nothing
    page = world.new_page();
    world.run(3);
    CHECK(page.state()["status"] == "watching");
    CHECK(world.board.moves.size() == moves);
  }
  SUBCASE("walking, with servos that give way under the weight") {
    double unsent = 0;  // a question was open when the guard ended, so the last step had not left the driver
    SUBCASE("") {}
    SUBCASE("and the last targets never left") { unsent = 0.05; }
    TestBoard::Servo& leg = world.board.servos[0];
    double before = 0;
    const auto rises = [&] {  // away from where the weight draws it, so the first step of the ending is the longest
      page.tell({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}});
      return std::exchange(before, leg.goal) < leg.goal - 0.01 && leg.goal < -0.05;
    };
    REQUIRE(world.until(rises, 5));
    for (TestBoard::Servo& servo : world.board.servos) servo.sag = 0.070;
    leg.goal -= unsent;
    world.start();
    page = world.new_page();
    REQUIRE(world.until([&] { return page.state()["status"] == "settling"; }));
    REQUIRE(world.until([&] { return page.state()["status"] == "watching"; }, 3));
    CHECK(leg.goal == doctest::Approx(0));
    CHECK_FALSE(page.state().contains("last_stop"));  // no target was one that the last check had to change
  }
  SUBCASE("walking, too long ago") {
    world.wish_for(page, 1.3, {{"velocity", {0.1, 0.0, 0.0}}});
    world.start();
    world.clock.time += 10;
    const auto moves = world.board.moves.size();
    page = world.new_page();
    world.run(3);
    CHECK(page.state()["status"] == "watching");
    CHECK(world.board.moves.size() == moves);
  }
  SUBCASE("walking, but a joint is elsewhere") {
    world.wish_for(page, 1.3, {{"velocity", {0.1, 0.0, 0.0}}});
    world.board.servos[1].angle = world.board.servos[1].goal = 0.3;
    world.start();
    const auto moves = world.board.moves.size();
    page = world.new_page();
    world.run(3);
    CHECK(page.state()["status"] == "watching");
    CHECK(world.board.moves.size() == moves);
  }
  SUBCASE("stopped by K1") {
    world.board.press_stop();
    world.run(0.3);
    world.start();
    page = world.new_page();
    world.run(30);
    CHECK(page.state()["status"] == "stopped");
    CHECK(page.state()["last_stop"]["reason"] == "button_k1");
    CHECK(page.state()["force"] == "holding");
    page.ask({{"t", "clear_stop"}});
    world.run(1);
    CHECK(page.state()["status"] == "watching");
    world.start();
    page = world.new_page();
    world.run(2);
    CHECK(page.state()["status"] == "watching");
  }
  SUBCASE("a restart of the computer: a robot that stands was perhaps stopped") {
    world.new_page("other");
    world.boot = "99999999-89ab-cdef-0123-456789abcdef";
    world.start();
    page = world.new_page();
    world.run(60);
    CHECK(page.state()["status"] == "stopped");
    CHECK(page.state()["last_stop"]["reason"] == "restarted");
    CHECK(page.state()["force"] == "holding");
  }
  std::filesystem::remove_all(folder);
}

TEST_CASE("a stop halts a lie-down whatever stop is latched already, and the stronger one stays") {
  Walking world;
  TestClient ros = world.join(Door::ros);
  std::string kind = "page";
  SUBCASE("page, then a program") { world.page.tell({{"t", "stop"}}); }
  SUBCASE("K1, then a program") {
    world.board.press_stop();
    kind = "button";
  }
  world.run(0.5);
  world.page.lease.clear();
  REQUIRE(world.page.ask({{"t", "lie_down"}})["ok"] == true);
  world.run(0.9);
  REQUIRE(world.status() == "lying_down");
  CHECK(ros.ask({{"t", "stop"}})["ok"] == true);
  const auto moves = world.board.moves.size();
  world.run(30);
  CHECK(world.status() == "stopped");
  CHECK(world.board.moves.size() == moves);
  CHECK(world.board.releases.empty());
  CHECK(world.page.state()["last_stop"]["by"]["kind"] == kind);
  CHECK(world.page.events("stopped").size() == 2);
}

TEST_CASE("a weaker stop also cancels a lie-down that waits for the servos") {
  World world;
  for (auto& servo : world.board.servos) servo.angle = 0.3;
  world.start();
  TestClient page = world.new_page();
  TestClient ros = world.join(Door::ros);
  world.run(3);
  page.tell({{"t", "stop"}});
  const auto id = page.next_id;
  CHECK(page.ask({{"t", "lie_down"}}).is_null());
  ros.tell({{"t", "stop"}});
  world.run(3);
  CHECK(page.result(id)["error"] == "stopped");
  CHECK(world.board.moves.empty());
}

TEST_CASE("while the update service holds its lock, limp servos stay limp") {
  World world;
  for (auto& servo : world.board.servos) servo.angle = 0.3;
  world.start();
  TestClient page = world.new_page();
  TestClient service = world.join(Door::service);
  world.run(3);
  REQUIRE(service.ask({{"t", "lock"}})["ok"] == true);
  CHECK(page.ask({{"t", "lie_down"}})["error"] == "busy");
  world.run(2);
  CHECK(world.board.moves.empty());
}

TEST_CASE("a stop before the first look at the joints is over counts like any other") {
  const auto folder = std::filesystem::path(HEXODUS_ROOT) / "tmp/guard/early";
  std::filesystem::remove_all(folder);
  std::filesystem::create_directories(folder);
  World world(test_robot(), test_settings(), folder);
  world.start();
  TestClient page = world.new_page();
  SUBCASE("without notes") {
    world.run(0.1);
    page.tell({{"t", "stop"}});
    world.run(5);
    CHECK(page.state()["last_stop"]["by"]["kind"] == "page");
  }
  SUBCASE("K1 after an older stop of a page") {
    world.run(3);
    page.tell({{"t", "stop"}});
    world.run(1);
    world.start();
    page = world.new_page();
    world.run(0.05);
    world.board.press_stop();
    world.run(4);
    CHECK(page.state()["last_stop"]["by"]["kind"] == "button");
  }
  SUBCASE("a page after an older stop of K1") {
    world.run(3);
    world.board.press_stop();
    world.run(1);
    world.start();
    page = world.new_page();
    page.tell({{"t", "stop"}});
    world.run(4);
    CHECK(page.state()["last_stop"]["by"]["kind"] == "page");
  }
  CHECK(page.state()["status"] == "stopped");
  std::filesystem::remove_all(folder);
}

// An arm servo stands a little short of its target, or sinks under its load, and pushes.
namespace {
struct Arm : Walking {
  explicit Arm(double off, double sag = 0) : off_(off), sag_(sag) {}
  void go(double seconds, const json& wish = {}) {  // the servo stands `off_` from its goal, and `sag_` lower
    TestBoard::Servo& hand = board.servos[3];
    for (const Time end = clock.time + seconds; clock.time < end;) {
      hand.blocked = std::abs(hand.goal - off_ - sag_ - hand.angle) < 0.1;
      if (hand.blocked && hand.holding) hand.angle = hand.goal - off_ - sag_;
      if (wish.is_null()) {
        page.tell({{"t", "keep"}});
        run(0.05);
      } else {
        wish_for(page, 0.05, wish);
      }
    }
  }
  double goal() const { return board.servos[3].goal; }
  double off_, sag_;
};
}  // namespace

TEST_CASE("at rest an arm servo that stands short of its target is told to stay where it stands") {
  Arm world(0.0126);
  world.go(0.5, {{"joints", {{"hand", 0.4}}}});
  world.go(0.4);
  CHECK(world.goal() == doctest::Approx(0.4));  // not before it has had time to arrive
  world.off_ = 0;                               // it no longer pushes, so it stays
  world.board.servos[3].blocked = true;
  world.board.servos[3].angle = 0.3874;
  for (int i = 0; i < 60; ++i) {
    world.page.tell({{"t", "keep"}});
    world.run(0.05);
  }
  CHECK(world.goal() == doctest::Approx(0.3874));
  CHECK(world.page.state()["commanded"][3].get<double>() == doctest::Approx(0.4));  // what was asked for
  // also while the robot walks, and after a stop
  world.walk(1);
  CHECK(world.goal() == doctest::Approx(0.3874));
  world.page.tell({{"t", "stop"}});
  world.run(2);
  CHECK(world.goal() == doctest::Approx(0.3874));
  // The same wish again changes nothing; another one goes there exactly.
  const auto id = world.page.next_id;
  world.page.ask({{"t", "clear_stop"}});
  REQUIRE(world.until([&] { return !world.page.result(id).is_null(); }));
  world.page.lease = world.page.result(id)["lease"];
  world.page.arm();
  world.wish_for(world.page, 1, {{"joints", {{"hand", 0.4}}}});
  CHECK(world.goal() == doctest::Approx(0.3874));
  world.board.servos[3].blocked = false;
  world.wish_for(world.page, 1, {{"joints", {{"hand", 0.2}}}});
  CHECK(world.goal() == doctest::Approx(0.2));
  CHECK(world.status() == "ready");
}

TEST_CASE("a stopped robot also spares an arm servo that pushes") {
  Walking world;
  world.wish_for(world.page, 0.4, {{"joints", {{"hand", 0.4}}}});
  world.page.tell({{"t", "stop"}});
  world.run(0.3);
  TestBoard::Servo& hand = world.board.servos[3];
  const double goal = hand.goal;
  hand.blocked = true;
  hand.angle = goal - 0.0126;
  world.run(3);
  CHECK(world.status() == "stopped");
  CHECK(hand.goal == doctest::Approx(goal - 0.0126));
}

TEST_CASE("legs and grippers keep their targets, or the robot would sink and the gripper let go") {
  json file = test_robot();
  file["joint"][3]["gripper"] = {{"closed", -1.0}, {"open", 1.0}, {"squeeze", 0.07}};
  Walking world(file);
  for (TestBoard::Servo& servo : world.board.servos) {
    servo.blocked = true;
    servo.angle = servo.goal - 0.0126;
  }
  std::vector<double> goals;
  goals.reserve(world.board.servos.size());
  for (const TestBoard::Servo& servo : world.board.servos) goals.push_back(servo.goal);
  for (int i = 0; i < 100; ++i) {
    world.page.tell({{"t", "keep"}});
    world.run(0.05);
  }
  for (std::size_t j = 0; j < goals.size(); ++j) CHECK(world.board.servos[j].goal == doctest::Approx(goals[j]));
}

TEST_CASE("arming does not adopt how far an arm sank that was told to stay") {
  Walking world;
  TestBoard::Servo& hand = world.board.servos[3];
  hand.blocked = true;
  for (int i = 0; i < 20; ++i) {
    const double asked = 0.1;
    hand.angle = asked - 0.012;
    REQUIRE(world.until([&] {
      world.page.tell({{"t", "keep"}});
      return hand.goal < asked - 0.01;
    }));
    hand.angle = asked - 0.024;  // more than keep_within
    world.page.tell({{"t", "release"}});
    world.run(0.01 * i);
    world.page.take();
    world.page.arm();
    CHECK(world.page.state()["commanded"][3].get<double>() == doctest::Approx(asked));
    CHECK(hand.goal >= asked - 0.02);
    hand.blocked = false;  // it goes elsewhere and back
    world.wish_for(world.page, 0.5, {{"joints", {{"hand", 0.3}}}});
    world.wish_for(world.page, 0.5, {{"joints", {{"hand", asked}}}});
    hand.blocked = true;
  }
}

TEST_CASE("an arm that sinks under its own weight never gets farther from where it was asked to be than keep_within") {
  for (const double sag : {0.003, 0.008, 0.012, 0.015, 0.019}) {
    CAPTURE(sag);
    Arm world(0, sag);  // it stands `sag` below whatever it is told: each easing would let it down by as much again
    const double within = world.robot.joints[3].keep_within;
    double asked = 0.5;
    world.go(1, {{"joints", {{"hand", asked}}}});
    const auto low = [&] {
      CHECK(world.goal() >= asked - within - 1e-6);
      CHECK(world.goal() <= asked + 1e-6);
      CHECK(world.page.state()["commanded"][3].get<double>() == doctest::Approx(asked));
    };
    for (int i = 0; i < 40; ++i) {  // rest, small steps, stops and arming again, in turn
      world.go(2.5);
      low();
      CHECK(world.board.servos[3].angle >= asked - within - 1e-6);  // and so it stands no lower than without the rule
      if (i % 4 == 1) {
        asked += i % 8 == 1 ? 0.005 : -0.005;
        world.go(0.3, {{"joints", {{"hand", asked}}}});
        world.go(0.2);
        low();
      }
      if (i % 4 == 3) {
        world.page.tell({{"t", "release"}});
        world.run(0.02 * i);  // at every moment between two readings
        world.page.take();
        world.page.arm();
        low();
      }
    }
    CHECK(world.goal() >= 0.5 - within - 1e-6);
  }
}

// Every target is at most one step from the one before.
void no_jump(const World& world, std::vector<TestBoard::Servo> before) {
  for (const TestBoard::Move& move : world.board.moves) {
    CAPTURE(move.joint);
    // Plans and stored lists turn the hand by at most 0.1 rad a round; here the lists turn the legs no faster.
    CHECK(std::abs(move.angle - before[move.joint].goal) < 0.105);
    before[move.joint].goal = move.angle;
  }
}

TEST_CASE("a lie-down right after a movement does not throw a joint back to where it was read on its way") {
  for (int phase = 0; phase < 20; ++phase) {
    CAPTURE(phase);
    Walking world;
    world.board.readings_in_round = 1;  // so a reading is some rounds old, as with 24 servos on one wire
    const auto before = world.board.servos;
    world.board.moves.clear();
    world.wish_for(world.page, 0.2 + 0.05 * phase, {{"joints", {{"hand", 0.9}}}});
    REQUIRE(world.page.ask({{"t", "lie_down"}})["ok"] == true);
    REQUIRE(world.until([&] { return world.page.state().value("playing", "") == "lie_down"; }, 2));
    world.board.readings_in_round = 5;
    REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }));
    no_jump(world, before);
  }
}
