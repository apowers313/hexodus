// How the robot lies down: the stored list, and before it steps that bring the feet to where that list has them.
// A walk leaves them up to 6 cm away. Dragged over the floor under load, two could catch, carry the whole robot and
// hold a knee back.
#pragma once

#include <array>
#include <vector>

#include "core/robot.hpp"

namespace rospider::guard {

using Place = std::array<double, 3>;  // of a foot in the body; the formulas stand in 11.2
Place foot(const Leg& leg, const Angles& angles);
// Turns the leg so that its foot is there, knee up. False, and nothing changed: that would break a limit.
bool reach(const Robot& robot, const Leg& leg, const Place& place, Angles& angles);

// `from`: the present targets. `weak`: joints whose servos cannot be counted on; their legs neither step nor carry.
// A robot whose file describes no legs gets the stored list alone.
std::vector<Step> way_down(const Robot& robot, const Angles& from, const JointSet& weak);

// Whether all feet of a robot that stands so are on one plane: a hand that turns a leg may leave its foot in the air.
bool stands_flat(const Robot& robot, const Angles& angles);
// Brings each foot to where standing up puts it, one after the other.
std::vector<Step> feet_home(const Robot& robot, const Angles& from, const JointSet& weak);

}  // namespace rospider::guard
