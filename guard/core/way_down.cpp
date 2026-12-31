#include "core/way_down.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <numbers>

namespace rospider::guard {

namespace {

constexpr double kNear = 0.010;     // meters: a foot no farther from its place needs no step
constexpr double kLift = 0.020;     // meters
constexpr double kPart = 0.4 / 3;   // seconds at least for each part of a step: up, across, down
constexpr double kCarried = 0.040;  // meters at least from the middle of the body to the edge of the feet that carry
constexpr int kDirections = 72;
constexpr double kFlat =
    0.001;  // meters: a foot farther off the plane of the others does not carry (LANDED in legged.py)
constexpr double kHome = 1.0;  // seconds at least until the body is level

struct Foot {
  const Leg& leg;
  Place home, now;
  bool steps = true;
  double away() const { return std::hypot(now[0] - home[0], now[1] - home[1]); }
};

// `at`: where the joints are when all feet are in their places.
std::vector<Foot> feet_of(const Robot& robot, const Angles& at, const Angles& from, const JointSet& weak) {
  std::vector<Foot> feet;
  for (const Leg& leg : robot.legs)
    if (std::ranges::none_of(leg.joints, [&](JointIndex j) { return weak[j]; }))
      feet.push_back({leg, foot(leg, at), foot(leg, from)});
  return feet;
}

}  // namespace

Place foot(const Leg& leg, const Angles& angles) {
  const double direction = leg.zero[0] + angles[leg.joints[0]];
  const double upper = leg.zero[1] + angles[leg.joints[1]];
  const double lower = leg.zero[2] + angles[leg.joints[1]] + angles[leg.joints[2]];
  const double reach = leg.lengths[0] + leg.lengths[1] * std::cos(upper) + leg.lengths[2] * std::cos(lower);
  return {leg.hip_at[0] + reach * std::cos(direction), leg.hip_at[1] + reach * std::sin(direction),
          leg.hip_at[2] + leg.lengths[1] * std::sin(upper) + leg.lengths[2] * std::sin(lower)};
}

bool reach(const Robot& robot, const Leg& leg, const Place& place, Angles& angles) {
  const double x = place[0] - leg.hip_at[0];
  const double y = place[1] - leg.hip_at[1];
  const double z = place[2] - leg.hip_at[2];
  const double out = std::hypot(x, y) - leg.lengths[0];
  const double far = std::hypot(out, z);
  const double a = leg.lengths[1];
  const double b = leg.lengths[2];
  const double upper = std::atan2(z, out) + std::acos((a * a + far * far - b * b) / (2 * a * far));  // or not a number
  const double lower = std::atan2(z - a * std::sin(upper), out - a * std::cos(upper));
  const auto wrapped = [](double angle) { return std::remainder(angle, 2 * std::numbers::pi); };
  Angles turned = angles;
  turned[leg.joints[0]] = wrapped(std::atan2(y, x) - leg.zero[0]);
  turned[leg.joints[1]] = wrapped(upper - leg.zero[1]);
  turned[leg.joints[2]] = wrapped(lower - leg.zero[2] - turned[leg.joints[1]]);
  for (const JointIndex j : leg.joints)
    if (!(turned[j] >= robot.joints[j].low && turned[j] <= robot.joints[j].high)) return false;
  for (const PairLimit& pair : robot.pairs)
    if (pair.a * turned[pair.first] + pair.b * turned[pair.second] > pair.max) return false;
  angles = std::move(turned);
  return true;
}

namespace {

// The body level and at the height of the pose `first`, and every foot where that has it. `angles`: where the joints
// are then.
std::vector<Step> to_places(const Robot& robot, const Step& first, Angles angles, std::vector<Foot> feet) {
  std::vector<Step> way;
  const auto add = [&](double seconds) {
    Step& step = way.emplace_back(Step{seconds, first.joints});
    for (const Foot& foot : feet)
      for (const JointIndex j : foot.leg.joints) step.joints.emplace_back(j, angles[j]);
  };
  // Body level and at the height of the first pose, everything else as that pose has it, each foot where it stands.
  // One that cannot stay there is drawn in at once.
  for (Foot& foot : feet) {
    foot.now[2] = foot.home[2];
    if (!reach(robot, foot.leg, foot.now, angles)) foot.now = foot.home;
  }
  add(first.seconds);

  // One foot after the other, the farthest first, while the others carry the robot.
  const auto carried_without = [&](const Foot& lifted) {
    double least = std::numeric_limits<double>::infinity();
    for (int i = 0; i < kDirections; ++i) {
      const double way_there = 2 * std::numbers::pi * i / kDirections;
      double most = 0;
      for (const Foot& foot : feet)
        if (&foot != &lifted)
          most = std::max(most, foot.now[0] * std::cos(way_there) + foot.now[1] * std::sin(way_there));
      least = std::min(least, most);
    }
    return least >= kCarried;
  };
  while (true) {
    Foot* next = nullptr;
    for (Foot& foot : feet)
      if (foot.steps && foot.away() > kNear && (next == nullptr || foot.away() > next->away()) && carried_without(foot))
        next = &foot;
    if (next == nullptr) break;
    Place up = next->now;
    Place over = next->home;
    up[2] += kLift;
    over[2] += kLift;
    const Angles before = angles;
    const std::size_t length = way.size();
    for (const Place& place : {up, over, next->home}) {
      next->steps = next->steps && reach(robot, next->leg, place, angles);
      add(kPart);
    }
    if (next->steps) {
      next->now = next->home;
    } else {  // it stays; perhaps the stored list can draw it in
      angles = before;
      way.resize(length);
    }
  }
  if (std::ranges::any_of(feet, [](const Foot& foot) { return foot.away() > kNear; })) way.push_back(first);
  return way;
}

}  // namespace

std::vector<Step> way_down(const Robot& robot, const Angles& from, const JointSet& weak) {
  std::vector<Step> list = robot.lie_down;
  if (list.empty()) return list;
  const Step first = list.front();
  Angles angles = from;
  for (const auto& [joint, angle] : first.joints) angles[joint] = angle;
  const std::vector<Foot> feet = feet_of(robot, angles, from, weak);
  if (feet.empty()) return list;

  // Its feet are in their places and the body is lower than the first pose, as when standing up was ended halfway: it
  // must not rise to come down. The legs wait while the limb folds, and go on with the stored step next below.
  const auto lowest = [&](const Angles& pose) {
    double low = std::numeric_limits<double>::infinity();
    for (const Foot& one : feet) low = std::min(low, foot(one.leg, pose)[2]);
    return low;
  };
  const double low = lowest(from);
  if (lowest(angles) < low && std::ranges::none_of(feet, [](const Foot& foot) { return foot.away() > kNear; })) {
    for (Step& step : list) {
      for (const auto& [joint, angle] : step.joints) angles[joint] = angle;
      if (lowest(angles) >= low) break;
      std::erase_if(step.joints, [&](const auto& entry) { return robot.carrying[entry.first]; });
    }
    return list;
  }

  std::vector<Step> way = to_places(robot, first, angles, feet);
  way.insert(way.end(), list.begin() + 1, list.end());
  return way;
}

bool stands_flat(const Robot& robot, const Angles& angles) {
  if (robot.legs.size() < 4) return true;  // three feet always stand in one plane
  std::vector<Place> feet;
  Place middle{};
  for (const Leg& leg : robot.legs) {
    feet.push_back(foot(leg, angles));
    for (std::size_t i = 0; i < 3; ++i) middle.at(i) += feet.back().at(i) / static_cast<double>(robot.legs.size());
  }
  double xx = 0, xy = 0, yy = 0, xz = 0, yz = 0;  // the plane that fits them best goes through their middle
  for (Place& foot : feet) {
    for (std::size_t i = 0; i < 3; ++i) foot.at(i) -= middle.at(i);
    xx += foot[0] * foot[0], xy += foot[0] * foot[1], yy += foot[1] * foot[1];
    xz += foot[0] * foot[2], yz += foot[1] * foot[2];
  }
  const double whole = xx * yy - xy * xy;
  if (!(whole > 0)) return true;  // all in one line: no plane to compare with
  const double a = (xz * yy - yz * xy) / whole;
  const double b = (yz * xx - xz * xy) / whole;
  return std::ranges::all_of(feet,
                             [&](const Place& foot) { return std::abs(foot[2] - a * foot[0] - b * foot[1]) <= kFlat; });
}

std::vector<Step> feet_home(const Robot& robot, const Angles& from, const JointSet& weak) {
  Angles angles = from;
  JointSet named;
  for (const Step& step : robot.stand)
    for (const auto& [joint, angle] : step.joints)
      if (robot.carrying[joint]) {
        angles[joint] = angle;
        named.set(joint);
      }
  Step stands{kHome, {}};
  for (JointIndex j = 0; j < angles.size(); ++j)
    if (named[j]) stands.joints.emplace_back(j, angles[j]);
  return to_places(robot, stands, angles, feet_of(robot, angles, from, weak));
}

}  // namespace rospider::guard
