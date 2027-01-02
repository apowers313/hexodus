"""Ends a walk after the way, the angle or the number of steps that a client asked for (section 11.5), for every gait.

Steps are `velocity_estimate`, summed as the guard does it for `moved`; a foot that slips is not noticed. Where the
lidar measures the way, that counts, and steps only end a walk that would become too long.
"""

import math
from dataclasses import replace
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from hexodus_robot.motion.interface import Observation, Plan, Until, Wish
from hexodus_robot.motion.way import Measured
from hexodus_robot.robotfile import RobotDescription

STUCK = 1.0  # seconds without any movement after which the gait counts as unable to go on
STILL = 1e-4  # radians: the guard gets four decimals
USED = ("first", "second", "refused")  # with a late or refused plan the guard goes on with the one before
MORE = 0.5  # of the amount that a measured walk may have more by steps, and so the most that it can go too far.
MORE_METERS = 0.4  # at most, in meters. A carpet that gives 0.74 needs 0.35 for each meter
MAKES_UP = 0.5  # seconds in which the speed that is told comes to what was measured


class Order:
    """How far the present one is."""

    def __init__(self, robot: RobotDescription, measured: Measured | None = None) -> None:
        self._dt, self._measured = robot.round_seconds, measured
        names = list(robot.joints)
        self._legs = [names.index(joint) for leg in robot.legs for joint in leg.joints]
        self.reset()

    def reset(self) -> None:
        self.until: Until | None = None
        self.gone = 0.0  # meters, radians or steps
        self.by: Literal["lidar", "steps"] = "steps"  # what said so
        self.reached = self.done = False  # done: all feet are at rest, whether it was reached or not
        self._steps = self._told = 0.0  # the same by steps, and what the guard was told
        self._told_beside = np.zeros(2)  # meters, as `Measured.beside`
        self._over, self._still = False, 0
        # The last plan, the part of its speed that was told, and the speed beside it.
        self._sent: tuple[Plan, float, NDArray[np.float64]] | None = None
        self._used: tuple[Plan, float, NDArray[np.float64]] | None = None  # the one that the guard follows
        if self._measured:
            self._measured.end()

    def wish(self, now: Observation, wish: Wish) -> Wish:
        """What the gait gets: a wish without speed, once the walk has to end."""
        if self._sent and now.last_plan.used == "first":
            self._used = self._sent
        until = wish.until
        if until is None or self.until is None or until.number != self.until.number:
            self.until, self.gone, self._still = until, 0.0, 0
            self.by, self._steps, self._told, self._told_beside = "steps", 0.0, 0.0, np.zeros(2)
            self._over = self.reached = self.done = False
            if self._measured:
                if until:
                    self._measured.begin(now.t, until, wish.velocity)
                else:
                    self._measured.end()
        elif until.unit != "steps" and self._used and now.last_plan.used in USED:
            way = self._speed(self._used[0].velocity_estimate) * self._dt
            self._steps += way
            self._told += way * self._used[1]
            self._told_beside = self._told_beside + self._used[2] * self._dt
        if until is None:
            return wish
        if until.unit != "steps":
            gone = self._measured.gone(now.t, self._steps) if self._measured and not self.done else None
            if not self.done:
                self.gone, self.by = (self._steps, "steps") if gone is None else (gone, "lidar")
        if not self._speed(wish.velocity):  # the guard ended it, or nothing was asked for that leads there
            self._over = True
        if self._used and until.unit != "steps" and not self._over:
            # The end nearest to the goal: now, or a round later.
            plan = self._used[0]
            comes = self._speed(plan.velocity_estimate) * (plan.coasts + self._dt / 2)
            part = self._measured.part if self._measured else 1.0
            self.reached = self.gone > 0 and self.gone + part * comes >= until.amount
            more = MORE * until.amount
            self._over = self.reached or self._steps + comes >= until.amount + (
                min(more, MORE_METERS) if until.unit == "meters" else more
            )
        return replace(wish, velocity=(0.0, 0.0, 0.0)) if self._over else wish

    def planned(self, now: Observation, plan: Plan) -> Plan:
        """The plan as the guard gets it: where the way was measured, its speed is the true one."""
        part, beside, speed = 1.0, np.zeros(2), self._speed(plan.velocity_estimate) if self.until else 0.0
        if self.by == "lidar" and self._measured and speed:
            part = min(max(self._measured.part + (self.gone - self._told) / (speed * MAKES_UP), 0.0), 1.0)
            beside = (self._measured.beside - self._told_beside) / MAKES_UP
        self._sent = plan, part, beside
        if self.until is None:
            return plan
        rows = np.array([plan.first, plan.ending[-1].joints])[:, self._legs]
        rests = bool(np.abs(rows - now.commanded[self._legs]).max(initial=0.0) < STILL)
        if self.until.unit == "steps":
            self.gone = float(plan.steps or 0)
            if not self._over:
                self.reached = self.gone >= self.until.amount
                self._over = self.reached or plan.steps is None
        self._still = self._still + 1 if rests else 0
        self._over = self._over or self._still * self._dt >= STUCK
        self.done = self._over and rests
        if self.done and self._measured:
            self._measured.end()
        x, y, turn = plan.velocity_estimate
        ahead, left = beside.tolist()
        if self.until.unit == "radians":
            turn *= part
        else:
            x, y = x * part, y * part
        return replace(plan, velocity_estimate=(x + ahead, y + left, turn))

    def _speed(self, velocity: tuple[float, float, float]) -> float:
        x, y, turn = velocity
        if self.until and self.until.unit != "steps":
            return abs(turn) if self.until.unit == "radians" else math.hypot(x, y)
        return max(math.hypot(x, y), abs(turn))
