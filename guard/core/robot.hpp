// The robot as the guard knows it: robot.json and settings.json, checked and joined (11.2, 13.2).
#pragma once

#include <array>
#include <filesystem>
#include <nlohmann/json.hpp>
#include <numbers>
#include <optional>
#include <string>
#include <vector>

#include "core/types.hpp"
#include "drivers/driver.hpp"

namespace hexodus::guard {

constexpr double kRounding = 1e-3;  // radians by which rounded numbers in a message may miss a limit of speed
// How far past the drawn end of a joint a touch may lead: a horn on the next tooth (14.4 degrees), and 5 to press.
constexpr double kPastEnd = 0.34;
constexpr double kLevelWithin = 10 * std::numbers::pi / 180;  // how far from level the tilt sensor may be mounted
constexpr double kTurnAtRest = 0.35;  // rad/s, 20 degrees; as wrong as such a sensor may be. Moves the tilt by 10

struct Range {
  double low = 0, high = 0;
};
struct Joint {
  std::string name;
  double low = 0, high = 0;  // limits in force, radians
  double speed = 0;          // rad/s
  bool direct = false;       // may stand in a wish
  double keep_within = 0, blocked_at = 0;
  std::optional<double> warn, lie_down;  // Celsius
  double zero = 0;                       // subtracted from what the servo shows
  std::optional<int> offset;             // stored in the servo when it was calibrated
  // Where a wish may lead it that names it in `touch`: past its own metal. None: nothing is known to end it.
  std::optional<Range> touch;
};
struct PairLimit {  // a * q[first] + b * q[second] <= max
  JointIndex first = 0, second = 0;
  double a = 0, b = 0, max = 0;
};
struct Leg {
  std::array<JointIndex, 3> joints{};                 // hip, upper, lower
  std::array<double, 3> hip_at{}, lengths{}, zero{};  // 11.2
};
// The drawing of the robot, as far as its arm can touch it (11.2). Empty when nothing may be moved directly.
struct Link {  // what one joint moves, after the link it hangs on; the first is the body
  std::size_t on = 0;
  std::optional<JointIndex> joint;
  double factor = 1;  // of the angle, for what gears move along
  std::array<double, 3> at{}, axis{};
  std::array<double, 9> turned{};  // rows
};
struct Box {
  std::size_t on = 0;               // its link
  std::optional<std::size_t> part;  // of Robot::parts; none: a piece of the arm
  std::array<double, 3> at{}, half{};
  std::array<double, 9> turned{};
};
struct Step {
  double seconds = 0;
  std::vector<std::pair<JointIndex, double>> joints;
};
struct Power {  // volts; none for a supply that is no battery
  bool battery = false;
  double refuse_walk = 0, lie_down = 0, unlock = 0, power_off = 0;
  std::vector<std::pair<double, double>> charge;  // volts at rest, percent; rising. Empty: the charge is not told
  double drop_holding = 0, drop_walking = 0;      // volts lost while the servos hold, and while it walks
};

struct Note {
  double at = 0;  // seconds after the begin of the chime
  Sound sound{};
};
using Tune = std::vector<Note>;  // empty: silence
// What the robot says with its buzzer. When two fall together the earlier in this list is heard. The last one is not of
// the robot: somebody at the page tries how a chime sounds.
enum class Chime : std::uint8_t { must_lie_down, something_wrong, about_to_move, sleep, battery_low, ready, trial };
constexpr std::array kChimes = {"must_lie_down", "something_wrong", "about_to_move", "sleep", "battery_low", "ready"};

struct Gait {
  std::string name;
  std::array<double, 3> max_speed{};  // forward, left, turn
};

struct Robot {
  std::string name, driver;
  bool walks = false;  // a body model exists for it
  double round_seconds = 0;
  std::vector<Joint> joints;
  std::vector<PairLimit> pairs;
  std::vector<Leg> legs;  // may be empty
  std::vector<Link> links;
  std::vector<Box> boxes;
  std::vector<std::string> parts;  // what the arm can touch, as robot.json names it
  double max_ending = 0, step_cycle = 0, max_tilt = 0, posture_within = 0;
  std::array<double, 3> max_speed{};  // forward, left, turn
  std::array<Range, 3> pose{};        // height, roll, pitch
  std::vector<Gait> gaits;            // that a wish may name. Empty with an own walking program
  std::vector<Step> stand, lie_down, rest_limb, raise_limb;
  JointSet carrying;  // the joints that bear the body: those that standing up moves
  JointSet grippers;
  JointSet spared;                          // may give up the last bit of the way to their target (10.3, rule 13)
  bool sounds = true;                       // false: all chimes are empty, and none is tried
  std::array<Tune, kChimes.size()> chimes;  // in the order of Chime
  double lie_down_after = 60;               // seconds that it stands with nobody in control
  int battery_warning = 10;                 // percent of charge below which it warns; it rules nothing
  Power power;
  std::optional<std::array<double, 3>> level_acceleration, level_turn;  // of the tilt sensor, from the calibration
  bool settings_refused = false;                                        // the settings hold a mistake
  bool settings_disagree = false;                                       // they are looser than the robot file
  std::vector<std::string> notes;                                       // for the log: what was wrong

  std::optional<JointIndex> find(std::string_view joint) const;
};

// Throws std::runtime_error when the robot file cannot be used. Settings that cannot be used leave the limits of the
// robot file and forbid arming. `file` receives the robot file for the board driver.
Robot load_robot(const std::filesystem::path& robot, const std::filesystem::path& settings, nlohmann::json& file);
Robot make_robot(const nlohmann::json& file, const nlohmann::json& settings);
// [[at, hertz, seconds], ...]. Throws when it is no such list, or when the buzzer or the ear could not follow.
Tune read_tune(const nlohmann::json& notes);

// Seconds that a robot may be told to stand with nobody in control.
constexpr bool may_stand_alone(double seconds) { return seconds >= 10 && seconds <= 600; }

}  // namespace hexodus::guard
