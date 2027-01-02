"""The servos, and what they move: here nothing but themselves. world.py puts a whole robot round them.

Angles are those of the joints: radians, 0 where the drawings have it. What a servo reports differs by its zero point.
All arrays are in the order of the joints in the robot file.
"""

from collections import deque
from collections.abc import Callable, Sequence
from math import cos, radians, sin

import numpy as np
from numpy.typing import NDArray

from hexodus_robot.robotfile import RobotFile
from hexodus_robot.robotfile.model import Ends

Floats = NDArray[np.float64]

COUNT = radians(240) / 1000  # radians of one count of a servo
TOOTH = radians(360) / 25  # the next place where a horn fits
STEP = 0.002  # seconds
GRAVITY = 9.81

# How a servo moves. All but the top speed was fitted to a ROSpider with its feet in the air on 2026-12-30: 56 moves of
# single joints (24 counts in 0.1 or 0.5 s) and its walk in the air, by giving the same commands to this model.
DEAD_TIME = 0.025  # seconds from command to first movement. Two counts were passed after 41 to 59 ms (gripper, 0.1 s)
LAG = 0.020  # seconds. Walking, a joint was 100 ms behind the target last sent, which lies one round ahead
TOP_SPEED = 3.3  # rad/s, measured by others
SHORT = 3 * COUNT  # friction stops a servo 0 to this far short of its target: 1.6 counts on average in single moves

# Heat of a servo that stands short of its target and strains, for `strained`. limb_yaw rose from 38 to 54 C in 55 s and
# cooled as fast when let go (2026-12-30; both numbers are fitted to that). THE CAUSE IS NOT CONFIRMED: other joints of
# the same robot stood 3 and 9 counts short and stayed cool.
STRAIN = 0.67  # degrees C a second
STRAIN_COOLS = 60.0  # seconds

# Heat apart from that. None of it is measured: only its size and direction are plausible.
ROOM = 25.0  # degrees C
HEAT = 150.0  # degrees C above the room, at the end, under full load
WARMING = 900.0  # seconds
HEATER = 3.0  # degrees C a second, for the fault that heats a servo
COOLED = 1.0  # degrees C below its limit at which a servo that let go from heat holds again
OHM = 0.02  # volts lost at full load of one servo


def stored_offset(i: int) -> int:
    """Counts that joint number i has stored in its servo as delivered: different ones, as in a real robot."""
    return (7 * i) % 11 - 5


