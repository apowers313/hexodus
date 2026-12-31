# 21. A calibration is optional

Status: accepted, 2026-12-30. It takes away a rule of the architecture. Records 0013 and 0016 stay as they are.

## Situation

The robot moved only after its owner had turned all 24 joints by hand on a stand, or had said that it stands on one. The maker asks for nothing like it, and a stand that is high and firm enough is hard to find. A general user should not have to do this.

## Decision

Without a calibration the robot stands, walks and lies down. Joint ranges are those of the robot file, zero points those that the servos' own stored corrections give, and the tilt sensor is used as it comes. The page offers a calibration for repairs and never calls it missing. An existing one still counts, and only makes ranges tighter. A damaged one still keeps the robot from moving; since 2026-12-31 it counts as none ([record 24](0024-the-power-switch-is-the-way-off.md)).

## Rejected

| Alternative | Why not |
|---|---|
| Keep the question whether the robot is on a stand | Whoever wants to walk says yes, wherever the robot is |
| A warning until it is calibrated | It would stand on nearly every robot, and teach people to overlook warnings |
| Refuse to move after a servo was replaced | The old values can shift the joint by 0.02 rad at most, and a robot without a calibration would not notice the new servo either |

## Consequences

A servo mounted wrongly on its axis is no longer caught before the first movement. The first start asks people to look for it, on a stand. The ranges in the robot file must hold for every robot, so that file says what was seen on one and what was not.

## Look at it again when

The robot can check its joints by itself on the floor (it can since record 0023, and found that it cannot measure a zero point well enough to store it), or a robot is found whose joints end inside the built-in ranges.
