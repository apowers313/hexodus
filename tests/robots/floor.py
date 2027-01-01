"""A gait on the simulated robot with its weight, motion sensor and lidar, but without guard, wire and clock.

So a walk of half a minute takes a few seconds, and the same one goes the same way every time.
"""

import math
from typing import NamedTuple, Protocol

import numpy as np

from rospider_os import robotfile
from rospider_os.motion import JointVector, LastPlan, Observation, Plan, Wish
from rospider_os.motion.trial import robot_for
from rospider_os.sim.world import World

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

    def __init__(self, body: Walks, carpet: bool = False) -> None:
        self.body, self.carpet = body, carpet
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
        self._go(1.0)
        self.body.reset(self.seen())

    def _go(self, seconds: float) -> None:
        end, rows = self.world.now + seconds, list[list[float]]()
        for _ in range(max(1, round(seconds / DT * SENSOR))):
            self.world.advance(min(self.world.now + DT / SENSOR, end))
            acceleration, turning = self.world.motion_sensor()
            rows.append([self.world.now, *turning, *acceleration])
        self.world.advance(end)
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
