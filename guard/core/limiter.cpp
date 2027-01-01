#include "core/limiter.hpp"

#include <algorithm>
#include <cmath>

namespace hexodus::guard {

SafeTargets Limiter::check(const Targets& targets, const Health& health, RoundNumber now, JointSet& changed,
                           const std::optional<Touch>& touch) {
  SafeTargets safe;
  if (targets.joints.none()) return safe;
  if (targets.round != now || targets.angles.size() != robot_.joints.size()) {
    changed |= targets.joints;
    return safe;  // old or incomplete: nothing is sent, the servos hold
  }
  safe.targets_.reserve(robot_.joints.size());
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    if (!targets.joints[j]) continue;
    const Joint& joint = robot_.joints[j];
    const double wanted = targets.angles[j];
    const auto& position = health.joint(j).position;
    if (!std::isfinite(wanted) || (!known_[j] && !position)) {
      changed.set(j);
      continue;
    }
    // A joint found outside its limits comes back from where it is: inward only, and no faster than any other.
    const double begin = known_[j] ? last_[j] : position.value_or(last_[j]);
    const Range range = touch && touch->joint == j ? touch->range : Range{joint.low, joint.high};
    const double low = std::min(range.low, begin);
    const double high = std::max(range.high, begin);
    double angle = std::clamp(wanted, low, high);
    const double step = joint.speed * robot_.round_seconds + 2 * kRounding;
    const bool from_last = known_[j] && std::abs(angle - last_[j]) <= step;
    const double here = std::clamp(position.value_or(last_[j]), low, high);
    const double near = std::max(step, joint.keep_within);
    // Of a joint beyond the limits stored in its servo the target is that limit, or, of a servo that did not tell them,
    // the place where it is.
    const bool from_here =
        position && (std::abs(angle - here) <= near || std::abs(angle - health.holds_at(j).value_or(here)) <= near);
    if (!from_last && !from_here) {
      const double from = known_[j] ? last_[j] : here;
      angle = std::clamp(angle, from - step, from + step);
    }
    if (std::abs(angle - wanted) > kRounding) changed.set(j);
    last_[j] = angle;
    known_.set(j);
    safe.targets_.push_back({j, angle});
  }
  return safe;
}

}  // namespace hexodus::guard
