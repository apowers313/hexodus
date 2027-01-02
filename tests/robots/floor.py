"""A gait on the simulated robot with its weight, motion sensor and lidar, but without guard, wire and clock.

So a walk of half a minute takes a few seconds, and the same one goes the same way every time.
"""

import math
from collections.abc import Callable, Sequence
from typing import NamedTuple, Protocol

import numpy as np

from hexodus_robot import robotfile
from hexodus_robot.lidar.turns import Scan, Turns
from hexodus_robot.motion import JointVector, LastPlan, Observation, Plan, Wish
from hexodus_robot.motion.scans import Seen, Way
from hexodus_robot.motion.trial import robot_for
from hexodus_robot.motion.way import EVERY, Fix
from hexodus_robot.sim import lidar as sim_lidar
from hexodus_robot.sim.world import World

ROBOT, _, STANDING = robot_for("rospider")
FILE, URDF = robotfile.load_robot("rospider"), robotfile.urdf_text("rospider")
DT = ROBOT.round_seconds
KEEP = (math.nan, math.nan, math.nan)
SENSOR = 4  # samples of the motion sensor a round


class Place(NamedTuple):
    x: float
    y: float
    turn: float


class Walks(Protocol):
    def reset(self, now: Observation) -> None: ...
    def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan: ...


class Floor:
    """`body` was made for ROBOT."""

    def __init__(self, body: Walks, carpet: bool = False, lidar: "Lidar | None" = None) -> None:
        self.body, self.carpet, self._lidar = body, carpet, lidar
        self.turning: Callable[[float], float] = lambda rate: rate  # what the motion sensor makes of the truth
        self.pushed = 0.0  # rad/s: somebody turns the robot
        self.world = world = World(FILE, URDF)
        servos = world.servos
        servos.angle[:] = STANDING
        world.lay()
        world.carpet = carpet
        for i in range(len(servos)):
            servos.hold(world.now, i)
        self.commanded: JointVector = STANDING.copy()
        self.round, self._used = 100, LastPlan("none")
        self.plans: list[Plan] = []
        self.samples = np.zeros((0, 7))
        if lidar:
            lidar.stand_in(world)
        self._go(1.0)
        self.body.reset(self.seen())

    def _go(self, seconds: float) -> None:
        end, rows = self.world.now + seconds, list[list[float]]()
        for _ in range(max(1, round(seconds / DT * SENSOR))):
            self.world.advance(min(self.world.now + DT / SENSOR, end))
            acceleration, turning = self.world.motion_sensor()
            turning[2] = self.turning(float(turning[2]) + self.pushed)
            rows.append([self.world.now, *turning, *acceleration])
        self.world.advance(end)
        if self._lidar:
            self._lidar.look()
        self.samples = np.array(rows)

    def seen(self) -> Observation:
        unread = np.full(len(STANDING), np.nan)
        return Observation(self.round, self.world.now, self.commanded.copy(), unread, unread, self.samples, self._used)

    def go(self, wish: Wish) -> Plan:
        plan = self.body.plan(self.seen(), wish, None)
        servos = self.world.servos
        for i, angle in enumerate(plan.first.tolist()):
            if angle != self.commanded[i]:
                servos.move(self.world.now, i, servos.counts_at(i, angle), DT)
        self.commanded, self._used = plan.first.copy(), LastPlan("first")
        self.plans.append(plan)
        self.round += 1
        if self.pushed:
            w, x, y, z = self.world.data.joint("root").qpos[3:7]
            half = self.pushed * DT / 2
            self.world.data.joint("root").qpos[3:7] = w - half * z, x - half * y, y + half * x, z + half * w
        self._go(DT)
        return plan

    def place(self) -> Place:
        (x, y, _), _, _, turn = self.world.place()
        return Place(float(x), float(y), turn)

    def still(self) -> Wish:
        return Wish((0.0, 0.0, 0.0), KEEP, {}, 0.1)


def went(a: Place, b: Place) -> Place:
    """b as seen from a."""
    c, s, x, y = math.cos(a.turn), math.sin(a.turn), b.x - a.x, b.y - a.y
    return Place(c * x + s * y, c * y - s * x, math.remainder(b.turn - a.turn, math.tau))


class Lidar:
    """The lidar of the simulated robot, read as the robot reads it. Its answer comes `late` seconds after a scan."""

    def __init__(self, late: float = 0.15) -> None:
        self._late, self._order, self._due = late, 0, list[tuple[float, Fix | None]]()
        self.shows: Callable[[Scan], Scan | None] = lambda scan: scan  # what it makes of the truth

    def stand_in(self, world: World) -> None:
        self._world = world
        sensor = next(sensor for sensor in robotfile.load_robot("rospider").sensor if "scan" in sensor.kinds)
        at = robotfile.mounted(robotfile.urdf_text("rospider"), sensor.frame)
        assert at
        self._at, self._head, self._turns = at, sim_lidar.Lidar(world, sensor), Turns(sensor.blind)

    def begin(self, number: int) -> None:
        self._order = number
        self._due.clear()
        if number:
            self._way, self._taken = Way(self._at), -1.0

    def news(self) -> Sequence[Fix | None]:
        ready = [fix for due, fix in self._due if due <= self._world.now]
        self._due = self._due[len(ready) :]
        return ready

    def look(self) -> None:
        now = self._world.now
        for scan in self._turns.feed(self._head.run(now), now):
            seen = self.shows(scan)
            if not self._order or seen is None or seen.taken < self._taken + EVERY:
                continue
            self._taken = seen.taken
            good = self._way.feed(Seen(seen.taken, seen.seconds, seen.first_angle, seen.step, seen.distances))
            x, y, turn = self._way.place.tolist()
            self._due.append((now + self._late, Fix(seen.taken + seen.seconds, (x, y, turn)) if good else None))
            if not good:
                self._order = 0
