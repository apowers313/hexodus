"""Watches every target that reaches the simulated servos, and remembers what must never happen (section 17).

It knows the robot file, the limits in force and what the servos did. It does not know why the guard sent something,
unless a witness on watch.sock tells it what state the guard is in.
"""

from collections.abc import Sequence
from typing import NamedTuple

from rospider_os.robotfile import RobotFile
from rospider_os.settings import Joined
from rospider_os.sim.body import COUNT, Servos

FRESH = 2.0  # seconds: how old a reading may be when a limp servo is told to hold
LONGEST = 0.1  # seconds of motion that one target may ask for (rule 4 of section 3)
HALF_COUNT = COUNT * 0.51  # rounding to whole counts
MOVING = {"ready", "moving", "settling", "lying_down"}  # only in these does the guard send targets
TALK = 0.5  # seconds between a target and the state that explains it


class Violation(NamedTuple):
    time: float  # on the robot's clock
    text: str


class Judge:
    def __init__(self, robot: RobotFile, servos: Servos, joined: Joined | None = None) -> None:
        self._servos = servos
        self._joints = robot.joint
        self._limits = [joined.joint[j.name].limits if joined else j.limits for j in robot.joint]
        names = servos.names
        self._pairs = [
            (names.index(p.joints[0]), names.index(p.joints[1]), p.factors, p.max, p.joints) for p in robot.pair_limit
        ]
        self._round = robot.round_seconds
        self.targets: list[float | None] = [None] * len(names)  # None: limp
        self._read: list[float | None] = [None] * len(names)  # when its position was last answered, since it is limp
        self._active = float("-inf")  # when the guard last was in a state that sends targets
        self._unexplained: list[tuple[float, str]] = []
        self.violations: list[Violation] = []

    def wrong(self, t: float, text: str) -> None:
        self.violations.append(Violation(t, text))

    def read(self, t: float, i: int) -> None:
        self._read[i] = t

    def limp(self, i: int) -> None:
        self.targets[i], self._read[i] = None, None

    def all_limp(self) -> None:
        for i in range(len(self.targets)):
            self.limp(i)

    def move(self, t: float, wanted: Sequence[tuple[int, int]], seconds: float) -> None:
        """(servo number, counts) of one packet, before the servos get them."""
        for number, counts in wanted:
            i = self._servos.index.get(number)
            if i is None:
                self.wrong(t, f"target for servo {number}, which this robot does not have")
                continue
            self._check(t, i, self._servos.angle_of(i, counts), seconds)
        for a, b, (fa, fb), most, names in self._pairs:
            if not {self._servos.number[a], self._servos.number[b]} & {number for number, _ in wanted}:
                continue
            total = fa * self._place(a) + fb * self._place(b)
            if total > most + (abs(fa) + abs(fb)) * HALF_COUNT:
                self.wrong(t, f"{names[0]} and {names[1]} together break their pair limit: {total:.3f} > {most}")

    def _place(self, i: int) -> float:
        target = self.targets[i]
        return float(self._servos.angle[i]) if target is None else target

    def _check(self, t: float, i: int, angle: float, seconds: float) -> None:
        joint, (low, high) = self._joints[i], self._limits[i]
        if not low - HALF_COUNT <= angle <= high + HALF_COUNT:
            self.wrong(t, f"{joint.name}: target {angle:.3f} is outside {low} to {high}")
        before, here = self.targets[i], float(self._servos.angle[i])
        if before is None:
            self.wake(t, i)
        # One step at the joint's speed from the last target, or a target where the joint is.
        step = joint.speed * min(max(seconds, self._round), LONGEST) + 2 * HALF_COUNT
        near = abs(angle - here) <= joint.keep_within + 3 * COUNT
        if not near and (before is None or abs(angle - before) > step):
            origin = "where the limp joint is" if before is None else "the last target"
            jump = abs(angle - (here if before is None else before))
            self.wrong(t, f"{joint.name}: target {angle:.3f} is {jump:.3f} rad from {origin}")
        self.targets[i] = angle

    def wake(self, t: float, i: int) -> None:
        """A limp servo is told to hold."""
        name, read = self._joints[i].name, self._read[i]
        if read is None or t - read > FRESH:
            self.wrong(t, f"{name} was limp and got a target, but nobody had asked where it is")
        self._unexplained.append((t, name))

    def guard_is(self, t: float, status: str) -> None:
        """The witness: the state of the guard at time t. An event `armed` counts as `ready`."""
        if status in MOVING:
            self._active = max(self._active, t)
        for woken, name in self._unexplained:
            if self._active < woken - TALK and t > woken + TALK:
                self.wrong(woken, f"{name} should be limp and got a target; the guard was {status}")
        self._unexplained = [w for w in self._unexplained if self._active < w[0] - TALK and t <= w[0] + TALK]
