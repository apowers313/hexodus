// Plays plans, endings and stored lists, by position and not by clock (11.3): after a pause of the computer it goes on
// where it was.
#pragma once

#include <array>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "core/own_body.hpp"
#include "core/robot.hpp"

namespace hexodus::guard {

struct WayPoint {
  double seconds = 0;  // from the start of the ending
  Angles angles;
};
// How far a walk with an end of its own is. The walking program says it; the guard only passes it on.
struct Walked {
  std::int64_t number = 0;  // of the order
  double gone = 0;
  bool reached = false, done = false;
  bool by_lidar = false;  // measured; otherwise added up from the steps
};

struct Plan {
  RoundNumber round = 0;  // of `first`
  std::string lease;
  Angles first, second;
  std::vector<WayPoint> ending;
  std::array<double, 3> velocity{};  // what the body probably does
  bool done = false, gripped = false;
  std::optional<Walked> walked{};
  std::optional<std::array<double, 3>> walking{};  // the gait walks up to this: less than accepted where the legs must
};
// A joint that may pass its limits slowly, and how far, so that its own metal can be found (10.5).
struct Touch {
  JointIndex joint = 0;
  Range range;
};
struct PlanFault {
  std::string_view check;  // a code of plan_check
  std::optional<JointIndex> joint;
  std::string_view part{};  // what the arm would touch
};

// Straight lines between points, walked in whole rounds.
struct Path {
  struct Point {
    double at = 0;  // rounds from the start
    Angles angles;
  };
  Angles from;
  std::vector<Point> points;
  RoundNumber position = 0;

  RoundNumber length() const;
  Angles at(RoundNumber position) const;
};

class Player {
 public:
  enum class Used : std::uint8_t { none, first, second, ending, list };

  explicit Player(const Robot& robot) : robot_(robot), targets_(robot.joints.size()), body_(robot) {}

  // Where a joint may be sent now: inside its limits, or as far as a touch goes. One that is beyond may be there, but
  // goes only inward: a gripper too far open can break, so closing it is never refused; and a touched joint comes back.
  Range allowed(JointIndex joint) const;

  // Checks a plan against the limits (10.5) and keeps it for the next round. `now` is the present round; `end_by` the
  // round by which it must be at rest, when that is fixed. A plan that comes a round late and fits no more is dropped
  // without a fault: it counts as missing. `read`: where the touched joint was found last.
  std::optional<PlanFault> accept(Plan plan, RoundNumber now, std::optional<RoundNumber> end_by,
                                  std::optional<double> read = {});

  // What the present wish lets pass its limits. Without one a joint that is still beyond may only come back.
  void let_touch(const std::optional<Touch>& touch);
  const std::optional<Touch>& touch() const { return touch_; }  // named now, or not back yet
  bool beyond(JointIndex joint) const;                          // its target is outside its limits, or will be

  // Works out the targets of a round. `none`: nothing to play, the targets stay.
  Used next(RoundNumber round);

  void hold();                         // forgets plan and path; the targets stay
  void drop_next() { next_.reset(); }  // the plan accepted but not yet used
  void begin_ending();                 // of the plan in use, from the targets sent last
  void play(const Path& path);         // a stored ending or list; its start counts as sent
  // From the present targets. A joint outside its limits comes inside with the first step, named there or not, and so
  // do two that are too near each other.
  Path list(const std::vector<Step>& steps) const;
  std::optional<Path> ending() const;  // what would be left to play if everything else failed now

  bool finished() const;            // the path or the plan has come to rest
  RoundNumber left() const;         // rounds until then
  bool waiting_plan_rests() const;  // the plan for the next round changes nothing
  const std::optional<Plan>& waiting() const { return next_; }
  const std::optional<Plan>& plan() const { return plan_; }

  const Angles& targets() const { return targets_; }
  OwnBody& body() { return body_; }
  void set_target(JointIndex joint, double angle) { targets_[joint] = angle; }

 private:
  std::optional<PlanFault> check_touch(const Plan& plan, JointIndex j, std::optional<double> read) const;
  bool rests_at(const Plan& plan, const Angles& where, bool with_first) const;
  Path ending_of(const Plan& plan, const Angles& from) const;

  const Robot& robot_;
  Angles targets_;
  OwnBody body_;
  std::optional<Plan> plan_, next_;
  std::optional<Path> path_;
  std::optional<Touch> touch_;
  bool touching_ = false;  // the present wish names it
};

}  // namespace hexodus::guard
