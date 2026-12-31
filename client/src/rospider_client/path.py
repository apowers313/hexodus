"""Stepping through a timed path of joints. It needs no connection, so the ROS bridge uses it as well.

Whoever plays a path sends, 10 to 30 times a second, the point that lies `within` ahead (record 0019):

    path = JointPath([(1.0, {"limb_yaw": 0.4}), (2.0, {"limb_yaw": 0.0})], start, joints)
    wish = path.at(seconds_since_start + WITHIN)
"""

import math
from collections.abc import Mapping, Sequence
from typing import Protocol

import numpy as np

from rospider_client.errors import OutOfLimits, Refused

WITHIN = 0.1  # seconds: the default of a wish


class JointLimits(Protocol):
    """Joint of this package, and that of rospider_os.robotfile."""

    @property
    def limits(self) -> tuple[float, float]: ...
    @property
    def speed(self) -> float: ...
    @property
    def direct(self) -> bool: ...


def check_joints(targets: Mapping[str, float], joints: Mapping[str, JointLimits]) -> None:
    """Raises Refused for a joint programs may not move, and OutOfLimits for a target outside its range."""
    for name, target in targets.items():
        joint = joints.get(name)
        if joint is None:
            raise Refused(f"This robot has no joint {name}. It has: {', '.join(joints)}.", "not_supported")
        if not joint.direct:
            raise Refused(
                f"{name} is moved by the gait only. To move legs yourself, write a gait: a class Body for "
                "rospider_os.motion, tried with python -m rospider_os.sim --gait DIR.",
                "not_supported",
            )
        if not math.isfinite(target):
            raise ValueError(f"The target of {name} is not a number")
        low, high = joint.limits
        if not low <= target <= high:
            message = f"{name} cannot go to {target:g} rad; {low:g} to {high:g} is allowed."
            raise OutOfLimits(message, name, joint.limits)


def shortest(targets: Mapping[str, float], start: Mapping[str, float], joints: Mapping[str, JointLimits]) -> float:
    """Seconds the slowest of these joints needs from `start`."""
    return max((abs(target - start[name]) / joints[name].speed for name, target in targets.items()), default=0.0)


class JointPath:
    """Straight lines between points. Checked as a whole when it is made, so a bad path never starts.

    points: seconds from the start and targets. A joint need not stand in every point.
    start:  where the joints are commanded to be now.
    """

    seconds: float

    def __init__(
        self,
        points: Sequence[tuple[float, Mapping[str, float]]],
        start: Mapping[str, float],
        joints: Mapping[str, JointLimits],
    ) -> None:
        times = [seconds for seconds, _ in points]
        if not all(map(math.isfinite, times)) or any(b <= a for a, b in zip([-1e-9, *times], times, strict=False)):
            raise ValueError("The times of a path must be 0 or more, each later than the one before")
        self.seconds = times[-1] if times else 0.0
        self._tracks: dict[str, tuple[list[float], list[float]]] = {}
        for seconds, targets in points:
            check_joints(targets, joints)
            for name, target in targets.items():
                low, high = joints[name].limits  # one pushed beyond them is brought inside before it follows the path
                at, angles = self._tracks.setdefault(name, ([0.0], [min(max(start[name], low), high)]))
                # A point at 0 says where the sender believes the joint to be. That may be a little off.
                speed, step = joints[name].speed, abs(target - angles[-1]) / ((seconds - at[-1]) or WITHIN)
                if not step <= speed * (1 + 1e-6) + 1e-9:
                    message = f"{name} would have to turn at {step:.3g} rad/s to be there at {seconds:g} s; "
                    raise OutOfLimits(message + f"{speed:g} is the most.", name, (-speed, speed))
                if seconds == 0:
                    angles[0] = float(target)
                else:
                    at.append(float(seconds))
                    angles.append(float(target))

    def at(self, seconds: float) -> dict[str, float]:
        """The targets at that time; before the start the first, after the end the last."""
        return {name: float(np.interp(seconds, at, angles)) for name, (at, angles) in self._tracks.items()}
