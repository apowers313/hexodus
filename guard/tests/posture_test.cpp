// Where a joint is found is never a reason to refuse a movement (10.3, rule 9): a robot that was bumped, carried or
// pushed switches on, stands up, moves its arm, walks and lies down, and no servo is sent farther out on the way.
// That last part is in TestBoard::send, which every test here goes through.
#include <doctest.h>

#include <algorithm>
#include <cmath>
#include <fstream>
#include <random>

#include "core/way_down.hpp"
#include "world.hpp"

using namespace rospider::guard;

namespace {

constexpr double kBeyond = 10 * 3.14159265 / 180;

json spider_file() { return json::parse(std::ifstream(std::string(ROSPIDER_ROOT) + "/robots/rospider/robot.json")); }
json spider_settings() {
  const json file = spider_file();
  json settings = test_settings();
  settings["owner"]["robot"] = "rospider";
  settings["owner"]["power"] = "lipo-3s";
  settings["speed"] = {{"x", 0.05}, {"y", 0.05}, {"turn", 0.2}};
  settings["joint"] = json::object();
  for (const json& joint : file["joint"])
    settings["joint"][joint["name"].get<std::string>()] = {{"limits", joint["limits"]}, {"zero", 0.0}, {"offset", 3}};
  return settings;
}

struct Spider : World {
  Spider() : World(spider_file(), spider_settings()) {
    board.readings_in_round = 24;
    motion_makes = [this](const json& round) { return plan(round); };
  }

  // Leads the arm to the wish, inside its limits as motion/limb.py does, and, while there is a speed, one hip to and
  // fro.
  json plan(const json& round) const {
    if (round["plans"] != true) return nullptr;
    const std::size_t count = robot.joints.size();
    Angles now(count);
    for (std::size_t j = 0; j < count; ++j) now[j] = round["commanded"][j].get<double>();
    const bool walks = round["wish"]["velocity"][0] != 0.0;
    const auto next = [&](const Angles& from) {
      Angles to = from;
      if (walks) to[1] += to[1] > 0.7 ? -0.02 : 0.02;
      for (std::size_t j = 0; j < count; ++j)
        if (robot.joints[j].direct)
          to[j] += std::clamp(std::clamp(round["wish"]["joints"][robot.joints[j].name].get<double>(),
                                         robot.joints[j].low, robot.joints[j].high) -
                                  from[j],
                              -0.03, 0.03);
      return to;
    };
    const Angles first = next(now);
    const Angles second = next(first);
    return {{"t", "plan"},
            {"for", round["round"].get<std::int64_t>() + 1},
            {"lease", round["lease"]},
            {"q1", first},
            {"q2", second},
            {"velocity_estimate", round["wish"]["velocity"]},
            {"done", !walks && second == now},
            {"ending", {{{"s", 0.1}, {"q", second}}, {{"s", 0.2}, {"q", second}}}}};
  }

  void put(const std::vector<Step>& steps) {
    for (const Step& step : steps)
      for (const auto& [j, angle] : step.joints) board.servos[j].angle = angle;
  }
  void find_it() {  // as when it is switched on
    start();
    start_motion();
    page = new_page();
    run(3);
    page.take();
    page.arm();
  }
  json state() const { return page.state(); }
  void inside() const {
    for (JointIndex j = 0; j < robot.joints.size(); ++j) {
      CAPTURE(robot.joints[j].name);
      CHECK(board.servos[j].goal >= robot.joints[j].low - 1e-6);
      CHECK(board.servos[j].goal <= robot.joints[j].high + 1e-6);
    }
    for (const PairLimit& pair : robot.pairs)
      CHECK(pair.a * board.servos[pair.first].goal + pair.b * board.servos[pair.second].goal <= pair.max + 1e-3);
  }
  void stands_up() {
    REQUIRE(page.ask({{"t", "stand"}})["ok"] == true);
    for (int i = 0; i < 600 && (i < 2 || state()["status"] == "moving"); ++i) {
      page.tell({{"t", "keep"}});
      run(0.05);
    }
    REQUIRE(state()["status"] == "ready");
    CHECK(state()["posture"] == "standing");
    inside();
  }
  // Goes on wishing, as every client does, until the robot does it.
  void moves(json wish, const std::function<bool()>& does) {
    wish["t"] = "wish";
    bool did = false;
    for (int i = 0; i < 1200 && !did; ++i) {
      const json answer = page.ask(wish);
      REQUIRE_MESSAGE(answer["ok"] == true, answer.dump());
      run(0.05);
      REQUIRE(state()["status"] != "stopped");
      did = does();
    }
    CHECK(did);
    inside();
    page.ask({{"t", "wish"}});
    run(1);
  }
  void moves_arm() {
    const JointIndex j = joint("limb_roll");
    moves({{"joints", {{"limb_roll", 0.3}}}}, [&] { return std::abs(board.servos[j].goal - 0.3) < 0.01; });
  }
  void walks() {
    moves({{"velocity", {0.05, 0.0, 0.0}}},
          [&] { return state()["status"] == "moving" && !state().contains("playing") && state()["moved"][0] > 0.005; });
    CHECK(stands_flat(robot, goals()) == true);
  }
  Angles goals() const {
    Angles angles;
    for (const TestBoard::Servo& servo : board.servos) angles.push_back(servo.goal);
    angles[1] = angles[4];  // the plan above leads this one
    return angles;
  }
  void lies_down() {
    REQUIRE(page.ask({{"t", "lie_down"}, {"lease", page.lease}})["ok"] == true);
    REQUIRE(until([&] { return state()["status"] == "watching" && state()["force"] == "limp"; }, 60));
    CHECK(state()["posture"] == "lying");
  }
  void does_everything() {
    stands_up();
    walks();
    moves_arm();
    lies_down();
  }

