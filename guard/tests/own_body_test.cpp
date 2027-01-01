// The arm stays out of the robot's own legs, body and sensors, whoever orders a movement (10.5).
#include "core/own_body.hpp"

#include <doctest.h>

#include <algorithm>
#include <cmath>
#include <fstream>
#include <random>

#include "core/way_down.hpp"
#include "errors.hpp"
#include "world.hpp"

using namespace rospider::guard;
namespace error = rospider::error;
namespace reason = rospider::reason;

namespace {

json read(const std::string& path) { return json::parse(std::ifstream(std::string(ROSPIDER_ROOT) + "/" + path)); }
json spider_file() { return read("robots/rospider/robot.json"); }

Angles with(const Robot& robot, Angles angles, const json& named) {
  for (const auto& [name, angle] : named.items()) angles.at(robot.find(name).value_or(kMaxJoints)) = angle;
  return angles;
}
Angles standing(const Robot& robot) {
  Angles angles(robot.joints.size());
  for (const Step& step : robot.stand)
    for (const auto& [joint, angle] : step.joints) angles[joint] = angle;
  return angles;
}

// The tiny robot with a stick for a hand, over the foot of leg_a. At -0.38 it lies on it, at -0.3 it is 18 mm above it.
json robot_with_a_stick() {
  json file = test_robot();
  const json level = {1, 0, 0, 0, 1, 0, 0, 0, 1};
  const auto link = [&](const char* joint, json at, json axis, const char* part, json middle, json half) {
    return json{{"link", joint},  {"on", 0},
                {"joint", joint}, {"factor", 1.0},
                {"at", at},       {"turned", level},
                {"axis", axis},   {"boxes", {{{"part", part}, {"at", middle}, {"half", half}, {"turned", level}}}}};
  };
  file["shape"] = {{{"link", "base"}, {"boxes", json::array()}},
                   link("leg_a", {0, 0.2, 0}, {0, 0, 1}, "leg", {0.06, 0, 0}, {0.06, 0.01, 0.01}),
                   link("hand", {0, 0, 0.1}, {1, 0, 0}, "", {0, 0.15, 0}, {0.01, 0.1, 0.01})};
  return file;
}
json hand_to(double angle) { return {{"t", "wish"}, {"joints", {{"hand", angle}}}}; }
// The hand somewhere that no order could bring it to: held on the leg, as after a push while its servo was limp.
void put_hand(World& world, double angle) { world.board.servos[world.joint("hand")].angle = angle; }

}  // namespace

TEST_CASE("the arm is not sent into a leg, and the answer names it") {
  Walking world(robot_with_a_stick());
  json answer = world.page.ask(hand_to(-0.5));
  CHECK(answer["ok"] == false);
  CHECK(answer["error"] == error::own_body);
  CHECK(answer["part"] == "leg");
  CHECK(world.page.ask(hand_to(-0.33))["ok"] == true);
  world.wish_for(world.page, 1, {{"joints", {{"hand", -0.33}}}});
  CHECK(world.board.servos[world.joint("hand")].angle == doctest::Approx(-0.33).epsilon(0.01));
}

TEST_CASE("what lies on the way counts, not only where it ends") {
  json file = robot_with_a_stick();
  // the hand turns level now, at the height of a mast that stands ahead of it
  file["shape"][0]["boxes"] = {
      {{"part", "mast"}, {"at", {0, 0.2, 0.1}}, {"half", {0.01, 0.01, 0.05}}, {"turned", {1, 0, 0, 0, 1, 0, 0, 0, 1}}}};
  file["shape"][2]["axis"] = {0, 0, 1};
  file["shape"][2]["on"] = 1;
  file["shape"][1]["boxes"] = json::array();
  file["shape"][1]["at"] = {0, 0, 0};
  const Robot robot = make_robot(file, test_settings());
  OwnBody body(robot);
  Angles left(4, 0.0);
  Angles right(4, 0.0);
  left[3] = 0.6;
  right[3] = -0.6;
  CHECK(body.near(left, kRoomForOrder).empty());
  CHECK(body.near(right, kRoomForOrder).empty());
  CHECK(body.hit({left, right}, kRoomForOrder).has_value());
}