class Servos:
    def __init__(self, robot: RobotFile, zero: Sequence[float] | None = None) -> None:
        joints = robot.joint
        n = len(joints)
        self.names = [j.name for j in joints]
        self.number = [int(j.wire["servo"]) for j in joints]
        self.index = {number: i for i, number in enumerate(self.number)}
        self._direction = np.array([float(j.wire["direction"]) for j in joints])
        self._zero_count = np.array([float(j.wire["zero_count"]) for j in joints])
        self._zero = np.array(zero if zero is not None else [0.0] * n)
        self.mounted = np.zeros(n)  # radians that a horn sits off its place
        self._top_speed = np.array([max(TOP_SPEED, j.speed) for j in joints])
        self.lag = LAG
        self.short = SHORT * (7 * np.arange(n) % 5) / 4  # which servo has how much friction is made up

        self.sag = np.zeros(
            n
        )  # radians from its target that a test lets a joint stand, as one that gives way under weight
        self.angle = np.zeros(n)  # where the joint is
        self.wanted = np.zeros(n)  # where the servo alone, without a load, would be
        self.load = np.zeros(n)  # 0 to 1: share of its force
        self._start, self._target = np.zeros(n), np.zeros(n)
        self._begin, self._seconds = np.zeros(n), np.zeros(n)
        self._told_to_hold = np.zeros(n, dtype=bool)  # by a command; a servo waits limp after power-on
        self._too_hot = np.zeros(n, dtype=bool)
        self.blocked = np.zeros(n, dtype=bool)
        nowhere = Ends()
        # Joint angles, not servo angles: the metal does not move with the horn. Infinite: nothing known ends it.
        self._metal = np.array(
            [
                (-np.inf if e.low is None else e.low, np.inf if e.high is None else e.high)
                for e in (j.ends or nowhere for j in joints)
            ]
        )
        self.ends = self._metal.copy()  # with a cable, see tie()
        self.silent = np.zeros(n, dtype=bool)
        self.powered = True
        self._now = self._power_since = float("-inf")
        self.temperature = np.full(n, ROOM + 5)
        self.strained = np.zeros(n, dtype=bool)  # a test may say so: these get hot while they hold short of the target
        self.heated_to = np.full(n, np.nan)  # a fault: this temperature is reached soon, whatever the load
        # Stored in the servo.
        self.offset = [stored_offset(i) for i in range(n)]
        # It cuts every target to them. Counts; the robot file tells what was read on a robot.
        self.stored_limits = [(int(j.wire.get("stored_low", 0)), int(j.wire.get("stored_high", 1000))) for j in joints]
        self.switch_off = np.array([j.temperature.lie_down + 5 if j.temperature else 85.0 for j in joints])
        self._waiting: deque[tuple[float, Callable[[float], None]]] = deque()

    def __len__(self) -> int:
        return len(self.names)

    @property
    def on(self) -> NDArray[np.bool_]:
        """Which servos give force now."""
        return self._told_to_hold & ~self._too_hot & self.powered

    def told_to_hold(self, i: int) -> bool:
        return self.powered and bool(self._told_to_hold[i])

    def drop(self) -> float:
        """Volts lost between battery and servos."""
        return OHM * float(self.load.sum())

    def mount(self, i: int, by: float) -> None:
        """Puts the horn on another tooth: the servo reports a smaller angle than the joint has, by so many radians."""
        self._zero[i] -= by
        self.mounted[i] += by
        self._start[i] += by  # the servo itself stands where it stood
        self._target[i] += by

    def tie(self, i: int, at: float | None) -> None:
        """A cable holds the joint when it turns up to this angle, or where it is, if that is farther. None: no more."""
        self.ends[i, 1] = self._metal[i, 1] if at is None else min(max(at, self.angle[i]), self._metal[i, 1])

    def counts(self, i: int) -> int:
        """What servo i reports as its position."""
        return self.counts_at(i, float(self.angle[i]))

    def counts_at(self, i: int, angle: float) -> int:
        raw = (angle + self._zero[i]) / COUNT
        return round(float(self._zero_count[i] + self._direction[i] * raw))

    def angle_of(self, i: int, counts: float) -> float:
        """The joint angle at which servo i reports these counts."""
        return float((counts - self._zero_count[i]) * self._direction[i] * COUNT - self._zero[i])

    def cut(self, i: int, counts: int) -> int:
        """Where servo i goes when it is sent to these counts."""
        low, high = self.stored_limits[i]
        return min(max(counts, low), high)

    # Commands: they reach the servo at time t and take effect after its dead time.

    def move(self, t: float, i: int, counts: int, seconds: float) -> None:
        def begin(now: float) -> None:
            if not self._told_to_hold[i]:
                self._take_hold(i)
            self._start[i] = self._setpoint(now)[i]
            self._target[i] = self.angle_of(i, self.cut(i, counts))
            self._begin[i], self._seconds[i] = now, seconds

        self._later(t, begin)

    def stop(self, t: float, i: int) -> None:
        self._later(t, lambda _: self._take_hold(i) if self._told_to_hold[i] else None)

    def hold(self, t: float, i: int) -> None:
        self._later(t, lambda _: self._take_hold(i) if not self._told_to_hold[i] else None)

    def release(self, t: float, i: int) -> None:
        def let_go(_: float) -> None:
            self._told_to_hold[i] = False

        self._later(t, let_go)

    def power(self, on: bool) -> None:
        """Without a supply a servo forgets that it held."""
        self.powered = on
        if on:
            self._power_since = self._now
        else:
            self._told_to_hold[:] = False

    def _later(self, t: float, what: Callable[[float], None]) -> None:
        """One packet moves many servos, one after the other: the last of them may have power again."""

        def obey(now: float) -> None:
            if self.powered and t >= self._power_since:
                what(now)

        self._waiting.append((t + DEAD_TIME, obey))

    def _take_hold(self, i: int) -> None:
        self._told_to_hold[i] = True
        self._start[i] = self._target[i] = self.wanted[i] = self.angle[i]
        self._seconds[i] = 0.0

    def _setpoint(self, now: float) -> Floats:
        """A servo turns evenly, so that it would arrive after the time given."""
        share = np.clip((now - self._begin) / np.maximum(self._seconds, 1e-6), 0.0, 1.0)
        return self._start + (self._target - self._start) * share

    def drive(self, now: float) -> None:
        """One STEP of what the servos want."""
        self._now = now
        while self._waiting and self._waiting[0][0] <= now:
            t, what = self._waiting.popleft()
            what(t)
        away = self._setpoint(now) + self.sag - self.wanted
        speed = np.sign(away) * np.maximum(np.abs(away) - self.short, 0.0) / max(self.lag, STEP)
        self.wanted += np.clip(speed, -self._top_speed, self._top_speed) * STEP
        limp = ~self.on
        self.wanted[limp] = self.angle[limp]

    def warm(self, seconds: float) -> None:
        aim = ROOM + HEAT * self.load**2
        change = (aim - self.temperature) * min(seconds / WARMING, 1.0)
        short = self.on & (np.abs(self._target - self.angle) > 1.5 * COUNT)
        strain = (STRAIN * short - (self.temperature - ROOM) / STRAIN_COOLS) * seconds
        change = np.where(self.strained, strain, change)
        forced = np.clip(self.heated_to - self.temperature, -HEATER * seconds, HEATER * seconds)
        self.temperature += np.where(np.isnan(self.heated_to), change, forced)
        self._too_hot |= self.temperature >= self.switch_off
        self._too_hot &= self.temperature > self.switch_off - COOLED


