// Rules that Python has too, tried with the same examples: tests/both_sides.json.
#include <doctest.h>

#include <fstream>

#include "world.hpp"

using namespace rospider::guard;

namespace {

json read(const std::string& path) { return json::parse(std::ifstream(std::string(ROSPIDER_ROOT) + "/" + path)); }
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
    const auto fault = Player(robot).accept(plan, 100, std::nullopt);
    CHECK((fault ? json(fault->check) : json()) == example.at("guard"));
    if (fault && fault->joint) CHECK(robot.joints[*fault->joint].name == example.value("joint", ""));
    CHECK((example.at("guard").is_null() || !example.at("motion").is_null()));
  }
}