TEST_CASE("a walk begins only with the arm well clear of the legs") {
  Walking world(robot_with_a_stick());
  world.wish_for(world.page, 1, {{"joints", {{"hand", -0.3}}}});
  json walk = {{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}, {"joints", {{"hand", -0.3}}}};
  json answer = world.page.ask(walk);
  CHECK(answer["error"] == error::own_body);
  CHECK(answer["part"] == "leg");
  walk["joints"]["hand"] = 0.0;  // away from there and off, in one order
  CHECK(world.page.ask(walk)["ok"] == true);
}

TEST_CASE("a walk that says nothing of the arm folds it first when it is near the legs") {
  Walking world(robot_with_a_stick());
  world.wish_for(world.page, 1, {{"joints", {{"hand", -0.3}}}});
  world.wish_for(world.page, 0.2, {{"velocity", {0.1, 0.0, 0.0}}});
  CHECK(world.page.state()["playing"] == "rest_limb");
  CHECK(world.page.state()["moved"][0] == 0.0);
  world.walk(2);
  CHECK(world.page.state()["moved"][0] > 0.0);
  CHECK(world.board.servos[world.joint("hand")].goal == doctest::Approx(0.1));
}

TEST_CASE("a walking program that leads the arm into a leg stops the robot, and nothing touched") {
  Walking world(robot_with_a_stick());
  world.wish_for(world.page, 0.5, {{"joints", {{"hand", -0.2}}}});
  const JointIndex hand = world.joint("hand");
  world.motion_makes = [&](json round) {  // whatever is wished for
    round["wish"]["joints"]["hand"] = -0.6;
    return world.make_plan(round);
  };
  world.wish_for(world.page, 1, {{"joints", {{"hand", 0.0}}}});
  REQUIRE(world.status() == "stopped");
  CHECK(world.page.state()["last_stop"]["reason"] == reason::own_body);
  const auto refused = world.page.events("plan_refused");
  REQUIRE_FALSE(refused.empty());
  CHECK(refused[0]["check"] == "own_body");
  CHECK(refused[0]["part"] == "leg");
  for (const TestBoard::Move& move : world.board.moves)
    if (move.joint == hand) CHECK(move.angle > -0.375);
}

TEST_CASE("an ending that would bring them together is refused as well") {
  const Robot robot = make_robot(robot_with_a_stick(), test_settings());
  Player player(robot);
  Plan plan{1, "abc", Angles(4, 0.0), Angles(4, 0.0), {}};
  plan.ending = {{0.2, {0, 0, 0, -0.5}}, {0.6, {0, 0, 0, 0}}};
  const PlanFault fault = player.accept(plan, 0, std::nullopt).value_or(PlanFault{});
  CHECK(fault.check == rospider::plan_check::own_body);
  CHECK(fault.part == "leg");
}

TEST_CASE("an arm that is found on a leg may go away, not deeper, and lying down and Stop stay possible") {
  for (const char* way : {"away", "stop", "lie_down"}) {
    CAPTURE(way);
    World world(robot_with_a_stick());
    world.start();
    world.start_motion();
    TestClient page = world.new_page();
    world.run(2);
    world.stand_up(page);
    page.tell({{"t", "stop"}});
    world.run(0.5);
    put_hand(world, -0.45);  // pushed there while the servo was limp
    world.board.servos[world.joint("hand")].goal = -0.45;
    world.run(1);
    page.ask({{"t", "clear_stop"}});
    REQUIRE(world.until([&] { return page.state()["status"] == "watching"; }));
    page.take();
    page.arm();
    CHECK(page.ask(hand_to(-0.6))["error"] == error::own_body);
    if (std::string(way) == "stop") {
      CHECK(page.ask({{"t", "stop"}})["ok"] == true);
      CHECK(page.state()["status"] == "stopped");
    } else if (std::string(way) == "lie_down") {
      CHECK(page.ask({{"t", "lie_down"}})["ok"] == true);
      CHECK(world.until([&] { return !page.events("lay_down").empty(); }));
    } else {
      CHECK(page.ask(hand_to(0.0))["ok"] == true);
      world.wish_for(page, 1, {{"joints", {{"hand", 0.0}}}});
      CHECK(world.board.servos[world.joint("hand")].angle == doctest::Approx(0.0));
      CHECK(page.ask(hand_to(-0.45))["error"] == error::own_body);  // it does not go back
    }
  }
}

