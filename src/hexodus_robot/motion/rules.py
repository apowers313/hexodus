"""The guard's checks of a plan (section 10.5), for gaits that look before they send, and for tests.

All but one: whether the arm would hit the robot itself is known to the guard alone."""

import math
from collections.abc import Sequence
from typing import NamedTuple

import numpy as np

from hexodus_robot.motion.geometry import Array
from hexodus_robot.motion.interface import JointVector, Observation, Wish
from hexodus_robot.robotfile import RobotDescription

DECIMALS = 4
ROUNDING = 1e-6  # radians
STEP_ROUNDING = 5e-4  # radians in one step: half of what the guard lets through
TOUCH_SPEED = math.radians(10)  # rad/s, past the limits and outward
TOUCH_AHEAD = math.radians(8)  # that a touched joint may be led ahead of its last reading
SAME = 2e-4  # radians: what four decimals may add to these two


class Broken(NamedTuple):
    check: str  # a key of errors.PLAN_CHECKS
    joint: str = ""


class Touch(NamedTuple):
    """A joint that the present wish lets pass its limits, and where it was read last. nan: not known."""

    joint: str
    read: float


class Rules:
    def __init__(self, robot: RobotDescription) -> None:
        self._names, self._robot = list(robot.joints), robot
        self._low, self._high = np.array([joint.limits for joint in robot.joints.values()]).T
        one = 10.0**DECIMALS
        self._least, self._greatest = np.ceil(self._low * one) / one, np.floor(self._high * one) / one
        self._speed = np.array([joint.speed for joint in robot.joints.values()])
        pairs = robot.pair_limits
        self._pairs = np.zeros((len(pairs), len(self._names)))
        for i, pair in enumerate(pairs):
            for joint, factor in zip(pair.joints, pair.factors, strict=True):
                self._pairs[i, self._names.index(joint)] += factor
        self._most = np.array([pair.max for pair in pairs])

    def touched(self, now: Observation, wish: Wish) -> Touch | None:
        return Touch(wish.touch, float(now.measured[self._names.index(wish.touch)])) if wish.touch else None

    def rounded(self, joints: JointVector, commanded: JointVector, touch: Touch | None = None) -> JointVector:
        """As it goes to the guard: four decimals keep a plan within the longest line, and stay inside the limits."""
        return np.clip(np.round(joints, DECIMALS), *self._allowed(commanded, self._least, self._greatest, touch))

    def _allowed(
        self, commanded: JointVector, low: JointVector, high: JointVector, touch: Touch | None
    ) -> tuple[JointVector, JointVector]:
        """A joint beyond its limits comes back from where it is; the one that is touched may go on. As the guard."""
        low, high = np.fmin(low, commanded), np.fmax(high, commanded)
        if touch:
            i, (least, most) = self._names.index(touch.joint), self._robot.touch[touch.joint]
            low[i], high[i] = min(low[i], least), max(high[i], most)
        return low, high

    def broken(
        self, commanded: JointVector, rows: Array, ending: Sequence[float], touch: Touch | None = None
    ) -> Broken | None:
        """rows: first, second, then one row for each way point at the seconds in `ending`. None: all is well.

        The ending may begin after the first target (Stop) or after the second (a late plan), so both must fit.
        """
        dt = self._robot.round_seconds
        if not np.isfinite(rows).all():
            return Broken("malformed", self._worst(np.where(np.isfinite(rows), 0.0, 1.0)))
        low, high = self._allowed(commanded, self._low, self._high, touch)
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
        if not touch:
            return None
        outward = (self._beyond(ends) - self._beyond(starts))[:, self._names.index(touch.joint)]
        if (outward > TOUCH_SPEED * seconds + SAME).any():
            return Broken("speed", touch.joint)
        return self._too_far_ahead(commanded, rows, touch)

    def _beyond(self, rows: Array) -> Array:
        """How far past its limits each joint is."""
        return np.maximum(0.0, np.maximum(self._low - rows, rows - self._high))

    def _too_far_ahead(self, commanded: JointVector, rows: Array, touch: Touch) -> Broken | None:
        """It may come back from there. And its ending leads it no farther out."""
        i, fault = self._names.index(touch.joint), Broken("too_far_ahead", touch.joint)
        side = self.side(i, float(rows[:2, i].mean()))
        ahead, farther = side * (rows[:2, i] - touch.read), side * (rows[:2, i] - commanded[i])
        beyond = self._beyond(rows)[:, i]
        if math.isnan(touch.read) or ((ahead > TOUCH_AHEAD) & (farther > -SAME)).any():
            return fault
        return fault if beyond[2:].max() > beyond[0] + SAME else None

    def side(self, joint: int, angle: float) -> float:
        """Which way is outward for a joint at this angle: 1 or -1."""
        return math.copysign(1.0, angle - (self._low[joint] + self._high[joint]) / 2)

    def _worst(self, wrong: Array) -> str:
        return self._names[int(wrong.max(0).argmax())]
