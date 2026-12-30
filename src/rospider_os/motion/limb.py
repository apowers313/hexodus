"""Limb and gripper: straight lines to the wished angles, and a gripper that holds what it closes on."""

from collections.abc import Sequence

import numpy as np

from rospider_os.motion.interface import JointVector, Observation, Plan, WayPoint, Wish
from rospider_os.robotfile import Joint, RobotDescription

BELOW_TOP_SPEED = 0.98  # so that rounding never makes a step too fast
SAME = 1e-4  # radians: what rounding on the way to the guard may change
STILL = 0.015  # radians: about the dead zone of a bus servo. Less than that between two readings is standing still
STILL_FOR = 0.12  # seconds: longer than a servo needs before it starts to move
LEAD = 0.15  # radians a closing gripper may be ahead of its last reading
CLOSING_SPEED = (
    1.0  # rad/s at most. Faster, a gripper halted by a thing is so far behind that the guard calls it blocked
)


class Limb:
    """Used by our gait and free for others. One object for the time from one reset to the next."""

    def __init__(self, robot: RobotDescription) -> None:
        self._robot = robot
        names = list(robot.joints)
        self._groups: list[list[int]] = [  # each group arrives together, so that a slow gripper does not delay the limb
            [i for i, name in enumerate(names) if robot.joints[name].group == group]
            for group in dict.fromkeys(joint.group for joint in robot.joints.values())
            if group != "legs"
        ]
        self._names = names
        self._low, self._high = np.array([joint.limits for joint in robot.joints.values()]).T
        self._speed = np.array([joint.speed for joint in robot.joints.values()]) * BELOW_TOP_SPEED
        self._asked: tuple[object, ...] = ()
        self._due = 0.0
        self._grips = {
            names.index(name): _Grip(joint, joint.opening) for name, joint in robot.joints.items() if joint.opening
        }

    def plan(self, now: Observation, wish: Wish, ending: Sequence[float]) -> Plan:
        """Way points at exactly these seconds; leg joints: held where they are."""
        asked = (tuple(wish.joints.items()), wish.within)
        if asked != self._asked:  # the same wish sent again does not start its time again
            self._asked, self._due = asked, now.t + wish.within
        dt = self._robot.round_seconds
        start = np.where(np.isnan(now.commanded), now.measured, now.commanded)
        target = start.copy()
        for i, name in enumerate(self._names):
            if name in wish.joints and self._robot.joints[name].group != "legs":
                target[i] = wish.joints[name]
        target = np.clip(target, self._low, self._high)
        farthest, speed = target.copy(), self._speed.copy()
        for i, grip in self._grips.items():
            target[i], farthest[i] = grip.target(target[i], start[i], now.measured[i], now.taken[i])
            if grip.closes(start[i], target[i]):
                speed[i] = min(speed[i], CLOSING_SPEED)
        first = self._toward(start, target, farthest, speed, self._due - now.t)
        second = self._toward(first, target, farthest, speed, self._due - now.t - dt)
        return Plan(
            first=first,
            second=second,
            ending=[WayPoint(seconds, second.copy()) for seconds in ending],
            velocity_estimate=(0.0, 0.0, 0.0),
            done=bool(np.abs(start - target).max() < SAME),
            gripped=any(grip.holds for grip in self._grips.values()),
        )

    def _toward(
        self, start: JointVector, target: JointVector, farthest: JointVector, speed: JointVector, left: float
    ) -> JointVector:
        """One round further on the straight line that arrives after `left` seconds, or as soon as the joints can."""
        dt, reached = self._robot.round_seconds, start.copy()
        for group in self._groups:
            way = target[group] - start[group]
            seconds = max(left, float((np.abs(way) / speed[group]).max()))
            reached[group] = start[group] + way * (dt / seconds) if seconds > dt else target[group]
        for i, grip in self._grips.items():
            reached[i] = grip.not_past(farthest[i], reached[i], start[i])
        return reached


class _Grip:
    """One gripper. Closing on something, it stops following; then its target becomes the measured angle and a squeeze.

    Without that the target would run on to `closed`, and the guard would call the joint blocked (10.4).
    """

    def __init__(self, joint: Joint, opening: tuple[float, float]) -> None:
        closed, opened = opening
        self._closing = 1.0 if closed > opened else -1.0
        self._squeeze = joint.squeeze
        self._hold: float | None = None
        self._since: tuple[float, float] | None = None  # when and where it last moved, while it was behind its target
        self._read = float("nan")
        self.holds = False

    def target(self, asked: float, commanded: float, measured: float, taken: float) -> tuple[float, float]:
        """Where to go, and how far for now. `asked` is what the wish says."""
        known = not (np.isnan(measured) or np.isnan(taken))
        if known and taken != self._read:
            self._read = taken
            self._look((commanded - measured) * self._closing, measured, taken)
        if self._hold is not None and (asked - self._hold) * self._closing < -1e-6:
            self._hold, self._since, self.holds = None, None, False  # asked to open
        if self._hold is None and self.holds:
            squeezed = measured + self._closing * self._squeeze
            self._hold = min(squeezed, asked, key=lambda angle: angle * self._closing)
        if self._hold is not None:
            return self._hold, self._hold
        return asked, measured + self._closing * LEAD if known else asked

    def closes(self, start: float, target: float) -> bool:
        return (target - start) * self._closing > 0

    def _look(self, behind: float, measured: float, taken: float) -> None:
        """A new reading. Its distance to the target counts only on the closing side."""
        if behind < self._squeeze / 2:
            self._since, self.holds = None, False
        elif self._since is None or abs(measured - self._since[1]) > STILL:
            self._since = (taken, measured)
        elif taken - self._since[0] >= STILL_FOR:
            self.holds = True

    def not_past(self, farthest: float, reached: float, start: float) -> float:
        """Closing waits for the servo; it never turns back for it."""
        if (reached - start) * self._closing <= 0 or (reached - farthest) * self._closing <= 0:
            return reached
        return max(start, farthest, key=lambda angle: angle * self._closing)
