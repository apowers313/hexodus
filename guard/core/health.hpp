// What is known of joints, battery and tilt, each with its age, and what to read next (8.1, 10.4).
#pragma once

#include <array>
#include <deque>
#include <optional>
#include <vector>

#include "core/robot.hpp"
#include "drivers/driver.hpp"

namespace hexodus::guard {

enum class Force : std::uint8_t { holding, limp, mixed, not_known };

struct JointHealth {
  std::optional<double> position;  // radians, corrected by the calibration
  Time taken = 0;
  std::optional<double> temperature, judged_temperature;  // judged: the lower of the last two, against single errors
  Time temperature_taken = 0;
  std::optional<double> voltage;
  Time voltage_taken = 0;
  std::optional<bool> holding;
  std::optional<int> offset;
  std::optional<double> switch_off;
  std::optional<Range> stored_limits;  // in the servo, which cuts every target to them. Radians, as `position`
  int lost_answers = 0;                // readings without an answer while the servos had power, since the guard started
  int failures = 0;                    // readings in a row in which the servo was silent
  std::optional<Time> lost_since;      // the first of the answers in a row that got lost or came too late
  bool answered = false;               // ever, since the guard started
  bool should_hold = false;            // a target was sent and it was not told to let go
  bool let_go = false;                 // it was told to, and has got no target since
  // Told to let go and silent since: it counts as limp until it says that it holds.
  bool taken_as_limp() const { return let_go && failures >= 3; }
  bool warm = false;  // above the lower limit, and until it is a little below it

  void forget_silence() {
    failures = 0;
    lost_since.reset();
  }
};

// The errors of one step cycle (10.4). A plain rule such as "5 degrees for 1 s" would never see a blocked leg.
class Errors {
 public:
  void add(Time now, double error, double place, double span);
  // Too much in the mean, once the span is covered. Of a leg that stands still although its target moves on, a quarter
  // of that is too much: held in the middle of its swing it is never far from its target. swings: it is a leg. A limb
  // does not go to and fro, and a gripper stands still on purpose when it has closed on something.
  bool above(Time now, double limit, double span, bool swings) const;
  void clear() { errors_.clear(); }

 private:
  struct Error {
    Time at = 0;
    double error = 0, place = 0;  // below its target: less than 0
  };
  std::deque<Error> errors_;
};

// Roll and pitch from the turn rates, corrected slowly by the direction of gravity.
class Tilt {
 public:
  explicit Tilt(const Robot& robot);
  void add(const ImuSample& sample);
  void forget() { up_.reset(); }
  bool fresh(Time now) const { return up_ && now - taken_ <= 0.5; }
  Time taken() const { return taken_; }
  std::array<double, 2> roll_pitch() const;
  double angle() const;  // away from level

 private:
  using Vector = std::array<double, 3>;
  Vector level(const Vector& v) const;  // from the axes of the sensor as mounted to those of the level body

  std::array<Vector, 3> turn_;  // rotation, by rows
  Vector bias_{};
  std::optional<Vector> up_;  // in body axes, length 1
  Time taken_ = 0;
};

class Battery {
 public:
  Battery() = default;
  explicit Battery(const Power& power) : table_(power.charge) {}
  void add(double volts, Time taken, double drop = 0);  // drop: what the present load is known to take away
  void clear();
  std::optional<double> voltage() const;
  std::optional<double> judged(Time now) const;  // mean of the last 10 s; empty until there are 10 s
  // Percent, about: from the voltage it would have at rest, which follows slowly. 1 to 100; empty while not known.
  std::optional<int> charge(Time now) const;
  Time taken() const { return samples_.empty() ? 0 : samples_.back().first; }

 private:
  double percent_at_rest() const;

  std::deque<std::pair<Time, double>> samples_;
  std::vector<std::pair<double, double>> table_;
  double rest_ = 0;  // volts without load
  int readings_ = 0;
  std::optional<int> shown_;
};

class Health {
 public:
  explicit Health(const Robot& robot);

  void add(const Reading& reading);
  void add(const ImuSample& sample) { tilt.add(sample); }
  void set_supply(Supply supply, Time now);
  void targets(const Angles& targets);  // in force from this round on; they count for the servos that should hold
  void told_to_hold(JointIndex joint, Time now);
  void told_to_let_go(const JointSet& joints);
  void ask_again();               // the board is silent: whether the servos hold must be read again
  void board_returned(Time now);  // nothing could be read meanwhile, so ages count from now

  // What to read in this round. Urgent are the positions of `urgent`, and every one older than `since`.
  ReadOrder order(Time now, std::optional<Time> since, const JointSet& urgent, const JointSet& moving);

  const JointHealth& joint(JointIndex j) const { return joints_[j]; }
  // Where a joint is once its servo holds. One found beyond the limits stored in the servo counts as standing at them:
  // there the servo runs by itself, whatever target it gets.
  std::optional<double> holds_at(JointIndex joint) const;
  bool limits_read() const;  // those stored in every servo that answers
  Supply supply() const { return supply_; }
  Force force() const;
  bool holds() const { return force() != Force::limp; }          // "not known" counts as holding (9.5)
  bool blocked(JointIndex joint, Time now, double limit) const;  // limit: radians of mean error
  void clear_errors(JointIndex joint) { errors_[joint].clear(); }
  Time last_answer() const { return last_answer_; }          // of any servo
  double temperature_age(JointIndex joint, Time now) const;  // since the last reading, or since one is possible
  // Another servo than the one that was calibrated.
  bool offset_differs(JointIndex joint) const;
  double warn_at(JointIndex joint) const;      // endless for a joint without the rule
  double lie_down_at(JointIndex joint) const;  // the same

  Tilt tilt;
  Battery battery;

 private:
  double span() const { return std::max(robot_.step_cycle, 1.0); }

  const Robot& robot_;
  std::vector<JointHealth> joints_;
  std::vector<Errors> errors_;
  std::vector<std::array<Time, kWhats>> asked_;  // when the last answer or silence came
  std::vector<Time> hold_told_;
  std::array<std::pair<Angles, JointSet>, 3> sent_;  // the last three rounds of targets
  Supply supply_ = Supply::not_known;
  Time readable_since_ = 0, last_answer_ = 0;
  bool rest_first_ = false;  // alternates, so that neither kind of slow reading starves the other
  JointSet check_holding_;
};

}  // namespace hexodus::guard