  TestClient page;
};

}  // namespace

TEST_CASE("every joint in turn 10 degrees beyond each limit: the robot stands up, walks, moves its arm, lies down") {
  const std::size_t count = make_robot(spider_file(), {}).joints.size();
  for (JointIndex j = 0; j < count; ++j)
    for (const bool high : {false, true})
      for (const bool standing : {false, true}) {
        Spider world;
        const Joint& joint = world.robot.joints[j];
        CAPTURE(joint.name);
        CAPTURE(high);
        CAPTURE(standing);
        world.put(world.robot.rest_limb);
        world.put(standing ? world.robot.stand : world.robot.lie_down);
        world.board.servos[j].angle = high ? joint.high + kBeyond : joint.low - kBeyond;
        world.find_it();
        REQUIRE(world.state()["status"] == "ready");
        world.moves_arm();
        world.does_everything();
      }
}

TEST_CASE("a leg pulled out, two hips too near each other, and any other posture are no reason to refuse") {
  std::mt19937 random(11);  // NOLINT(bugprone-random-generator-seed): the same run every time
  for (int found = 0; found < 15; ++found) {
    CAPTURE(found);
    Spider world;
    world.put(world.robot.rest_limb);
    world.put(world.robot.lie_down);
    if (found == 0) {
      for (const JointIndex j : world.robot.legs[1].joints) world.board.servos[j].angle = 0;
    } else if (found == 1) {
      world.put(world.robot.stand);
      world.board.servos[world.joint("lf_hip")].angle = 0.58;
      world.board.servos[world.joint("lm_hip")].angle = -0.58;
    } else {
      for (JointIndex j = 0; j < world.robot.joints.size(); ++j)
        world.board.servos[j].angle = std::uniform_real_distribution<double>(
            world.robot.joints[j].low - kBeyond, world.robot.joints[j].high + kBeyond)(random);
    }
    world.find_it();
    REQUIRE(world.state()["status"] == "ready");
    // Its arm may lie among the legs. An order that leads it into one is refused, as ever; standing up brings it out.
    world.does_everything();
  }
}

TEST_CASE("a robot without lists for lying down or for its arm stands up from anywhere as well") {
  json file = test_robot();
  file["pose_list"].erase("lie_down");
  file["pose_list"].erase("rest_limb");
  json settings = test_settings();
  settings["joint"]["hand"]["limits"] = {-0.5, 0.5};
  World world(file, settings);
  world.start();
  world.start_motion();
  TestClient page = world.new_page();
  world.board.servos[0].angle = 0.3;
  world.board.servos[3].angle = 0.8;
  world.run(2);
  world.stand_up(page);
  CHECK(world.board.servos[3].goal == doctest::Approx(0.5));
}

TEST_CASE("a joint pushed while the robot stands gives way, nothing stops, and the next walk puts the foot back") {
  for (const std::string name : {"lm_upper", "lf_hip", "limb_shoulder"}) {
    CAPTURE(name);
    Spider world;
    world.put(world.robot.rest_limb);
    world.put(world.robot.lie_down);
    world.find_it();
    world.stands_up();
    const JointIndex j = world.joint(name);
    TestBoard::Servo& servo = world.board.servos[j];
    const double beyond = world.robot.joints[j].low - 0.1;
    servo.blocked = true;  // a hand holds it there
    servo.angle = beyond;
    for (int i = 0; i < 40; ++i) {
      world.page.tell({{"t", "keep"}});
      world.run(0.1);
    }
    CHECK(world.state()["status"] == "ready");
    CHECK(servo.goal == doctest::Approx(world.robot.joints[j].low));  // it does not push against the hand
    json warning = world.state()["warnings"];
    REQUIRE(warning.size() == 1);
    CHECK(warning[0]["code"] == "joint_pushed");
    CHECK(warning[0]["part"] == name);
    servo.blocked = false;
    world.walks();
    CHECK(world.state()["warnings"].empty());
    world.lies_down();
  }
}