TEST_CASE("standing up folds an arm that is in the way first, and refuses where no list can fold it") {
  json file = robot_with_a_stick();
  file["pose_list"]["stand"][0]["joints"]["leg_a"] = -0.7;  // the foot swings below the stick
  file["shape"][1]["boxes"][0]["at"] = {0.12, 0, 0};
  file["shape"][1]["boxes"][0]["half"] = {0.05, 0.01, 0.01};
  file["shape"][1]["at"] = {-0.09, 0.2, 0};
  bool folds = true;
  SUBCASE("with a list for the arm") {}
  SUBCASE("without") {
    folds = false;
    file["pose_list"]["rest_limb"] = json::array();
  }
  World world(file);
  put_hand(world, -0.45);
  world.start();
  world.start_motion();
  TestClient page = world.new_page();
  world.run(2);
  page.take();
  page.arm();
  if (!folds) {
    CHECK(page.ask({{"t", "stand"}})["error"] == error::own_body);
    return;
  }
  CHECK(page.ask({{"t", "stand"}})["ok"] == true);
  page.tell({{"t", "keep"}});
  CHECK(world.until([&] { return page.state()["playing"] == "rest_limb"; }, 0.2));
  for (int i = 0; i < 100 && page.state()["status"] != "ready"; ++i) {
    page.tell({{"t", "keep"}});
    world.run(0.05);
  }
  CHECK(page.state()["posture"] == "standing");
}

TEST_CASE("the ROSpider: free ways between stored positions, up and down, and no way deeper") {
  const Robot robot = make_robot(spider_file(), {});
  const Angles stands = standing(robot);
  std::vector<Angles> poses;
  const json stored = spider_file().at("limb_pose");
  for (const auto& [name, pose] : stored.items())
    for (const double gripper : {-0.5, 0.71, 1.22}) {
      poses.push_back(with(robot, stands, pose));
      poses.back() = with(robot, poses.back(), {{"gripper", gripper}});
    }
  REQUIRE(poses.size() == 3 * stored.size());
  Player player(robot);
  for (const Angles& from : poses) {
    CHECK(player.body().near(from, kRoomToWalk).empty());
    for (const Angles& to : poses) CHECK_FALSE(player.body().hit({from, to}, kRoomForOrder).has_value());
    for (JointIndex j = 0; j < from.size(); ++j) player.set_target(j, from[j]);
    CHECK_FALSE(player.body().hit(player.list(way_down(robot, from, {})), kRoomForOrder).has_value());
    CHECK_FALSE(player.body().hit(player.list(robot.rest_limb), kRoomForOrder).has_value());
    CHECK_FALSE(player.body().hit(player.list(robot.stand), kRoomForOrder).has_value());
  }
}

TEST_CASE("the ROSpider: thousands of small orders never bring the arm in, however they go on") {
  const Robot robot = make_robot(spider_file(), {});
  std::mt19937 random(7);  // NOLINT(bugprone-random-generator-seed): the same run every time
  std::uniform_real_distribution<double> any(-1, 1);
  Player player(robot);
  OwnBody judge(robot);
  for (int start = 0; start < 40; ++start) {
    Angles at = standing(robot);
    std::vector<double> way(robot.joints.size());
    for (JointIndex j = 0; j < at.size(); ++j)
      if (robot.joints[j].direct) way[j] = 0.03 * any(random);
    for (int step = 0; step < 300; ++step) {
      Angles next = at;
      for (JointIndex j = 0; j < at.size(); ++j)
        next[j] = std::clamp(at[j] + way[j], robot.joints[j].low, robot.joints[j].high);
      if (player.body().hit({at, next}, kRoomForOrder)) {
        for (double& part : way) part = part == 0 ? 0 : 0.03 * any(random);
      } else {
        at = next;
      }
    }
    CHECK(judge.near(at, kRoomForOrder - 3e-4).empty());  // however long it pushes, not by one rounding after the other
  }
}

