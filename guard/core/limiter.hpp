// The last check before a target leaves, and the only place where SafeTargets are made (10.5).
#pragma once

#include <vector>

#include "core/health.hpp"
#include "core/player.hpp"
#include "core/robot.hpp"
#include "core/safe_targets.hpp"

namespace hexodus::guard {

struct Targets {
  RoundNumber round = -1;  // for which round they were worked out
  Angles angles;
  JointSet joints;  // which of them are to be sent
};

class Limiter {
 public:
  explicit Limiter(const Robot& robot) : robot_(robot), last_(robot.joints.size()), known_() {}

  // Every target inside its limits, or no farther outside than the one before it or, for a first target, than the
  // joint is; and one round's step away from the target sent last or from where the joint is.
  // A target that is not is brought there and its joint noted in `changed`: a fault of our own software.
  // `touch`: a joint that may pass its limits, and how far (10.5).
  SafeTargets check(const Targets& targets, const Health& health, RoundNumber now, JointSet& changed,
                    const std::optional<Touch>& touch = {});

  void resume(JointIndex joint, double target) {  // a guard before this one sent it, and the servo holds it
    last_[joint] = target;
    known_.set(joint);
  }
  void forget(const JointSet& joints) { known_ &= ~joints; }  // the servo let go: its last target counts no more

 private:
  const Robot& robot_;
  Angles last_;
  JointSet known_;
};

}  // namespace hexodus::guard
