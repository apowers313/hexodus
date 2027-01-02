"""Limb and gripper: straight lines to the wished angles, and a gripper that holds what it closes on."""

from collections.abc import Sequence

import numpy as np

from hexodus_robot.motion.interface import JointVector, Observation, Plan, WayPoint, Wish
from hexodus_robot.robotfile import Joint, RobotDescription

BELOW_TOP_SPEED = 0.98  # so that rounding never makes a step too fast
SAME = 1e-4  # radians: what rounding on the way to the guard may change
STILL = 0.015  # radians: about the dead zone of a bus servo. Less than that between two readings is standing still
STILL_FOR = 0.12  # seconds: longer than a servo needs before it starts to move
LEAD = 0.15  # radians a closing gripper may be ahead of its last reading
NOISE = 0.01  # radians: a reading that differs by less changes no target
PACE = 0.35  # rad/s, 20 degrees: gentle for every joint. The self-check turns them as fast
SPEEDS_UP = 0.3  # seconds until a limb that catches up has this pace
CLOSING_SPEED = (
    1.0  # rad/s at most. Faster, a gripper halted by a thing is so far behind that the guard calls it blocked
)


class Limb:
    """Used by our gait and free for others. One object for the time from one reset to the next."""

    def __init__(self, robot: RobotDescription) -> None:
        self._robot = robot
        names = list(robot.joints)
        self._groups = [  # each group arrives together, so that a slow gripper does not delay the limb
            np.array([i for i, name in enumerate(names) if robot.joints[name].group == group])
            for group in dict.fromkeys(joint.group for joint in robot.joints.values())
            if group != "legs"
        ]
        self._numbers = {name: i for i, name in enumerate(names) if robot.joints[name].group != "legs"}
        self._low, self._high = np.array([joint.limits for joint in robot.joints.values()]).T
        self._speed = np.array([joint.speed for joint in robot.joints.values()]) * BELOW_TOP_SPEED
        self._asked: tuple[object, ...] = ()
        self._due = 0.0
        self._behind = np.zeros(len(names))  # the wished angles, when it may move again, from where it was held
        self._pace = 0.0
        self._grips = {
            names.index(name): _Grip(joint, joint.opening) for name, joint in robot.joints.items() if joint.opening
        }

    def at_once(self) -> None:
        """No catching up: the coming plans end a movement."""
        self._behind[:] = 0.0

    def plan(self, now: Observation, wish: Wish, ending: Sequence[float], *, held: bool = False) -> Plan:
        """Way points at exactly these seconds; leg joints: held where they are.

        They stay at the second target, but for a gripper on its way: it goes back to where it only squeezes, in case
        it has met something that no reading shows yet.

        held: all but the grippers stay where they are, whatever is wished. What they missed they catch up with PACE,
        beside the movement that is wished meanwhile, and once: then wishes count as before, also fast ones.
        """
        asked = (tuple(wish.joints.items()), wish.within)
        if asked != self._asked:  # the same wish sent again does not start its time again
            self._asked, self._due = asked, now.t + wish.within
        dt = self._robot.round_seconds
        start = np.where(np.isnan(now.commanded), now.measured, now.commanded)
        target = start.copy()
        for name, angle in wish.joints.items():
            if name in self._numbers:
                target[self._numbers[name]] = angle
        target = np.clip(target, self._low, self._high)
        if held:
            self._behind, self._pace, self._asked = target - start, 0.0, ()
            self._behind[list(self._grips)] = 0.0
        elif left := float(np.abs(self._behind).max()):
            self._pace = min(PACE, self._pace + PACE * dt / SPEEDS_UP)
            self._behind *= max(0.0, 1 - self._pace * dt / left)
        target = np.clip(target - self._behind, self._low, self._high)
        farthest, rest, speed = target.copy(), dict[int, float](), self._speed.copy()
        for i, grip in self._grips.items():
            target[i], farthest[i], rest[i] = grip.target(target[i], start[i], now.measured[i], now.taken[i])
            if grip.closes(start[i], target[i]):
                speed[i] = min(speed[i], CLOSING_SPEED)
        first = self._toward(start, target, farthest, speed, self._due - now.t)
        second = self._toward(first, target, farthest, speed, self._due - now.t - dt)
        rows = np.repeat(second[None], len(ending), 0)
        for i, grip in self._grips.items():
            back = self._speed[i] * np.array(ending)
            rows[:, i] += np.clip(grip.eased(second[i], rest[i]) - second[i], -back, back)
        return Plan(
            first=first,
            second=second,
            ending=[WayPoint(seconds, row) for seconds, row in zip(ending, rows, strict=True)],
            velocity_estimate=(0.0, 0.0, 0.0),
            done=bool(
                max(np.abs(start - target).max(), np.abs(rows - target).max(), np.abs(self._behind).max()) < SAME
            ),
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

    An order is over when the gripper is there, or has held something for a moment. After that it closes no further,
    also when the thing slips out: every wish names the angle asked for last, so a walk would close it. Only another
    angle is a new order.
    """

    def __init__(self, joint: Joint, opening: tuple[float, float]) -> None:
        closed, opened = opening
        self._closing = 1.0 if closed > opened else -1.0
        self._squeeze = joint.squeeze
        self._hold: float | None = None
        self._since: tuple[float, float] | None = None  # when and where it last moved, while it was behind its target
        self._read = float("nan")
        self.holds = False
        self._asked = float("nan")
        self._over = False

    def target(self, asked: float, commanded: float, measured: float, taken: float) -> tuple[float, float, float]:
        """Where to go, how far for now, and how far if this movement ends here. `asked` is what the wish says."""
        if asked != self._asked:
            self._asked, self._over = asked, False
        if self._over:
            asked = commanded
        known = not (np.isnan(measured) or np.isnan(taken))
        if known and taken != self._read:
            self._read = taken
            self._look((commanded - measured) * self._closing, measured, taken)
        if self._hold is not None and (asked - self._hold) * self._closing < -SAME:
            self._let_go()  # asked to open
        squeezed = measured + self._closing * self._squeeze
        if self._hold is None and self.holds:
            self._hold = self._less(squeezed, asked)
        self._over = self._over or self._rests(asked, commanded, measured, taken)
        if self._hold is not None:
            return self._hold, self._hold, self._hold
        if not known:
            return asked, asked, asked
        return asked, measured + self._closing * LEAD, squeezed

    def _rests(self, asked: float, commanded: float, measured: float, taken: float) -> bool:
        if self._hold is not None:  # a soft thing or a slow servo may give way at first
            held = self._since is not None and taken - self._since[0] >= 2 * STILL_FOR
            return held and abs(commanded - self._hold) < SAME
        behind = (commanded - measured) * self._closing  # nan: not known
        return abs(commanded - asked) < SAME and not behind >= self._squeeze / 2

    def eased(self, target: float, rest: float) -> float:
        """The target that is safe to stay at, although nobody looks at the gripper any more."""
        return rest if (target - rest) * self._closing > NOISE else target

    def _less(self, a: float, b: float) -> float:
        return min(a, b, key=lambda angle: angle * self._closing)

    def _let_go(self) -> None:
        self._hold, self._since, self.holds = None, None, False

    def closes(self, start: float, target: float) -> bool:
        return (target - start) * self._closing > 0

    def _look(self, behind: float, measured: float, taken: float) -> None:
        """A new reading. Its distance to the target counts only on the closing side."""
        if self._hold is not None:
            if behind < self._squeeze / 3:  # nothing resists any more: it slipped out, or it is soft. Close further
                self._let_go()
        elif behind < self._squeeze / 2:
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
