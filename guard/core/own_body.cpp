#include "core/own_body.hpp"

#include <algorithm>
#include <cmath>
#include <limits>

#include "core/player.hpp"

namespace rospider::guard {

namespace {

constexpr double kSame = 1e-4;      // meters: what the rounding of angles in a message moves the hand
constexpr double kStep = 0.05;      // radians between two looks on the way to an order
constexpr double kParallel = 1e-3;  // two edges so nearly parallel give no direction of their own

using Vec = std::array<double, 3>;
using Turn = std::array<double, 9>;

double dot(const Vec& a, const Vec& b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
Vec column(const Turn& t, std::size_t k) { return {t[k], t[k + 3], t[k + 6]}; }
Vec turned(const Turn& t, const Vec& v) {
  return {t[0] * v[0] + t[1] * v[1] + t[2] * v[2], t[3] * v[0] + t[4] * v[1] + t[5] * v[2],
          t[6] * v[0] + t[7] * v[1] + t[8] * v[2]};
}
Vec moved(const Vec& at, const Turn& t, const Vec& v) {
  const Vec w = turned(t, v);
  return {at[0] + w[0], at[1] + w[1], at[2] + w[2]};
}
Turn times(const Turn& a, const Turn& b) {
  Turn c{};
  for (std::size_t i = 0; i < 3; ++i)
    for (std::size_t k = 0; k < 3; ++k)
      c.at(3 * i + k) = a.at(3 * i) * b.at(k) + a.at(3 * i + 1) * b.at(k + 3) + a.at(3 * i + 2) * b.at(k + 6);
  return c;
}
// Round an axis of length 1.
Turn turn(const Vec& axis, double angle) {
  const auto [x, y, z] = axis;
  const double c = std::cos(angle);
  const double s = std::sin(angle);
  const double d = 1 - c;
  return {c + x * x * d,     x * y * d - z * s, x * z * d + y * s, y * x * d + z * s, c + y * y * d,
          y * z * d - x * s, z * x * d - y * s, z * y * d + x * s, c + z * z * d};
}

}  // namespace

OwnBody::OwnBody(const Robot& robot)
    : robot_(robot),
      swings_(robot.parts.size()),
      links_(robot.links.size()),
      boxes_(robot.boxes.size()),
      rooms_(robot.parts.size()),
      least_(robot.parts.size(), kRoomToWalk) {
  for (std::size_t i = 0; i < robot.boxes.size(); ++i) {
    const Box& box = robot.boxes[i];
    (box.part ? rest_ : arm_).push_back(i);
    if (box.part && robot.links[box.on].joint) swings_[*box.part] = true;
    round_.push_back(std::hypot(box.half[0], box.half[1], box.half[2]));
  }
}

// Meters between two boxes, less than 0 when one is inside the other: the widest gap between their shadows on any of
// the 15 lines that can part two boxes. Near two corners it is a little less than the true distance, never more.
double OwnBody::between(std::size_t a, std::size_t b) {
  const Placed& p = boxes_[a];
  const Placed& q = boxes_[b];
  const Vec& ph = robot_.boxes[a].half;
  const Vec& qh = robot_.boxes[b].half;
  const Vec away = {q.at[0] - p.at[0], q.at[1] - p.at[1], q.at[2] - p.at[2]};
  const double apart = round_[a] + round_[b] + kRoomToWalk;
  if (dot(away, away) >= apart * apart) return kRoomToWalk;
  ++compared_;
  // In the axes of the first box: where the second is, and how it is turned.
  const Vec d = {dot(away, column(p.turned, 0)), dot(away, column(p.turned, 1)), dot(away, column(p.turned, 2))};
  std::array<Vec, 3> r{};
  std::array<Vec, 3> size{};
  for (std::size_t i = 0; i < 3; ++i)
    for (std::size_t k = 0; k < 3; ++k) {
      r.at(i).at(k) = dot(column(p.turned, i), column(q.turned, k));
      size.at(i).at(k) = std::abs(r.at(i).at(k));
    }
  double gap = -std::numeric_limits<double>::infinity();
  for (std::size_t i = 0; i < 3; ++i) gap = std::max(gap, std::abs(d.at(i)) - ph.at(i) - dot(size.at(i), qh));
  for (std::size_t k = 0; k < 3; ++k) {
    const double there = d[0] * r[0].at(k) + d[1] * r[1].at(k) + d[2] * r[2].at(k);
    gap = std::max(gap,
                   std::abs(there) - qh.at(k) - size[0].at(k) * ph[0] - size[1].at(k) * ph[1] - size[2].at(k) * ph[2]);
  }
  if (gap >= kRoomToWalk) return kRoomToWalk;
  for (std::size_t i = 0; i < 3; ++i)
    for (std::size_t k = 0; k < 3; ++k) {
      const double square = 1 - r.at(i).at(k) * r.at(i).at(k);
      if (square < kParallel) continue;
      const std::size_t i1 = (i + 1) % 3;
      const std::size_t i2 = (i + 2) % 3;
      const std::size_t k1 = (k + 1) % 3;
      const std::size_t k2 = (k + 2) % 3;
      const double there = std::abs(d.at(i2) * r.at(i1).at(k) - d.at(i1) * r.at(i2).at(k));
      const double both = ph.at(i1) * size.at(i2).at(k) + ph.at(i2) * size.at(i1).at(k) +
                          qh.at(k1) * size.at(i).at(k2) + qh.at(k2) * size.at(i).at(k1);
      gap = std::max(gap, (there - both) / std::sqrt(square));
    }
  return std::min(gap, kRoomToWalk);
}

const OwnBody::Rooms& OwnBody::rooms(const Angles& angles) {
  if (angles == at_) return rooms_;
  at_ = angles;
  for (std::size_t i = 0; i < links_.size(); ++i) {
    const Link& link = robot_.links[i];
    Placed& placed = links_[i];
    if (!link.joint) {
      placed = {{}, {1, 0, 0, 0, 1, 0, 0, 0, 1}};
      continue;
    }
    const Placed& on = links_[link.on];
    placed.at = moved(on.at, on.turned, link.at);
    placed.turned = times(times(on.turned, link.turned), turn(link.axis, link.factor * angles[*link.joint]));
  }
  for (std::size_t i = 0; i < boxes_.size(); ++i) {
    const Box& box = robot_.boxes[i];
    const Placed& on = links_[box.on];
    boxes_[i] = {moved(on.at, on.turned, box.at), times(on.turned, box.turned)};
  }
  std::ranges::fill(rooms_, kRoomToWalk);
  for (const std::size_t a : arm_)
    for (const std::size_t b : rest_) {
      if (robot_.links[robot_.boxes[a].on].on == robot_.boxes[b].on) continue;  // what it is mounted on
      double& room = rooms_[robot_.boxes[b].part.value_or(0)];
      room = std::min(room, between(a, b));
    }
  return rooms_;
}

// Where the robot is now. When it is nearer than anything allowed here could have brought it, something else did: the
// weight of a limp arm, a person's hand, a stored motion. Then that is where it begins, and what bounds it until it is
// free: an arm that is wedged in may be turned to and fro. Compared with each present place instead, it could creep
// nearer by one rounding after the other.
void OwnBody::begin(const Angles& from) {
  const Rooms& now = rooms(from);
  for (std::size_t part = 0; part < now.size(); ++part) {
    if (now[part] < least_[part] - 2 * kSame)
      least_[part] = now[part];
    else if (now[part] >= kRoomForOrder)
      least_[part] = std::max(least_[part], now[part]);
  }
}

std::optional<std::size_t> OwnBody::too_near(const Angles& angles, double room, double to_legs) {
  const Rooms& now = rooms(angles);
  for (std::size_t part = 0; part < now.size(); ++part)
    if (now[part] < std::min(swings_[part] ? std::max(room, to_legs) : room, least_[part]) - kSame) return part;
  return std::nullopt;
}

std::vector<std::size_t> OwnBody::near(const Angles& angles, double room) {
  const Rooms& now = rooms(angles);
  std::vector<std::size_t> parts;
  for (std::size_t part = 0; part < now.size(); ++part)
    if (now[part] < room) parts.push_back(part);
  return parts;
}

std::optional<std::size_t> OwnBody::hit(const Path& path, double room, int every, double to_legs) {
  if (arm_.empty()) return std::nullopt;
  begin(path.from);
  for (RoundNumber at = every; at < path.length() + every; at += every)
    if (const auto part = too_near(path.at(std::min(at, path.length())), room, to_legs)) return part;
  return std::nullopt;
}

std::optional<std::size_t> OwnBody::hit(const std::vector<Angles>& poses, double room, double to_legs) {
  Path path{poses.front(), {}, 0};
  const Angles* before = &path.from;
  double at = 0;
  for (std::size_t i = 1; i < poses.size(); ++i) {
    double most = 0;
    for (JointIndex j = 0; j < before->size(); ++j) most = std::max(most, std::abs(poses[i][j] - (*before)[j]));
    if (most == 0) continue;
    path.points.push_back({at += std::ceil(most / kStep), poses[i]});
    before = &poses[i];
  }
  return hit(path, room, 1, to_legs);
}

}  // namespace rospider::guard
