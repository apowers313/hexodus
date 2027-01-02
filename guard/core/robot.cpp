#include "core/robot.hpp"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <nlohmann/json.hpp>
#include <stdexcept>

namespace hexodus::guard {

using nlohmann::json;

namespace {

double number(const json& object, const char* name) {
  const double value = object.at(name).get<double>();
  if (!std::isfinite(value)) throw std::runtime_error(std::string(name) + " is not a finite number");
  return value;
}

std::optional<std::array<double, 3>> vector3(const json& object, const char* name) {
  if (!object.contains(name)) return std::nullopt;
  const auto value = object.at(name).get<std::array<double, 3>>();
  if (!std::ranges::all_of(value, [](double x) { return std::isfinite(x); })) return std::nullopt;
  return value;
}

std::vector<Step> steps(const Robot& robot, const json& lists, const char* name) {
  std::vector<Step> result;
  if (!lists.contains(name)) return result;
  for (const json& entry : lists.at(name)) {
    Step step{number(entry, "seconds"), {}};
    if (step.seconds <= 0) throw std::runtime_error(std::string(name) + ": seconds must be larger than 0");
    for (const auto& [joint, angle] : entry.at("joints").items()) {
      const auto index = robot.find(joint);
      if (!index) throw std::runtime_error(std::string(name) + " names an unknown joint: " + joint);
      const double value = angle.get<double>();
      if (!(value >= robot.joints[*index].low && value <= robot.joints[*index].high))
        throw std::runtime_error(std::string(name) + " needs " + joint + " outside its limits");
      step.joints.emplace_back(*index, value);
    }
    result.push_back(std::move(step));
  }
  return result;
}

Power power(const json& entry) {
  Power result;
  result.battery = entry.at("battery").get<bool>();
  if (!result.battery) return result;
  result.refuse_walk = number(entry, "refuse_walk");
  result.lie_down = number(entry, "lie_down");
  result.unlock = number(entry, "unlock");
  result.power_off = number(entry, "power_off");
  result.charge = entry.value("charge", result.charge);
  if (entry.contains("drop")) {
    result.drop_holding = number(entry.at("drop"), "holding");
    result.drop_walking = number(entry.at("drop"), "walking");
  }
  return result;
}

template <std::size_t N>
std::array<double, N> finite(const json& object, const char* name) {
  const auto value = object.at(name).get<std::array<double, N>>();
  if (!std::ranges::all_of(value, [](double x) { return std::isfinite(x); }))
    throw std::runtime_error(std::string("shape: ") + name + " is not finite");
  return value;
}

void read_shape(Robot& robot, const json& shape) {
  for (const json& entry : shape) {
    Link link;
    if (!robot.links.empty()) {
      link.on = entry.at("on").get<std::size_t>();
      link.joint = robot.find(entry.at("joint").get<std::string>());
      if (link.on >= robot.links.size() || !link.joint) throw std::runtime_error("shape: a link hangs on nothing");
      link.at = finite<3>(entry, "at");
      link.turned = finite<9>(entry, "turned");
      link.axis = finite<3>(entry, "axis");
      const double size = std::hypot(link.axis[0], link.axis[1], link.axis[2]);
      if (std::abs(size - 1) > 1e-3) throw std::runtime_error("shape: an axis must have length 1");
      for (double& part : link.axis) part /= size;
      link.factor = number(entry, "factor");
    }
    for (const json& piece : entry.at("boxes")) {
      Box box{robot.links.size(), {}, finite<3>(piece, "at"), finite<3>(piece, "half"), finite<9>(piece, "turned")};
      if (const auto part = piece.at("part").get<std::string>(); !part.empty()) {
        const auto found = std::ranges::find(robot.parts, part);
        box.part = static_cast<std::size_t>(found - robot.parts.begin());
        if (found == robot.parts.end()) robot.parts.push_back(part);
      }
      robot.boxes.push_back(box);
    }
    robot.links.push_back(link);
  }
}

Robot read_robot(const json& file) {
  if (file.at("format") != 1) throw std::runtime_error("unknown format of the robot file");
  Robot robot;
  robot.name = file.at("name").get<std::string>();
  robot.driver = file.at("driver").get<std::string>();
  robot.walks = file.contains("motion");
  const double rounds = number(file, "rounds_per_second");
  if (rounds < 5 || rounds > 200) throw std::runtime_error("rounds_per_second must be 5 to 200");
  robot.round_seconds = 1 / rounds;
  for (const json& entry : file.at("joint")) {
    Joint joint;
    joint.name = entry.at("name").get<std::string>();
    if (entry.at("kind") != "position") throw std::runtime_error(joint.name + ": only the kind position is built");
    const auto limits = entry.at("limits").get<std::array<double, 2>>();
    joint.low = limits[0];
    joint.high = limits[1];
    joint.speed = number(entry, "speed");
    joint.direct = entry.at("direct").get<bool>();
    joint.keep_within = number(entry, "keep_within");
    joint.blocked_at = number(entry, "blocked_at");
    if (!(joint.low < joint.high) || !std::isfinite(joint.low + joint.high) || joint.speed <= 0 ||
        joint.keep_within <= 0 || joint.blocked_at <= 0)
      throw std::runtime_error(joint.name + ": wrong limits, speed or tolerance");
    if (entry.contains("temperature")) {
      joint.warn = number(entry.at("temperature"), "warn");
      joint.lie_down = number(entry.at("temperature"), "lie_down");
    }
    if (entry.contains("ends")) {
      const json& ends = entry.at("ends");
      joint.touch = Range{joint.low, joint.high};
      if (ends.contains("low")) joint.touch->low = number(ends, "low") - kPastEnd;
      if (ends.contains("high")) joint.touch->high = number(ends, "high") + kPastEnd;
      if (joint.touch->low > joint.low || joint.touch->high < joint.high)
        throw std::runtime_error(joint.name + ": ends inside the limits");
    }
    if (robot.find(joint.name)) throw std::runtime_error(joint.name + " is there twice");
    if (robot.joints.size() < kMaxJoints) {
      robot.grippers[robot.joints.size()] = entry.contains("gripper");
      // A gripper has to press: its target lies behind what it holds.
      robot.spared[robot.joints.size()] = joint.direct && !entry.contains("gripper");
    }
    robot.joints.push_back(std::move(joint));
  }
  if (robot.joints.empty() || robot.joints.size() > kMaxJoints) throw std::runtime_error("1 to 64 joints are needed");
  for (const json& entry : file.at("pair_limit")) {
    const auto names = entry.at("joints").get<std::array<std::string, 2>>();
    const auto factors = entry.at("factors").get<std::array<double, 2>>();
    const auto first = robot.find(names[0]);
    const auto second = robot.find(names[1]);
    if (!first || !second) throw std::runtime_error("a pair limit names an unknown joint");
    robot.pairs.push_back({*first, *second, factors[0], factors[1], number(entry, "max")});
  }
  for (const json& entry : file.value("leg", json::array())) {
    Leg& leg = robot.legs.emplace_back();
    const auto names = entry.at("joints").get<std::array<std::string, 3>>();
    for (std::size_t i = 0; i < names.size(); ++i) {
      const auto index = robot.find(names.at(i));
      if (!index) throw std::runtime_error("a leg names an unknown joint: " + names.at(i));
      leg.joints.at(i) = *index;
    }
    leg.hip_at = entry.at("hip_at").get<std::array<double, 3>>();
    leg.lengths = entry.at("lengths").get<std::array<double, 3>>();
    leg.zero = entry.at("zero").get<std::array<double, 3>>();
  }
  read_shape(robot, file.value("shape", json::array()));
  const json& body = file.at("body");
  robot.max_ending = number(body, "max_ending");
  robot.step_cycle = number(body, "step_cycle");
  robot.max_tilt = number(body, "max_tilt");
  robot.posture_within = number(body, "posture_within");
  if (robot.walks) {
    const char* const axes[] = {"x", "y", "turn"};
    const char* const parts[] = {"height", "roll", "pitch"};
    for (std::size_t i = 0; i < 3; ++i) {
      robot.max_speed.at(i) = number(body.at("max_speed"), axes[i]);
      const auto range = body.at("pose").at(parts[i]).get<std::array<double, 2>>();
      robot.pose.at(i) = {range[0], range[1]};
    }
    for (const json& entry : file.value("gait", json::array())) {
      Gait& gait = robot.gaits.emplace_back(Gait{entry.at("name").get<std::string>(), {}});
      for (std::size_t i = 0; i < 3; ++i) gait.max_speed.at(i) = number(entry.at("max_speed"), axes[i]);
    }
  }
  const json& lists = file.at("pose_list");
  robot.stand = steps(robot, lists, "stand");
  robot.lie_down = steps(robot, lists, "lie_down");
  robot.rest_limb = steps(robot, lists, "rest_limb");
  robot.raise_limb = steps(robot, lists, "raise_limb");
  for (const Step& step : robot.stand)
    for (const auto& [joint, angle] : step.joints) robot.carrying.set(joint);
  robot.spared &= ~robot.carrying;
  return robot;
}

// The strictest battery of the file: used when the settings name none.
Power strictest(const json& powers) {
  Power result;
  for (const auto& [name, entry] : powers.items()) {
    const Power candidate = power(entry);
    if (candidate.battery && (!result.battery || candidate.lie_down > result.lie_down)) result = candidate;
  }
  return result;
}

bool in_pose_lists(const Robot& robot, JointIndex joint, double low, double high) {
  for (const auto* list : {&robot.stand, &robot.lie_down, &robot.rest_limb, &robot.raise_limb})
    for (const Step& step : *list)
      for (const auto& [index, angle] : step.joints)
        if (index == joint && (angle < low || angle > high)) return false;
  return true;
}

void join(Robot& robot, const json& file, const json& settings) {
  const auto disagree = [&robot](const std::string& what) {
    robot.settings_disagree = true;
    robot.notes.push_back("settings are looser than the robot file: " + what);
  };
  if (settings.at("owner").at("robot") != robot.name) throw std::runtime_error("they are for another robot");
  robot.power = power(file.at("power").at(settings.at("owner").at("power").get<std::string>()));
  const double alone = settings.at("owner").value("lie_down_after", robot.lie_down_after);
  if (!may_stand_alone(alone)) throw std::runtime_error("lie_down_after must be 10 to 600");
  robot.lie_down_after = alone;
  const json warning = settings.at("owner").value("battery_warning", json(robot.battery_warning));
  if (!warning.is_number_integer() || warning < 5 || warning > 50)
    throw std::runtime_error("battery_warning must be a whole number, 5 to 50");
  robot.battery_warning = warning;
  const json& joints = settings.at("joint");
  for (JointIndex j = 0; j < robot.joints.size(); ++j) {
    Joint& joint = robot.joints[j];
    const json& own = joints.at(joint.name);
    const auto limits = own.at("limits").get<std::array<double, 2>>();
    if (!(limits[0] >= joint.low && limits[1] <= joint.high && limits[0] < limits[1])) {
      disagree("limits of " + joint.name);
    } else if (!in_pose_lists(robot, j, limits[0], limits[1])) {
      disagree("a stored motion needs more than the limits of " + joint.name);
    } else {
      joint.low = limits[0];
      joint.high = limits[1];
    }
    joint.zero = own.contains("zero") ? number(own, "zero") : 0.0;
    if (std::abs(joint.zero) > number(file.at("joint").at(j), "zero_within") + 1e-9) {
      disagree("zero point of " + joint.name);
      joint.zero = 0;
    }
    if (own.contains("offset")) joint.offset = own.at("offset").get<int>();
  }
  if (robot.walks) {
    const char* const axes[] = {"x", "y", "turn"};
    for (std::size_t i = 0; i < 3; ++i) {
      const double speed = number(settings.at("speed"), axes[i]);
      if (!(speed >= 0 && speed <= robot.max_speed.at(i))) {
        disagree(std::string("speed ") + axes[i]);
      } else {
        robot.max_speed.at(i) = speed;
      }
    }
    // An own walking program has its own ways to set the feet, and nobody has told us their names.
    const json own = settings.at("owner").value("motion", json::object());
    if (own.value("program", "legged") != "legged") robot.gaits.clear();
  }
  if (settings.contains("tilt")) {
    // One measured on a slope would move the rule for a tilted body by as much.
    const auto up = vector3(settings.at("tilt"), "acceleration");
    if (!up || !((*up)[2] > std::cos(kLevelWithin) * std::hypot((*up)[0], (*up)[1], (*up)[2]))) {
      disagree("the tilt sensor was not measured on level ground");
    } else if (const auto turn = vector3(settings.at("tilt"), "turn");
               turn && !(std::hypot((*turn)[0], (*turn)[1], (*turn)[2]) <= kTurnAtRest)) {
      disagree("the tilt sensor was not measured at rest");
    } else {
      robot.level_acceleration = up;
      robot.level_turn = turn;
    }
  }
  if (settings.contains("refused") && !settings.at("refused").empty()) {
    robot.settings_refused = true;
    robot.notes.emplace_back("the settings hold a mistake; the last good ones are in use");
  }
}

// The defaults, and what the owner may write, are in src/hexodus_robot/settings/chimes.py. Here only what can be
// played.
void read_chimes(Robot& robot, const json& settings) {
  try {
    robot.sounds = settings.at("owner").value("sounds", true);
    if (!robot.sounds) return;
    const json& chimes = settings.at("chimes");
    for (std::size_t i = 0; i < kChimes.size(); ++i) {
      try {
        robot.chimes.at(i) = read_tune(chimes.at(kChimes.at(i)));
      } catch (const std::exception& error) {
        robot.notes.push_back(std::string("no chime ") + kChimes.at(i) + ": " + error.what());
      }
    }
  } catch (const json::exception& error) {
    robot.notes.push_back(std::string("no chimes: ") + error.what());
  }
}

json read(const std::filesystem::path& path) {
  std::ifstream stream(path);
  if (!stream) throw std::runtime_error("cannot be opened");
  return json::parse(stream);
}

}  // namespace

std::optional<JointIndex> Robot::find(std::string_view joint) const {
  for (JointIndex j = 0; j < joints.size(); ++j)
    if (joints[j].name == joint) return j;
  return std::nullopt;
}

Tune read_tune(const json& notes) {
  constexpr std::size_t kMostNotes = 32;
  constexpr double kLongest = 3;
  Tune tune;
  double free = 0;  // from when on the buzzer has ended the note before
  if (!notes.is_array() || notes.size() > kMostNotes) throw std::runtime_error("no list of at most 32 notes");
  for (const json& entry : notes) {
    const auto [at, pitch, seconds] = entry.get<std::array<double, 3>>();
    if (!(at >= free && at + seconds <= kLongest && pitch >= kLeastSound.pitch && pitch <= kMostSound.pitch &&
          seconds >= kLeastSound.seconds && seconds <= kMostSound.seconds))
      throw std::runtime_error("a note that the buzzer cannot play");
    tune.push_back({at, {pitch, seconds}});
    free = at + seconds;
  }
  return tune;
}

Robot make_robot(const json& file, const json& settings) {
  Robot plain = read_robot(file);
  plain.power = strictest(file.at("power"));
  read_chimes(plain, settings);  // also when the rest cannot be used
  Robot robot = plain;
  try {
    join(robot, file, settings);
    return robot;
  } catch (const std::exception& error) {
    plain.settings_refused = true;
    plain.notes.push_back(std::string("the settings cannot be used: ") + error.what());
    return plain;
  }
}

Robot load_robot(const std::filesystem::path& robot, const std::filesystem::path& settings, json& file) {
  file = read(robot);
  json own;
  std::string mistake;
  try {
    own = read(settings);
  } catch (const std::exception& error) {
    mistake = error.what();
  }
  Robot result = make_robot(file, own);
  if (!mistake.empty()) result.notes.push_back(settings.string() + ": " + mistake);
  return result;
}

}  // namespace hexodus::guard
