// Keeps the arm out of the robot's own legs, body and sensors, whoever orders a movement (10.5). The shapes are the
// boxes that robot.json has from robot.urdf. Nothing is made to move here: an order or a plan is allowed or refused.
#pragma once

#include <array>
#include <cstdint>
#include <optional>
#include <vector>

#include "core/robot.hpp"

namespace rospider::guard {

struct Path;

// Meters that must stay free. A plan may come nearer than an order, so that what was allowed does not end in a stop
// because of rounding, or because the way was looked at in other steps.
constexpr double kRoomForOrder = 0.005;
constexpr double kRoomForPlan = 0.002;
// To the legs, before a walk: a step brings one up to 24 mm nearer than it stands (60 walks of our gait, calculated).
constexpr double kRoomToWalk = 0.025;

class OwnBody {
 public:
  explicit OwnBody(const Robot& robot);

  // Follows the path in steps of `every` rounds. What the arm would come too near to: an index of Robot::parts; nothing
  // when all is well. An arm that is too near already may go anywhere but nearer, so there is always a way out.
  std::optional<std::size_t> hit(const Path& path, double room, int every = 1, double to_legs = 0);
  // The same on the straight lines between these poses, whatever time they take. `to_legs`: what must stay free there.
  std::optional<std::size_t> hit(const std::vector<Angles>& poses, double room, double to_legs = 0);

  // Every part that is nearer than `room`, at most kRoomToWalk, to the arm of a robot that stands so.
  std::vector<std::size_t> near(const Angles& angles, double room);
  bool swings(std::size_t part) const { return swings_[part]; }  // joints move it against the body, as they do a leg

  std::int64_t compared() const { return compared_; }  // pairs of boxes since the start: what all this costs

 private:
  struct Placed {
    std::array<double, 3> at{};
    std::array<double, 9> turned{};  // its axes are the columns
  };
  using Rooms = std::vector<double>;  // for each part; kRoomToWalk where there is more

  const Rooms& rooms(const Angles& angles);
  void begin(const Angles& from);
  std::optional<std::size_t> too_near(const Angles& angles, double room, double to_legs);
  double between(std::size_t a, std::size_t b);

  const Robot& robot_;
  std::vector<std::size_t> arm_, rest_;  // boxes, by their number in Robot::boxes
  std::vector<bool> swings_;             // for each part
  std::vector<double> round_;            // meters from the middle of each box to its corners
  std::vector<Placed> links_, boxes_;    // at the angles looked at last
  Angles at_;
  Rooms rooms_;
  Rooms least_;  // what is demanded of each part: all, or what it had when something else had brought it nearer
  std::int64_t compared_ = 0;
};

}  // namespace rospider::guard
