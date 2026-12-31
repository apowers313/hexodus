"""The guard's checks of a plan (section 10.5), for gaits that look before they send, and for tests.

All but one: whether the arm would hit the robot itself is known to the guard alone."""

from collections.abc import Sequence
from typing import NamedTuple

import numpy as np

from rospider_os.motion.geometry import Array
from rospider_os.motion.interface import JointVector
from rospider_os.robotfile import RobotDescription

DECIMALS = 4
ROUNDING = 1e-6  # radians
STEP_ROUNDING = 5e-4  # radians in one step: half of what the guard lets through


class Broken(NamedTuple):
    check: str  # a key of errors.PLAN_CHECKS
    joint: str = ""


class Rules:
    def __init__(self, robot: RobotDescription) -> None:
        self._names, self._robot = list(robot.joints), robot
        self._low, self._high = np.array([joint.limits for joint in robot.joints.values()]).T
        one = 10.0**DECIMALS
        self._least, self._greatest = np.ceil(self._low * one) / one, np.floor(self._high * one) / one
        self._grips = np.array([joint.opening is not None for joint in robot.joints.values()])
        self._speed = np.array([joint.speed for joint in robot.joints.values()])
        pairs = robot.pair_limits
        self._pairs = np.zeros((len(pairs), len(self._names)))
        for i, pair in enumerate(pairs):
            for joint, factor in zip(pair.joints, pair.factors, strict=True):
                self._pairs[i, self._names.index(joint)] += factor
        self._most = np.array([pair.max for pair in pairs])

    def rounded(self, joints: JointVector, commanded: JointVector) -> JointVector:
        """As it goes to the guard: four decimals keep a plan within the longest line, and stay inside the limits."""
        return np.clip(np.round(joints, DECIMALS), *self._allowed(commanded, self._least, self._greatest))

    def _allowed(self, commanded: JointVector, low: JointVector, high: JointVector) -> tuple[JointVector, JointVector]:
        """A gripper found beyond its limits comes back from where it is, as the guard allows it."""
        out = self._grips & np.isfinite(commanded)
        return np.where(out, np.fmin(low, commanded), low), np.where(out, np.fmax(high, commanded), high)

    def broken(self, commanded: JointVector, rows: Array, ending: Sequence[float]) -> Broken | None:
        """rows: first, second, then one row for each way point at the seconds in `ending`. None: all is well.

        The ending may begin after the first target (Stop) or after the second (a late plan), so both must fit.
        """
        dt = self._robot.round_seconds
        if not np.isfinite(rows).all():
            return Broken("malformed", self._worst(np.where(np.isfinite(rows), 0.0, 1.0)))
        low, high = self._allowed(commanded, self._low, self._high)
        outside = np.maximum(low - rows, rows - high)
        if outside.max() > ROUNDING:
            return Broken("limits", self._worst(outside))
        if len(self._most):
            over = rows @ self._pairs.T - self._most
            if over.max() > ROUNDING:
                return Broken("pair_limit", self._robot.pair_limits[int(over.max(0).argmax())].joints[0])
        times = np.array([0.0, *ending])
        if len(ending) < 2 or (times[1:] <= times[:-1]).any() or times[-1] > self._robot.max_ending + ROUNDING:
            return Broken("too_long")
        starts = np.concatenate([commanded[None], rows[:-1], rows[:1]])
        ends = np.concatenate([rows, rows[2:3]])
        seconds = np.array([dt, dt, *np.diff(times), times[1]])
        too_fast = np.abs(ends - starts) - self._speed * seconds[:, None]
        if too_fast.max() > STEP_ROUNDING:
            return Broken("speed", self._worst(too_fast))
        return None

    def _worst(self, wrong: Array) -> str:
        return self._names[int(wrong.max(0).argmax())]
