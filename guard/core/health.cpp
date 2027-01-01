#include "core/health.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>
#include <tuple>

namespace hexodus::guard {

namespace {

constexpr double kGravitySeconds = 0.5;  // how slowly gravity corrects the turn rates
constexpr double kJudgeSeconds = 10;     // battery (10.4)
constexpr double kChargeSeconds = 120;  // how slowly the charge follows: a battery needs minutes to recover from a load
constexpr double kChargeSteps = 0.75;   // percent it must have moved, so that the number does not flicker
constexpr double kHoldSettles = 0.2;    // s after a first target in which "limp" is an old answer
constexpr double kLostFor = 1;          // s without any answer about a servo, after which each more counts as silence
constexpr double kMostError = 2;        // times `blocked_at`
// A leg joint that stood still while its error changed by so much (times `blocked_at`, 6 degrees) is held. Of a sound
// robot one that stood so still came to 3.3 degrees at most (two sessions, recordings of 2026-12-31).
constexpr double kHeldError = 1.2;
constexpr std::size_t kMostReadings = 32;  // more never fit into a round

using Vector = std::array<double, 3>;

double dot(const Vector& a, const Vector& b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
Vector cross(const Vector& a, const Vector& b) {
  return {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
}
std::optional<Vector> unit(const Vector& v) {
  const double length = std::sqrt(dot(v, v));
  if (!(length > 1e-3) || !std::isfinite(length)) return std::nullopt;
  return Vector{v[0] / length, v[1] / length, v[2] / length};
}

}  // namespace

void Errors::add(Time now, double error, double place, double span) {
  errors_.push_back({now, error, place});
  while (now - errors_.front().at > span) errors_.pop_front();
}

bool Errors::above(Time now, double limit, double span, bool swings) const {
  if (errors_.size() < 3 || now - errors_.front().at < 0.85 * span) return false;
  // A servo pushes with all its force a few degrees off already. Counted no farther, a short knock is over before it
  // counts as blocked, however far it threw the joint.
  double sum = 0;
  for (const Error& one : errors_) sum += std::min(std::abs(one.error), kMostError * limit);
  const auto [back, front] = std::ranges::minmax(errors_, {}, &Error::place);
  const auto [below, over] = std::ranges::minmax(errors_, {}, &Error::error);
  const bool held = swings && front.place - back.place <= limit / 2 && over.error - below.error > kHeldError * limit;
  return sum / static_cast<double>(errors_.size()) > (held ? limit / 4 : limit);
}

Tilt::Tilt(const Robot& robot) : turn_{{{1, 0, 0}, {0, 1, 0}, {0, 0, 1}}} {
  if (robot.level_turn) bias_ = *robot.level_turn;
  const auto up = robot.level_acceleration ? unit(*robot.level_acceleration) : std::nullopt;
  if (!up) return;
  // The shortest turn that brings the measured "up" to +z.
  const double x = (*up)[0];
  const double y = (*up)[1];
  const double z = (*up)[2];
  const double k = 1 / (1 + z);
  turn_ = {{{1 - k * x * x, -k * x * y, -x}, {-k * x * y, 1 - k * y * y, -y}, {x, y, z}}};
}

Tilt::Vector Tilt::level(const Vector& v) const { return {dot(turn_[0], v), dot(turn_[1], v), dot(turn_[2], v)}; }

void Tilt::add(const ImuSample& sample) {
  const auto pull = unit(level(sample.acceleration));
  if (!pull) return;
  const double seconds = sample.taken - taken_;
  taken_ = sample.taken;
  if (!up_ || !(seconds >= 0 && seconds < 0.5)) {
    up_ = pull;
    return;
  }
  Vector rate = sample.turn;
  for (std::size_t i = 0; i < 3; ++i) rate.at(i) -= bias_.at(i);
  const Vector moved = cross(level(rate), *up_);  // a direction at rest in the world turns the other way in the body
  const double weight = seconds / (kGravitySeconds + seconds);
  Vector next{};
  for (std::size_t i = 0; i < 3; ++i)
    next.at(i) = (1 - weight) * (up_->at(i) - moved.at(i) * seconds) + weight * pull->at(i);
  up_ = unit(next).value_or(*pull);
}

std::array<double, 2> Tilt::roll_pitch() const {
  if (!up_) return {0, 0};
  const Vector& u = *up_;
  return {std::atan2(u[1], u[2]), std::atan2(-u[0], std::hypot(u[1], u[2]))};
}

double Tilt::angle() const { return up_ ? std::acos(std::clamp((*up_)[2], -1.0, 1.0)) : 0; }

void Battery::add(double volts, Time taken, double drop) {
  if (!table_.empty()) {
    const double seconds = readings_ == 0 ? 0 : taken - this->taken();
    ++readings_;
    // At first the plain mean of all, so that the first number is right at once.
    const double weight = std::clamp(seconds / (kChargeSeconds + seconds), 1.0 / readings_, 1.0);
    rest_ += weight * (volts + drop - rest_);
    const double percent = percent_at_rest();
    if (!shown_ || std::abs(percent - *shown_) >= kChargeSteps)
      shown_ = std::max(1, static_cast<int>(std::lround(percent)));
  }
  samples_.emplace_back(taken, volts);
  while (taken - samples_.front().first > kJudgeSeconds + 0.5) samples_.pop_front();
}

void Battery::clear() {
  samples_.clear();
  readings_ = 0;
  shown_.reset();
}

double Battery::percent_at_rest() const {
  const auto above = std::ranges::upper_bound(table_, rest_, {}, &std::pair<double, double>::first);
  if (above == table_.begin()) return table_.front().second;
  if (above == table_.end()) return table_.back().second;
  const auto& [low, from] = *std::prev(above);
  const auto& [high, to] = *above;
  return from + (to - from) * (rest_ - low) / (high - low);
}

std::optional<int> Battery::charge(Time now) const { return judged(now) ? shown_ : std::nullopt; }

std::optional<double> Battery::voltage() const {
  if (samples_.empty()) return std::nullopt;
  return samples_.back().second;
}

std::optional<double> Battery::judged(Time now) const {
  if (samples_.size() < 3 || now - samples_.front().first < kJudgeSeconds - 1.1) return std::nullopt;
  const double sum = std::accumulate(samples_.begin(), samples_.end(), 0.0,
                                     [](double s, const auto& sample) { return s + sample.second; });
  return sum / static_cast<double>(samples_.size());
}

Health::Health(const Robot& robot)
    : tilt(robot),
      battery(robot.power),
      robot_(robot),
      joints_(robot.joints.size()),
      errors_(robot.joints.size()),
      asked_(robot.joints.size()),
      hold_told_(robot.joints.size()) {}

void Health::add(const Reading& reading) {
  JointHealth& joint = joints_[reading.joint];
  asked_[reading.joint].at(static_cast<std::size_t>(reading.what)) = reading.taken;
  if (!reading.value) {
    if (supply_ != Supply::off) ++joint.lost_answers;
    // An answer that is late tells of the board, the line or this computer, not of the servo. Only when that goes on
    // does it count: then nobody knows what the servo does.
    if (!joint.lost_since) joint.lost_since = reading.taken;
    if (!reading.lost || reading.taken - *joint.lost_since >= kLostFor) ++joint.failures;
    if (joint.taken_as_limp()) joint.holding = false;
    if (joint.failures >= 3) check_holding_.reset(reading.joint);  // or it would be asked before all others for ever
    return;
  }
  if (joint.failures >= 3) check_holding_.set(reading.joint);
  joint.forget_silence();
  joint.answered = true;
  last_answer_ = reading.taken;
  const double value = *reading.value;
  switch (reading.what) {
    case What::position: {
      joint.position = value - robot_.joints[reading.joint].zero;
      joint.taken = reading.taken;
      // The target valid when it was read: a servo is on its way between the last ones, so any of them counts.
      double low = std::numeric_limits<double>::infinity();
      double high = -low;
      for (const auto& [angles, known] : sent_)
        if (known[reading.joint]) {
          low = std::min(low, angles[reading.joint]);
          high = std::max(high, angles[reading.joint]);
        }
      if (low <= high) {
        const double error = *joint.position - std::clamp(*joint.position, low, high);
        errors_[reading.joint].add(reading.taken, error, *joint.position, span());
      }
      break;
    }
    case What::temperature:
      joint.judged_temperature = std::min(value, joint.temperature.value_or(value));
      joint.temperature = value;
      joint.temperature_taken = reading.taken;
      if (joint.judged_temperature >= warn_at(reading.joint)) joint.warm = true;
      if (value < warn_at(reading.joint) - 2) joint.warm = false;
      break;
    case What::voltage:
      joint.voltage = value;
      joint.voltage_taken = reading.taken;
      break;
    case What::holding:
      if (value == 0 && joint.should_hold && reading.taken < hold_told_[reading.joint] + kHoldSettles) break;
      joint.holding = value != 0;
      check_holding_.set(reading.joint, joint.should_hold && value == 0);  // it let go by itself? Ask once more, soon
      break;
    case What::offset:
      joint.offset = static_cast<int>(value);
      break;
    case What::switch_off:
      joint.switch_off = value;
      break;
    case What::limits: {
      const double zero = robot_.joints[reading.joint].zero;
      joint.stored_limits = Range{value - zero, reading.high - zero};
      break;
    }
  }
}

void Health::set_supply(Supply supply, Time now) {
  if (supply == supply_) return;
  if (supply == Supply::on) readable_since_ = now;
  const bool first = supply == Supply::on && supply_ == Supply::not_known;
  supply_ = supply;
  // At the start servos answer before the battery is measured. Who answered had power, so that still counts.
  if (first) {
    for (JointHealth& joint : joints_) joint.forget_silence();
    return;
  }
  if (supply == Supply::off || supply == Supply::on) {
    for (JointHealth& joint : joints_) {  // servos without power forget their target, and may be others afterward
      joint.holding = supply == Supply::off ? std::optional(false) : std::nullopt;
      joint.should_hold = false;
      joint.offset.reset();
      joint.switch_off.reset();
      joint.stored_limits.reset();
      joint.forget_silence();
    }
  }
  if (supply == Supply::off) {
    battery.clear();
    tilt.forget();
  }
}

void Health::targets(const Angles& targets) {
  JointSet joints;
  for (JointIndex j = 0; j < joints_.size(); ++j) joints[j] = joints_[j].should_hold;
  std::rotate(sent_.rbegin(), sent_.rbegin() + 1, sent_.rend());
  sent_[0] = {targets, joints};
}

void Health::told_to_hold(JointIndex joint, Time now) {
  JointHealth& health = joints_[joint];
  health.let_go = false;
  if (health.should_hold) return;
  health.should_hold = true;
  if (health.holding != true) {
    hold_told_[joint] = now;
    health.holding = true;
    check_holding_.set(joint);
  }
  errors_[joint].clear();
}

void Health::told_to_let_go(const JointSet& joints) {
  check_holding_ |= joints;
  for (JointIndex j = 0; j < joints_.size(); ++j)
    if (joints[j]) {
      joints_[j].should_hold = false;
      joints_[j].let_go = true;
      errors_[j].clear();
    }
}

void Health::ask_again() {
  for (JointHealth& joint : joints_) {
    joint.holding.reset();
    joint.forget_silence();
  }
}

void Health::board_returned(Time now) {
  readable_since_ = now;
  battery.clear();
  for (JointHealth& joint : joints_) {
    joint.temperature.reset();
    joint.judged_temperature.reset();
  }
}

ReadOrder Health::order(Time now, std::optional<Time> since, const JointSet& urgent, const JointSet& moving) {
  ReadOrder order;
  order.reserve(kMostReadings);
  const std::size_t count = joints_.size();
  const auto age = [&](JointIndex j, What what) { return now - asked_[j].at(static_cast<std::size_t>(what)); };

  // A servo that did not answer is asked again at once, but only one in a round: each silence costs 5 ms.
  for (JointIndex j = 0; j < count; ++j)
    if (joints_[j].failures > 0 && joints_[j].failures < 3) {
      order.push_back({j, What::position});
      break;
    }
  // Two positions, one temperature or voltage, two positions, one of the rest, and so on.
  std::vector<std::pair<double, JointIndex>> positions, values, rest;
  positions.reserve(count);
  for (JointIndex j = 0; j < count; ++j) {
    double weight = age(j, What::position);
    if (moving[j]) weight *= 4;  // a joint on its way is about 0.2 s old at most, one at rest 0.6 s (8.1)
    if (urgent[j] || (since && joints_[j].taken <= *since)) weight += 1e6;
    positions.emplace_back(weight, j);
    values.emplace_back(age(j, What::temperature), j);
    values.emplace_back(age(j, What::voltage) / 2, j + count);  // shown only, so half as often
    const bool answers = joints_[j].failures < 3;
    rest.emplace_back(age(j, What::holding) + (answers && (check_holding_[j] || !joints_[j].holding) ? 1e6 : 0), j);
    if (!joints_[j].offset) rest.emplace_back(age(j, What::offset) + (answers ? 1e3 : 0), j + count);
    if (!joints_[j].switch_off) rest.emplace_back(age(j, What::switch_off) + (answers ? 1e3 : 0), j + 2 * count);
    // Arming waits for them (10.3, rule 2), so they come before the other two.
    if (!joints_[j].stored_limits) rest.emplace_back(age(j, What::limits) + (answers ? 2e3 : 0), j + 3 * count);
  }
  const auto older = [](const auto& a, const auto& b) { return a.first > b.first; };
  std::ranges::stable_sort(positions, older);
  std::ranges::stable_sort(values, older);
  std::ranges::stable_sort(rest, older);
  rest_first_ = !rest_first_;
  const bool rest_now = rest_first_ || check_holding_.any();  // told to hold or to let go: that must be known first
  std::size_t p = 0;
  std::size_t v = 0;
  std::size_t r = 0;
  while (count > 0 && order.size() < kMostReadings && (p < positions.size() || v < values.size() || r < rest.size())) {
    for (const bool of_the_rest : {rest_now, !rest_now}) {
      for (int i = 0; i < 2 && p < positions.size(); ++i, ++p) order.push_back({positions[p].second, What::position});
      if (of_the_rest) {
        if (r < rest.size()) {
          const std::size_t index = rest[r++].second;
          constexpr std::array kinds = {What::holding, What::offset, What::switch_off, What::limits};
          order.push_back({index % count, kinds.at(index / count)});
        }
      } else if (v < values.size()) {
        const std::size_t index = values[v++].second;
        order.push_back({index % count, index < count ? What::temperature : What::voltage});
      }
    }
  }
  return order;
}

std::optional<double> Health::holds_at(JointIndex joint) const {
  const auto& [position, limits] = std::tie(joints_[joint].position, joints_[joint].stored_limits);
  if (!position || !limits) return position;
  return std::clamp(*position, limits->low, limits->high);
}

bool Health::limits_read() const {
  return std::ranges::all_of(joints_,
                             [](const JointHealth& joint) { return joint.stored_limits || joint.failures >= 3; });
}

Force Health::force() const {
  std::size_t holding = 0;
  for (const JointHealth& joint : joints_) {
    // A servo that never answered is not there; it cannot hold.
    if (!joint.holding && (joint.answered || joint.failures < 3)) return Force::not_known;
    if (joint.holding.value_or(false)) ++holding;
  }
  return holding == 0 ? Force::limp : holding == joints_.size() ? Force::holding : Force::mixed;
}

bool Health::blocked(JointIndex joint, Time now, double limit) const {
  const JointHealth& health = joints_[joint];
  // A joint that is led against its end stands still on purpose while its error grows: only the mean counts for it.
  const bool swings = robot_.carrying[joint] && limit >= robot_.joints[joint].blocked_at;
  return health.should_hold && health.holding.value_or(false) && errors_[joint].above(now, limit, span(), swings);
}

double Health::temperature_age(JointIndex joint, Time now) const {
  return now - std::max(joints_[joint].temperature_taken, readable_since_);
}

bool Health::offset_differs(JointIndex joint) const {
  const auto& stored = robot_.joints[joint].offset;
  const auto& read = joints_[joint].offset;
  return stored && read && *stored != *read;
}

double Health::warn_at(JointIndex joint) const {
  const auto& warn = robot_.joints[joint].warn;
  if (!warn) return std::numeric_limits<double>::infinity();
  const auto& off = joints_[joint].switch_off;
  return off ? std::min(*warn, *off - 15) : *warn;
}

double Health::lie_down_at(JointIndex joint) const {
  const auto& limit = robot_.joints[joint].lie_down;
  if (!limit) return std::numeric_limits<double>::infinity();
  const auto& off = joints_[joint].switch_off;
  return off ? std::min(*limit, *off - 5) : *limit;
}

}  // namespace hexodus::guard
