"""Watches every target that reaches the simulated servos, and remembers what must never happen (section 17).

It knows the robot file, the limits in force and what the servos did. It does not know why the guard sent something,
unless a witness on watch.sock tells it what state the guard is in.
"""

import math
from collections.abc import Sequence
from typing import NamedTuple

from hexodus_robot.robotfile import RobotFile
from hexodus_robot.robotfile.description import PAST_END
from hexodus_robot.settings import Joined
from hexodus_robot.sim.body import COUNT, Servos

FRESH = 2.0  # seconds: how old a reading may be when a limp servo is told to hold
LONGEST = 0.1  # seconds of motion that one target may ask for, and that targets may run ahead (rule 4 of section 3)
HALF_COUNT = COUNT * 0.51  # rounding to whole counts
ROUNDING = 0.002  # radians that a step may be longer, because plans carry rounded numbers (section 11.4)
MOVING = {"armed", "ready", "moving", "settling", "lying_down"}  # only in these does the guard send targets
TOUCH_SPEED, TOUCH_AHEAD = math.radians(10), math.radians(8)  # rad/s, radians: past the limits, toward its metal
TALK = 0.5  # seconds between a target and the state that explains it
SUPPLY_TOLD = 3.0  # seconds after which the guard must know that the servo supply is off (Q10)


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
        never = float("-inf")
        self.targets: list[float | None] = [None] * len(names)  # None: limp
        self._read: list[float | None] = [None] * len(names)  # when its position was last answered, since it is limp
        self._limp_since = [never] * len(names)
        self._ahead = [LONGEST * j.speed for j in robot.joint]  # radians that the next targets may be ahead of time
        self._ahead_at = [never] * len(names)
        self._status = ""  # of the guard, as the witness heard it last
        self._active = never  # when the guard last was in a state that sends targets
        self._woke = never  # when it last armed, or began something else that makes limp servos hold
        self._unexplained: list[tuple[float, str, float]] = []  # time, joint, limp since when
        self._outside: list[tuple[float, str, str]] = []  # time, joint, and what is wrong unless a wish names the joint
        self._touched: dict[str, float] = {}  # when the guard last said that a wish names this joint in `touch`
        self._off_since: float | None = None  # the servo supply
        self._off_told: float | None = None  # when the guard said that it knows
        self.violations: list[Violation] = []

    def wrong(self, t: float, text: str) -> None:
        self.violations.append(Violation(t, text))

    def read(self, t: float, i: int) -> None:
        self._read[i] = t

    def limp(self, i: int, t: float = float("-inf")) -> None:
        self.targets[i], self._read[i], self._limp_since[i] = None, None, t

    def all_limp(self, t: float = float("-inf")) -> None:
        for i in range(len(self.targets)):
            self.limp(i, t)

    def supply(self, t: float, on: bool) -> None:
        """While the guard cannot know yet that the supply is off, its targets are judged as before."""
        self._off_since, self._off_told = None if on else t, None
        if on:
            self.all_limp(t)

    def _powerless(self, t: float) -> bool:
        """The servos have no power, and the guard could know."""
        if self._off_since is None:
            return False
        told = self._off_told is not None and t > self._off_told + self._round
        return told or t > self._off_since + SUPPLY_TOLD

    def move(self, t: float, wanted: Sequence[tuple[int, int]], seconds: float) -> None:
        """(servo number, counts) of one packet, as they arrive at the board."""
        pairs = [fa * self._place(a) + fb * self._place(b) for a, b, (fa, fb), _, _ in self._pairs]
        for number, counts in wanted:
            i = self._servos.index.get(number)
            if i is None:
                self.wrong(t, f"target for servo {number}, which this robot does not have")
                continue
            self._check(t, i, self._servos.angle_of(i, counts), seconds)
        for before, (a, b, (fa, fb), most, names) in zip(pairs, self._pairs, strict=True):
            if not {self._servos.number[a], self._servos.number[b]} & {number for number, _ in wanted}:
                continue
            total = fa * self._place(a) + fb * self._place(b)
            if total > max(most, before) + (abs(fa) + abs(fb)) * HALF_COUNT:
                text = f"{names[0]} and {names[1]} together break their pair limit: {total:.3f} > {most}"
                self.wrong(t, text)

    def _place(self, i: int) -> float:
        target = self.targets[i]
        return float(self._servos.angle[i]) if target is None else target

    def _check(self, t: float, i: int, angle: float, seconds: float) -> None:
        joint, off = self._joints[i], float(self._servos.mounted[i])  # nobody can know of a wrong tooth
        low, high = (limit + off for limit in self._limits[i])
        before, here = self.targets[i], float(self._servos.angle[i])
        # A joint found outside its limits comes back from where it is, so its targets lie outside too, never farther.
        begin = here if before is None else before
        if not min(low, begin) - HALF_COUNT <= angle <= max(high, begin) + HALF_COUNT:
            text = f"{joint.name}: target {angle:.3f} is outside {low} to {high}"
            if self._touches(i, angle, begin, here, seconds):
                self._outside.append((t, joint.name, f"{text}, and no wish names it in `touch`"))
            else:
                self.wrong(t, text)
        if self._powerless(t):
            self.wrong(t, f"{joint.name} got a target although the servo supply is off, and the guard could know")
            return
        if before is None:
            self.wake(t, i)
        # One step at the joint's speed from the last target, or a target where the joint is.
        step = joint.speed * min(max(seconds, self._round), LONGEST) + 2 * HALF_COUNT
        # A servo beyond the limits stored in it runs there by itself, whatever it is told.
        runs_to = self._servos.angle_of(i, self._servos.cut(i, self._servos.counts(i)))
        near = min(abs(angle - here), abs(angle - runs_to)) <= joint.keep_within + 3 * COUNT
        jump = abs(angle - (here if before is None else before))
        if not near and not 0 < seconds <= LONGEST:
            text = f"{joint.name}: a target {seconds:.3f} s ahead; a motion may take up to {LONGEST} s"
            self.wrong(t, text)
        ahead = self._may_step(t, i)
        if not near and (before is None or jump > step):
            origin = "where the limp joint is" if before is None else "the last target"
            text = f"{joint.name}: target {angle:.3f} is {jump:.3f} rad from {origin}"
            self.wrong(t, text)
        elif not near and jump > ahead + 2 * HALF_COUNT:
            self.wrong(t, f"{joint.name}: the targets of the last moments are faster than {joint.speed} rad/s")
        if not near:
            self._ahead[i] = max(0.0, ahead - jump)
        self.targets[i] = angle

    def _touches(self, i: int, angle: float, begin: float, here: float, seconds: float) -> bool:
        """A joint that its own metal ends may be led there, slowly and not far ahead of where it is (section 10.5).

        Only the one that a wish names in `touch`: the guard's state tells which, and settle() asks for it.
        """
        ends, off = self._joints[i].ends, float(self._servos.mounted[i])
        side = 1 if angle > begin else -1
        end = ends and (ends.high if side > 0 else ends.low)
        if end is None:
            return False
        inside = self._limits[i][side > 0] + off
        step = side * (angle - (max(begin, inside) if side > 0 else min(begin, inside)))
        return (
            side * (angle - end - off) <= PAST_END + HALF_COUNT
            and step <= TOUCH_SPEED * max(seconds, self._round) + 2 * HALF_COUNT
            and side * (angle - here) <= TOUCH_AHEAD + 3 * COUNT
        )

    def _may_step(self, t: float, i: int) -> float:
        """Radians. Grows at the joint's speed while time passes, so packets cannot be fast by being many."""
        speed = self._joints[i].speed
        grown = self._ahead[i] + (speed + ROUNDING / self._round) * max(0.0, t - self._ahead_at[i])
        self._ahead[i], self._ahead_at[i] = min(grown, LONGEST * speed), t
        return self._ahead[i]

    def hold(self, t: float, i: int) -> None:
        """A servo is told to hold where it is."""
        if self._powerless(t):
            self.wrong(t, f"{self._joints[i].name} was told to hold although the servo supply is off")
        elif self.targets[i] is None:
            self.wake(t, i)
            self.targets[i] = float(self._servos.angle[i])

    def wake(self, t: float, i: int) -> None:
        """A limp servo is told to hold."""
        name, read = self._joints[i].name, self._read[i]
        if read is None or t - read > FRESH:
            self.wrong(t, f"{name} was limp and got a target, but nobody had asked where it is")
        self._unexplained.append((t, name, self._limp_since[i]))

    # The witness

    def guard_is(self, t: float, status: str, supply: str = "", touch: str = "") -> None:
        """The state of the guard at time t, in order. An event `armed` counts as a state. touch: as in its wish."""
        self.settle(t)  # by what was known before: this message may come long after
        if touch:
            self._touched[touch] = t
        if status in MOVING:
            self._active = max(self._active, t)
            if status == "armed" or self._status not in MOVING or self._status != status == "lying_down":
                self._woke = t
        self._status = status
        if supply == "off" and self._off_since is not None and self._off_told is None and t >= self._off_since:
            self._off_told = t

    def settle(self, t: float = float("inf")) -> None:
        """Judges every wake, and target past a limit, that has had time to be explained; at the end of a run, all."""
        waiting = [w for w in self._unexplained if w[0] + TALK >= t]
        for woken, name, since in self._unexplained[: len(self._unexplained) - len(waiting)]:
            if self._active < woken - TALK or self._woke < since:
                said = f"was {self._status}" if self._status else "said nothing"
                self.wrong(woken, f"{name} should be limp and got a target; the guard {said}")
        self._unexplained = waiting
        late = [o for o in self._outside if o[0] + TALK < t]
        self._outside = self._outside[len(late) :]
        for sent, name, text in late:
            if self._touched.get(name, float("-inf")) < sent - TALK:
                self.wrong(sent, text)