TEST_CASE("a knock while the robot walks does not stop it; a joint that stays held does") {
  Spider world;
  world.put(world.robot.rest_limb);
  world.put(world.robot.lie_down);
  world.find_it();
  world.stands_up();
  TestBoard::Servo& servo = world.board.servos[world.joint("rm_hip")];
  const json walk = {{"velocity", {0.05, 0.0, 0.0}}};
  world.wish_for(world.page, 2, walk);
  const double before = servo.angle;
  servo.blocked = true;
  servo.angle = before - 1;
  world.wish_for(world.page, 0.3, walk);
  servo.blocked = false;
  world.wish_for(world.page, 3, walk);
  CHECK(world.state()["status"] == "moving");
  servo.blocked = true;
  servo.angle = before - 1;
  world.wish_for(world.page, 3, walk);
  CHECK(world.state()["status"] == "stopped");
  CHECK(world.state()["last_stop"]["reason"] == "joint_blocked");
}

TEST_CASE(
    "bringing a joint back ends where it is with an empty wish, with silence and with Stop, or in what is asked") {
  for (const std::string way : {"empty", "silence", "stop", "stand", "lie_down"}) {
    CAPTURE(way);
    json settings = test_settings();
    settings["joint"]["hand"]["limits"] = {-0.5, 0.5};
    json file = test_robot();
    file["pose_list"]["rest_limb"][0]["seconds"] = 3;
    World world(file, settings);
    world.start();
    world.start_motion();
    TestClient page = world.new_page();
    world.board.servos[3].angle = 0.9;
    world.run(2);
    page.take();
    page.arm();
    world.wish_for(page, 0.2, {{"joints", {{"hand", 0.2}}}});
    CHECK(page.state()["playing"] == "rest_limb");
    if (way == "stand" || way == "lie_down") {
      CHECK(page.ask({{"t", way}})["ok"] == true);
      CHECK(world.until(
          [&] {
            page.tell({{"t", "keep"}});
            return page.state()["status"] == (way == "stand" ? "ready" : "watching");
          },
          20));
      CHECK(page.state()["posture"] == (way == "stand" ? "standing" : "lying"));
      CHECK(page.state()["force"] == (way == "stand" ? "holding" : "limp"));
      continue;
    }
    if (way == "empty") page.ask({{"t", "wish"}});
    if (way == "stop") page.tell({{"t", "stop"}});
    world.run(way == "silence" ? 1 : 0.1);
    const double held = world.board.servos[3].goal;
    CHECK(page.state()["status"] == (way == "empty" ? "ready" : way == "stop" ? "stopped" : "watching"));
    world.run(1);
    CHECK(world.board.servos[3].goal == held);
  }
}

TEST_CASE("what was wished for follows without a round at rest in between, whoever wishes") {
  Spider world;
  world.put(world.robot.rest_limb);
  world.put(world.robot.stand);
  world.board.servos[world.joint("lm_lower")].angle = world.robot.joints[world.joint("lm_lower")].high + 0.1;
  world.board.servos[world.joint("lr_upper")].angle = 1.2;
  world.find_it();
  world.stands_up();
  world.board.servos[world.joint("lm_upper")].blocked = true;
  world.board.servos[world.joint("lm_upper")].angle = 0.2;
  for (int i = 0; i < 30; ++i) {
    world.page.tell({{"t", "keep"}});
    world.run(0.1);
  }
  world.board.servos[world.joint("lm_upper")].blocked = false;
  std::vector<std::string> seen;
  for (int i = 0; i < 200 && world.state()["moved"][0] == 0.0; ++i) {
    world.wish_for(world.page, 0.05, {{"velocity", {0.05, 0.0, 0.0}}});
    seen.push_back(world.state()["status"]);
  }
  CHECK(world.state()["moved"][0] > 0.0);
  CHECK(std::ranges::count(seen, "ready") <= 1);  // before the first wish is seen
  CHECK(world.state()["counters"]["plans_missed"] == 0);
}
