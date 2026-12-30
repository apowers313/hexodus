// How the robot lies down: the stored list, and before it steps that bring the feet to where that list has them.
// A walk leaves them up to 6 cm away. Dragged over the floor under load, two could catch, carry the whole robot and
// hold a knee back.
#pragma once

#include <vector>

#include "core/robot.hpp"

namespace rospider::guard {

// `from`: the present targets. `weak`: joints whose servos cannot be counted on; their legs neither step nor carry.
// A robot whose file describes no legs gets the stored list alone.
std::vector<Step> way_down(const Robot& robot, const Angles& from, const JointSet& weak);

}  // namespace rospider::guard
