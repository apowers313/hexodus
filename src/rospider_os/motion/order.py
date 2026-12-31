"""Ends a walk after the way, the angle or the number of steps that a client asked for (section 11.5), for every gait.

What counts is `velocity_estimate`, summed as the guard does it for `moved`. A foot that slips is not noticed.
"""

import math
from dataclasses import replace

import numpy as np

from rospider_os.motion.interface import Observation, Plan, Until, Wish
from rospider_os.robotfile import RobotDescription

STUCK = 1.0  # seconds without any movement after which the gait counts as unable to go on
STILL = 1e-4  # radians: the guard gets four decimals
USED = ("first", "second", "refused")  # with a late or refused plan the guard goes on with the one before


class Order:
    """How far the present one is."""

    def __init__(self, robot: RobotDescription) -> None:
        self._dt = robot.round_seconds
        names = list(robot.joints)
        self._legs = [names.index(joint) for leg in robot.legs for joint in leg.joints]
        self.reset()

    def reset(self) -> None:
        self.until: Until | None = None
        self.gone = 0.0  # meters, radians or steps
        self.reached = self.done = False  # done: all feet are at rest, whether it was reached or not
        self._over, self._still = False, 0
        self._sent: Plan | None = None  # the last plan, and the one that the guard follows
        self._used: Plan | None = None

    def wish(self, now: Observation, wish: Wish) -> Wish:
        """What the gait gets: a wish without speed, once the walk has to end."""
        if self._sent and now.last_plan.used == "first":
            self._used = self._sent
        until = wish.until
        if until is None or self.until is None or until.number != self.until.number:
            self.until, self.gone, self._still = until, 0.0, 0
            self._over = self.reached = self.done = False
        elif until.unit != "steps" and self._used and now.last_plan.used in USED:
            self.gone += self._speed(self._used.velocity_estimate) * self._dt
        if until is None:
            return wish
        if not self._speed(wish.velocity):  # the guard ended it, or nothing was asked for that leads there
            self._over = True
        if self._used and until.unit != "steps" and not self._over:
            # The end nearest to the goal: now, or a round later.
            speed = self._speed(self._used.velocity_estimate)
            self._over = self.reached = (
                self.gone > 0 and self.gone + speed * (self._used.coasts + self._dt / 2) >= until.amount
            )
        return replace(wish, velocity=(0.0, 0.0, 0.0)) if self._over else wish

    def planned(self, now: Observation, plan: Plan) -> None:
        self._sent = plan
        if self.until is None:
            return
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

    def _speed(self, velocity: tuple[float, float, float]) -> float:
        x, y, turn = velocity
        if self.until and self.until.unit != "steps":
            return abs(turn) if self.until.unit == "radians" else math.hypot(x, y)
        return max(math.hypot(x, y), abs(turn))
