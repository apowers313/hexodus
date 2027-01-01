#include "core/player.hpp"

#include <algorithm>
#include <cmath>

#include "errors.hpp"

namespace hexodus::guard {

namespace {
constexpr double kSame = 2e-4;          // radians; the rounding of a message
constexpr double kPartOfRound = 1e-3;   // rounding of seconds to rounds
constexpr double kLimbSpeed = 0.5;      // part of a joint's speed at which a stored list moves the limb
constexpr double kTouchSpeed = 0.1745;  // rad/s, 10 degrees: outward, beyond the limits
constexpr double kTouchAhead = 0.1396;  // radians, 8 degrees: how far a touched joint may be led ahead of its reading
constexpr int kPartings = 30;           // each leaves a quarter of what is too much, when a joint belongs to two pairs

double outside(const Joint& joint, double angle) { return std::max({0.0, joint.low - angle, angle - joint.high}); }

// Two joints beyond the limit of their pair both give way.
void part_pairs(const Robot& robot, Angles& angles) {
  const auto inside = [&](JointIndex j, double angle) {
    return std::clamp(angle, robot.joints[j].low, robot.joints[j].high);
  };
  for (int i = 0; i < kPartings; ++i)
    for (const PairLimit& pair : robot.pairs) {
      const double over = pair.a * angles[pair.first] + pair.b * angles[pair.second] - pair.max;
      if (over <= 0) continue;
      const double part = over / (pair.a * pair.a + pair.b * pair.b);
      angles[pair.first] = inside(pair.first, angles[pair.first] - part * pair.a);
      angles[pair.second] = inside(pair.second, angles[pair.second] - part * pair.b);
    }
}
}  // namespace

RoundNumber Path::length() const {
  return points.empty() ? 0 : static_cast<RoundNumber>(std::ceil(points.back().at - kPartOfRound));
}

Angles Path::at(RoundNumber where) const {
  const Angles* before = &from;
  double begin = 0;
  const auto now = static_cast<double>(where);
  for (const Point& point : points) {
    if (now < point.at - kPartOfRound) {
      const double part = (now - begin) / (point.at - begin);
      Angles result(from.size());
      for (std::size_t j = 0; j < result.size(); ++j)
        result[j] = (*before)[j] + (point.angles[j] - (*before)[j]) * part;
      return result;
    }
    before = &point.angles;
    begin = point.at;
  }
  return *before;
}

Range Player::allowed(JointIndex joint) const {
  const Joint& j = robot_.joints[joint];
  if (touching_ && touch_ && touch_->joint == joint)
    return {std::min(j.low, touch_->range.low), std::max(j.high, touch_->range.high)};
  return {std::min(j.low, targets_[joint]), std::max(j.high, targets_[joint])};
}

void Player::let_touch(const std::optional<Touch>& touch) {
  touching_ = touch.has_value();
  if (touching_)
    touch_ = touch;
  else if (touch_ && !beyond(touch_->joint))
    touch_.reset();
}

bool Player::beyond(JointIndex joint) const {
  const auto out = [&](const Angles& angles) { return outside(robot_.joints[joint], angles[joint]) > kSame; };
  const auto any = [&](const std::optional<Plan>& plan) {
    return plan && (out(plan->first) || out(plan->second) ||
                    std::ranges::any_of(plan->ending, [&](const WayPoint& point) { return out(point.angles); }));
  };
  return out(targets_) || any(plan_) || any(next_) ||
         (path_ && std::ranges::any_of(path_->points, [&](const Path::Point& point) { return out(point.angles); }));
}

// A servo presses with all its force a few degrees ahead of where its joint is. So a joint that goes for its metal is
// never far ahead, unless it is on its way back; and an ending, which nobody watches, leads it no farther out.
std::optional<PlanFault> Player::check_touch(const Plan& plan, JointIndex j, std::optional<double> read) const {
  const Joint& joint = robot_.joints[j];
  const PlanFault fault{plan_check::too_far_ahead, j};
  if (!read) return fault;
  const double side = plan.first[j] + plan.second[j] > joint.low + joint.high ? 1 : -1;
  for (const Angles* angles : {&plan.first, &plan.second}) {
    const double angle = (*angles)[j];
    if (side * (angle - *read) > kTouchAhead && side * (angle - targets_[j]) > -kSame) return fault;
  }
  for (const WayPoint& point : plan.ending)
    if (outside(joint, point.angles[j]) > outside(joint, plan.first[j]) + kSame) return fault;
  return std::nullopt;
}

std::optional<PlanFault> Player::accept(Plan plan, RoundNumber now, std::optional<RoundNumber> end_by,
                                        std::optional<double> read) {
  const std::size_t count = robot_.joints.size();
  if (plan.round != now + 1 && plan.round != now) return PlanFault{plan_check::wrong_round, {}};

  std::vector<Angles*> all = {&plan.first, &plan.second};
  for (WayPoint& point : plan.ending) all.push_back(&point.angles);
  for (const Angles* angles : all)
    if (angles->size() != count) return PlanFault{plan_check::wrong_length, {}};

  for (Angles* angles : all)
    for (JointIndex j = 0; j < count; ++j) {
      const Range range = allowed(j);
      double& angle = (*angles)[j];
      if (!(angle >= range.low - kSame && angle <= range.high + kSame)) return PlanFault{plan_check::limits, j};
      angle = std::clamp(angle, range.low, range.high);
    }
  for (const Angles* angles : all)
    for (const PairLimit& pair : robot_.pairs)
      if (pair.a * (*angles)[pair.first] + pair.b * (*angles)[pair.second] > pair.max + 2 * kSame)
        return PlanFault{plan_check::pair_limit, pair.first};

  double before = 0;
  for (const WayPoint& point : plan.ending) {
    if (point.seconds <= before) return PlanFault{plan_check::not_at_rest, {}};
    before = point.seconds;
  }
  const auto too_fast = [&](const Angles& a, const Angles& b, double seconds) -> std::optional<PlanFault> {
    for (JointIndex j = 0; j < count; ++j) {
      const Joint& joint = robot_.joints[j];
      if (std::abs(b[j] - a[j]) > joint.speed * seconds + kRounding ||
          (touching_ && touch_ && touch_->joint == j &&
           outside(joint, b[j]) - outside(joint, a[j]) > kTouchSpeed * seconds + kSame))
        return PlanFault{plan_check::speed, j};
    }
    return std::nullopt;
  };
  const double round = robot_.round_seconds;
  const bool late = plan.round <= now;
  if (!late)
    if (auto fault = too_fast(targets_, plan.first, round)) return fault;
  if (auto fault = too_fast(plan.first, plan.second, round)) return fault;
  const Angles* from = &plan.second;
  before = 0;
  for (const WayPoint& point : plan.ending) {
    if (auto fault = too_fast(*from, point.angles, point.seconds - before)) return fault;
    from = &point.angles;
    before = point.seconds;
  }

  if (touching_ && touch_)
    if (auto fault = check_touch(plan, touch_->joint, read)) return fault;

  if (before > robot_.max_ending + kPartOfRound * round) return PlanFault{plan_check::too_long, {}};
  // A late plan is used from its second target on. Its sender could not know where the robot would be instead of at the
  // first: if the second is too far from there, the plan is of no use any more, but nobody made a mistake.
  if (late && too_fast(targets_, plan.second, round)) return std::nullopt;
  if (end_by) {
    // At rest from the first way point on after which nothing changes.
    const Angles& last = plan.ending.back().angles;
    RoundNumber rest = plan.round;
    if (!rests_at(plan, last, true)) {
      rest = plan.round + 1;
      if (!rests_at(plan, last, false)) {
        double seconds = 0;
        for (std::size_t i = plan.ending.size(); i-- > 0;) {
          const Angles& angles = plan.ending[i].angles;
          if (!std::ranges::equal(angles, last, [](double a, double b) { return std::abs(a - b) <= kSame; })) break;
          seconds = plan.ending[i].seconds;
        }
        rest += static_cast<RoundNumber>(std::ceil(seconds / round - 0.05));
      }
    }
    if (rest > *end_by) {
      if (late) return std::nullopt;  // the end was fixed while it was on its way
      return PlanFault{plan_check::too_long, {}};
    }
  }
  // ponytail: the ending is looked at from the second target on. Played from the first it begins a round's way beside
  // that.
  Path way{targets_, {{1, plan.first}, {2, plan.second}}, 0};
  for (const WayPoint& point : plan.ending) way.points.push_back({2 + point.seconds / round, point.angles});
  if (const auto part = body_.hit(way, kRoomForPlan)) return PlanFault{plan_check::own_body, {}, robot_.parts[*part]};
  next_ = std::move(plan);
  return std::nullopt;
}

bool Player::rests_at(const Plan& plan, const Angles& where, bool with_first) const {
  const auto same = [&](const Angles& angles) {
    return std::ranges::equal(angles, where, [](double a, double b) { return std::abs(a - b) <= kSame; });
  };
  return (!with_first || same(plan.first)) && same(plan.second) &&
         std::ranges::all_of(plan.ending, [&](const WayPoint& point) { return same(point.angles); });
}

Path Player::ending_of(const Plan& plan, const Angles& from) const {
  Path path{from, {}, 0};
  // From the first target the way to the first way point is up to a round longer than from the second.
  double seconds = plan.ending.front().seconds;
  for (JointIndex j = 0; j < from.size(); ++j)
    seconds = std::max(seconds, std::abs(plan.ending.front().angles[j] - from[j]) / robot_.joints[j].speed);
  const double later = seconds - plan.ending.front().seconds;
  for (const WayPoint& point : plan.ending)
    path.points.push_back({(point.seconds + later) / robot_.round_seconds, point.angles});
  return path;
}

Player::Used Player::next(RoundNumber round) {
  if (next_ && next_->round <= round) {
    plan_ = std::move(next_);
    next_.reset();
    path_.reset();
  }
  if (path_) {
    if (path_->position < path_->length()) targets_ = path_->at(++path_->position);
    return plan_ ? Used::ending : Used::list;
  }
  if (!plan_) return Used::none;
  if (plan_->round == round) {
    targets_ = plan_->first;
    return Used::first;
  }
  if (plan_->round + 1 == round) {
    targets_ = plan_->second;
    return Used::second;
  }
  path_ = ending_of(*plan_, targets_);
  return next(round);
}

void Player::hold() {
  touch_.reset();
  touching_ = false;
  plan_.reset();
  next_.reset();
  path_.reset();
}

void Player::begin_ending() {
  next_.reset();
  if (path_ || !plan_) return;
  path_ = ending_of(*plan_, targets_);
}

void Player::play(const Path& path) {
  hold();
  path_ = path;
  targets_ = path.from;
}

Path Player::list(const std::vector<Step>& steps) const {
  Path path{targets_, {}, 0};
  Angles from = targets_;
  RoundNumber at = 0;
  for (const Step& step : steps) {
    Angles to = from;
    for (JointIndex j = 0; j < to.size(); ++j) to[j] = std::clamp(to[j], robot_.joints[j].low, robot_.joints[j].high);
    for (const auto& [joint, angle] : step.joints) to[joint] = angle;
    part_pairs(robot_, to);
    double seconds = step.seconds;
    for (JointIndex j = 0; j < to.size(); ++j)
      seconds = std::max(seconds,
                         std::abs(to[j] - from[j]) / (robot_.joints[j].speed * (robot_.carrying[j] ? 1 : kLimbSpeed)));
    at += static_cast<RoundNumber>(std::ceil(seconds / robot_.round_seconds - kPartOfRound));
    path.points.push_back({static_cast<double>(at), to});
    from = to;
  }
  return path;
}

std::optional<Path> Player::ending() const {
  if (path_) {
    if (path_->position >= path_->length()) return std::nullopt;
    Path rest{targets_, {}, 0};
    for (const Path::Point& point : path_->points)
      if (const double at = point.at - static_cast<double>(path_->position); at > kPartOfRound)
        rest.points.push_back({at, point.angles});
    return rest;
  }
  if (!plan_ || rests_at(*plan_, targets_, false)) return std::nullopt;
  return ending_of(*plan_, targets_);
}

RoundNumber Player::left() const {
  if (path_) return path_->length() - path_->position;
  const auto rest = ending();
  return rest ? rest->length() : 0;
}

bool Player::finished() const { return left() <= 0; }

bool Player::waiting_plan_rests() const { return next_ && rests_at(*next_, targets_, true); }

}  // namespace hexodus::guard