TEST_CASE("the ROSpider: an arm that is found up to 12 mm deep in the robot can be led out") {
  // Solid things go no deeper; what is left are errors of the drawing. One or two are wedged in so that this blind
  // search finds no way. Lying down folds those too, without this check.
  int wedged = 0;
  const Robot robot = make_robot(spider_file(), {});
  std::mt19937 random(3);  // NOLINT(bugprone-random-generator-seed): the same run every time
  for (int found = 0; found < 100;) {
    Angles at = standing(robot);
    for (JointIndex j = 0; j < at.size(); ++j)
      if (robot.joints[j].direct)
        at[j] = std::uniform_real_distribution<double>(robot.joints[j].low, robot.joints[j].high)(random);
    OwnBody body(robot);
    if (body.near(at, kRoomForPlan).empty() || !body.near(at, -0.012).empty()) continue;
    ++found;
    // one joint a little at a time, any that is let: what somebody does who tries
    std::uniform_int_distribution<JointIndex> which(0, at.size() - 1);
    std::uniform_real_distribution<double> by(-0.1, 0.1);
    for (int tries = 0; tries < 5000 && !body.near(at, kRoomForPlan).empty(); ++tries) {
      Angles next = at;
      const JointIndex j = which(random);
      if (!robot.joints[j].direct) continue;
      next[j] = std::clamp(at[j] + by(random), robot.joints[j].low, robot.joints[j].high);
      if (!body.hit({at, next}, kRoomForOrder)) at = next;
    }
    if (!body.near(at, kRoomForPlan).empty()) ++wedged;
  }
  CHECK(wedged <= 2);
}

TEST_CASE("what it costs: pairs of boxes compared, not time") {
  const Robot robot = make_robot(spider_file(), {});
  Player player(robot);
  // a plan of the longest kind in which every joint moves
  const auto cost = [&](const Angles& at, double by) {
    for (JointIndex j = 0; j < at.size(); ++j) player.set_target(j, at[j]);
    Angles moved = at;
    for (JointIndex j = 0; j < at.size(); ++j)
      moved[j] = std::clamp(at[j] + by, robot.joints[j].low, robot.joints[j].high);
    Plan plan{1, "abc", moved, moved, {}};
    plan.ending = {{0.4, at}, {0.9, at}};
    const auto before = player.body().compared();
    player.accept(plan, 0, std::nullopt);
    return player.body().compared() - before;
  };
  const Angles folded = with(robot, standing(robot), spider_file()["limb_pose"]["carry"]);
  cost(folded, 0);
  CHECK(cost(folded, 0) == 0);  // a robot at rest is looked at once
  CHECK(cost(folded, 0.05) < 100);
  std::mt19937 random(3);  // NOLINT(bugprone-random-generator-seed): the same run every time
  std::int64_t most = 0;
  for (int i = 0; i < 2000; ++i) {
    Angles at = standing(robot);
    for (JointIndex j = 0; j < at.size(); ++j)
      if (robot.joints[j].direct)
        at[j] = std::uniform_real_distribution<double>(robot.joints[j].low, robot.joints[j].high)(random);
    most = std::max(most, cost(at, 0.05));
  }
  CHECK(most < 700);  // of 29 rounds with 8 * 27 pairs
}

TEST_CASE("a robot without an arm has nothing to look out for") {
  const Robot small = make_robot(read("tests/robots/small/robot.json"), {});
  CHECK(small.boxes.empty());
  CHECK_FALSE(OwnBody(small).hit({Angles(8, 0.0), Angles(8, 0.5)}, kRoomForOrder).has_value());
}

TEST_CASE("a robot file with a shape that cannot be is refused") {
  json file = robot_with_a_stick();
  CHECK_NOTHROW(make_robot(file, test_settings()));
  SUBCASE("a joint that is not there") { file["shape"][2]["joint"] = "nobody"; }
  SUBCASE("hung on what comes later") { file["shape"][1]["on"] = 2; }
  SUBCASE("an axis without direction") { file["shape"][2]["axis"] = {0, 0, 0}; }
  SUBCASE("a box with two sides") { file["shape"][2]["boxes"][0]["half"] = {1, 1}; }
  CHECK_THROWS(make_robot(file, test_settings()));
}
