// Rules that Python has too, tried with the same examples: tests/both_sides.json.
#include <doctest.h>

#include <algorithm>
#include <cmath>
#include <fstream>

#include "core/way_down.hpp"
#include "world.hpp"

using namespace hexodus::guard;

namespace {

json read(const std::string& path) { return json::parse(std::ifstream(std::string(HEXODUS_ROOT) + "/" + path)); }
const json& examples(const char* what) {
  static const json file = read("tests/both_sides.json");
  return file.at(what);
}
Robot real_robot() { return make_robot(read("robots/rospider/robot.json"), {}); }

}  // namespace

TEST_CASE("plans are refused as in motion/rules.py, or later") {
  const Robot robot = real_robot();
  for (const json& example : examples("plans")) {
    CAPTURE(example.at("name").get<std::string>());
    const auto angles = [&](const json& named) {
      Angles result(robot.joints.size());
      for (const auto& [name, angle] : named.items()) result.at(robot.find(name).value()) = angle;
      return result;
    };
    Plan plan{101,
              "abc",
              angles(example.value("first", json::object())),
              angles(example.value("second", json::object())),
              {},
              {},
              false,
              false};
    for (const json& point : example.value("ending", json::parse("[[0.3, {}], [0.6, {}]]")))
      plan.ending.push_back({point.at(0), angles(point.at(1))});
    Player player(robot);
    const Angles before = angles(example.value("before", json::object()));
    for (JointIndex j = 0; j < before.size(); ++j) player.set_target(j, before[j]);
    std::optional<double> read;
    const json touched = example.value("touch", json::object());
    for (const auto& [name, angle] : touched.items()) {
      read = angle;
      const JointIndex joint = robot.find(name).value_or(0);
      player.let_touch(Touch{joint, robot.joints[joint].touch.value_or(Range{})});
    }
    const auto fault = player.accept(plan, 100, std::nullopt, read);
    CHECK((fault ? json(fault->check) : json()) == example.at("guard"));
    if (fault && fault->joint) CHECK(robot.joints[*fault->joint].name == example.value("joint", ""));
    CHECK((example.at("guard").is_null() || !example.at("motion").is_null()));
  }
}

TEST_CASE("legs stand where motion/geometry.py has them") {
  const Robot robot = real_robot();
  for (const json& example : examples("legs")) {
    CAPTURE(example.dump());
    const auto first = robot.find(example.at("leg").get<std::string>() + "_hip").value_or(0);
    const Leg& leg = *std::ranges::find(robot.legs, first, [](const Leg& one) { return one.joints[0]; });
    const auto place = example.at("foot").get<Place>();
    Angles turned(robot.joints.size());
    CHECK(reach(robot, leg, place, turned) == !example.at("angles").is_null());
    if (example.at("angles").is_null()) continue;
    Angles angles(robot.joints.size());
    for (std::size_t i = 0; i < 3; ++i) {
      angles[leg.joints.at(i)] = example.at("angles").at(i);
      CHECK(std::abs(turned[leg.joints.at(i)] - angles[leg.joints.at(i)]) < 1e-5);
    }
    for (std::size_t i = 0; i < 3; ++i) CHECK(std::abs(foot(leg, angles).at(i) - place.at(i)) < 1e-6);
  }
}

TEST_CASE("the arm is near what MuJoCo says it is near") {
  const Robot robot = real_robot();
  OwnBody body(robot);
  Angles stands(robot.joints.size());
  for (const Step& step : robot.stand)
    for (const auto& [joint, angle] : step.joints) stands[joint] = angle;
  for (const json& example : examples("arm")) {
    CAPTURE(example.at("name").get<std::string>());
    Angles angles = stands;
    for (const auto& [name, angle] : example.at("angles").items())
      angles.at(robot.find(name).value_or(kMaxJoints)) = angle;
    std::vector<std::string> near;
    for (const std::size_t part : body.near(angles, kRoomForOrder)) near.push_back(robot.parts[part]);
    std::ranges::sort(near);
    CHECK(json(near) == example.at("parts"));
  }
}