class Body:
    """Servos that move nothing: fast, exact, and enough for everything but walking."""

    def __init__(self, robot: RobotFile, zero: Sequence[float] | None = None, now: float = 0.0) -> None:
        self.servos = Servos(robot, zero)
        self.now = now
        self._warmed = now
        self.tilt = (0.0, 0.0)  # roll, pitch of the ground, radians
        self.lifted = False  # hands hold it in the air
        self.carpet = False  # the floor is one; see world.py
        for i, angle in enumerate(lying(robot)):
            self.servos.angle[i] = self.servos.wanted[i] = angle

    def advance(self, until: float) -> None:
        while self.now + STEP <= until:
            self.now += STEP
            self.servos.drive(self.now)
            self._move()
            if self.now - self._warmed >= 0.1:
                self.servos.warm(self.now - self._warmed)
                self._warmed = self.now

    def _move(self) -> None:
        s = self.servos
        s.angle[~s.blocked] = np.clip(s.wanted, *s.ends.T)[~s.blocked]
        stuck = s.on & (s.blocked | (s.angle != s.wanted))
        # A blocked servo goes on wanting; it pushes with all its force once it is 0.1 rad behind.
        s.load[:] = np.where(s.on, 0.1, 0.0)
        s.load[stuck] = np.minimum(np.abs(s.wanted - s.angle)[stuck] / 0.1, 1.0)

    def motion_sensor(self) -> tuple[Floats, Floats]:
        """Acceleration in m/s2 (+9.8 upward at rest) and turning rate in rad/s, in the axes of the body."""
        roll, pitch = self.tilt
        return GRAVITY * np.array([-sin(pitch), sin(roll) * cos(pitch), cos(roll) * cos(pitch)]), np.zeros(3)


def lying(robot: RobotFile) -> list[float]:
    """The joints of the robot as it lies: the end of its stored lie-down."""
    pose = {j.name: min(max(0.0, j.limits[0]), j.limits[1]) for j in robot.joint}
    for step in robot.pose_list.lie_down:
        pose |= step.joints
    return list(pose.values())
