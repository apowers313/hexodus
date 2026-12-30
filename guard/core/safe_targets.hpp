// What a board driver accepts. Both types can be made in one place only, so a way round the limits does not compile.
#pragma once

#include <vector>

#include "core/types.hpp"

namespace rospider::guard {

class SafeTargets {
 public:
  struct Target {
    JointIndex joint;
    double angle;  // radians, corrected by the calibration
  };
  SafeTargets() = default;  // empty: sends no move
  const std::vector<Target>& targets() const { return targets_; }

 private:
  friend class Limiter;
  std::vector<Target> targets_;
};

class LimpPermit {  // proof that the rules allow servos to let go
  friend class Core;
  LimpPermit() = default;
};

}  // namespace rospider::guard
