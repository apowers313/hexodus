"""An own gait, for all joints: the third way to move the robot.

On the robot this file is /etc/hexodus/gaits/mine/__init__.py, chosen with motion.program = "mine" in the settings.
Try it first in the simulator: python -m hexodus_robot.sim --gait DIR. Started by itself, it runs the test every gait
must pass, for the robot of the settings or for the one named: python own_gait.py rospider.

This one keeps the legs where they are and moves only limb and gripper, so all the test has to say against it is that it
does not walk. The steps are your work, balance included.
"""

import sys
from dataclasses import replace

import numpy as np

from hexodus_robot.motion import (
    JointVector,
    Limb,
    MotionSettings,
    Observation,
    Plan,
    RobotDescription,
    WayPoint,
    Wish,
    check,
)


class Body:
    def __init__(self, robot: RobotDescription, settings: MotionSettings) -> None:
        self.round_seconds = robot.round_seconds
        self.limb = Limb(robot)  # MoveIt, move_joints and the page's limb buttons go on working
        self.phase = 0.0

    def reset(self, now: Observation) -> None:
        self.phase = 0.0

    def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan:
        self.phase = (self.phase + self.round_seconds) % 1.0
        if end_by is not None:  # the guard ends the movement: the wish has no speed and names where the joints rest
            wish = replace(wish, within=self.round_seconds)
        limb = self.limb.plan(now, wish, (0.1, 0.4))  # seconds of the way points that bring everything to rest
        legs = self.legs(now, wish)
        return Plan(
            first=limb.first + legs,
            second=limb.second + legs,
            ending=[WayPoint(point.seconds, point.joints + legs) for point in limb.ending],
            velocity_estimate=(0.0, 0.0, 0.0),  # what the body really does, for the estimate of the way
            done=limb.done,
            gripped=limb.gripped,
        )

    def legs(self, now: Observation, wish: Wish) -> JointVector:
        """What the legs add to where they are, for this phase of a step."""
        return np.zeros(len(now.commanded))


if __name__ == "__main__":
    check(Body, sys.argv[1] if len(sys.argv) > 1 else None)
    print("This gait may move a robot.")
