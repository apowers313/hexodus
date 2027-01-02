"""Which way the robot faces, by the motion sensor, and how a straight walk keeps it.

A robot that walks straight ahead by its steps turns: one foot slips more than another. The motion sensor notices, and
the walk turns against it, by little: never more than STEER for each meter. So a wrong sensor can only bend the way.
"""

import math
from collections import deque
from dataclasses import replace

import numpy as np

from hexodus_robot.motion.interface import Observation, Plan, Wish

# The sensor shows some turning at rest, which differs from start to start. It is learned while the robot stands still.
RESTS = 10  # rounds of rest before its samples count: until then the body still swings
# Samples: from so many on the value counts, and over so many it is averaged. 30 of a real sensor were right
# to 0.001 rad/s (recordings of 2026-12-31).
LEARNED = 30, 1000
BY_HAND = 0.05  # rad/s: who sees more at rest is turned by somebody
GAP = 0.2  # seconds without a sample after which nobody knows how far it turned
KEPT = 400  # samples, about 3.5 seconds: results of the lidar come late

BACK = 1.0  # rad/s for each radian off
STEER = 0.5  # radians in a meter. The carpet of 2026-12-31 turned the robot by 0.26, seen from the feet by a third more
LEAST = 0.02  # rad/s, when it walks slowly: the gait takes less than 0.01 for nothing
LOST = 0.35  # radians off: no floor does that. Somebody turned the robot, or the sensor is wrong
AFTER_A_TURN = 0.3  # seconds until the body no longer turns


class Heading:
    def __init__(self, round_seconds: float) -> None:
        self._dt = round_seconds
        self._rest = 0.0  # rad/s that the sensor shows at rest
        self._samples = self._rounds = 0  # so many made it, and rounds of rest
        self._trail = deque[tuple[float, float]](maxlen=KEPT)  # time, radians turned
        self._last: Observation | None = None
        self.reset()

    def reset(self) -> None:
        self._goal: float | None = None
        self._from = -math.inf  # from then on a straight walk has a goal
        self._told: float | None = None  # so far the plans have told how it turned on a straight walk
        self._given_up = self._straight = self._distrusted = False

    def add(self, now: Observation) -> None:
        """The new samples, once a round."""
        if self._last and now.round == self._last.round:
            return
        rests = self._last is not None and np.array_equal(now.commanded, self._last.commanded, equal_nan=True)
        self._rounds, self._last = self._rounds + 1 if rests else 0, now
        for time, _, _, rate, *_ in now.imu.tolist():
            last, turned = self._trail[-1] if self._trail else (-math.inf, 0.0)
            if time - last > GAP:
                self._trail.clear()
                self._goal, self._told, last = None, None, time
            if self._rounds > RESTS and abs(rate) < BY_HAND:
                self._samples = min(self._samples + 1, LEARNED[1])
                self._rest += (rate - self._rest) / self._samples
            self._trail.append((time, turned + (rate - self._rest) * (time - last)))

    def at(self, time: float) -> float | None:
        """Radians turned until then, from an unknown start. None: not known."""
        if self._samples < LEARNED[0] or not self._trail or not self._trail[0][0] <= time <= self._trail[-1][0] + GAP:
            return None
        return next(turned for then, turned in reversed(self._trail) if then <= time)

    def distrust(self) -> None:
        """The lidar contradicts the sensor: it counts for nothing until the robot walks straight anew."""
        self._given_up = self._distrusted = True

    def hold(self, now: Observation, wish: Wish) -> Wish:
        """The same wish for the gait, with the turn that leads back."""
        x, y, turn = wish.velocity
        if turn or not (x or y):
            if turn:
                self._straight, self._from = False, now.t + AFTER_A_TURN
            self._goal, self._given_up = None, False
            return wish
        if now.t < self._from:
            return wish
        if not self._straight:
            self._straight, self._told, self._distrusted = True, None, False
        here = self.at(now.t)
        if here is None or self._given_up:
            return wish
        if self._goal is None:
            self._goal = here
        off = here - self._goal
        if abs(off) > LOST:
            self._given_up = True
            return wish
        most = max(STEER * math.hypot(x, y), LEAST)
        back = round(min(max(-BACK * off, -most), most), 2)  # in steps, so that the gait need not think anew each round
        return replace(wish, velocity=(x, y, back))

    def told(self, now: Observation, plan: Plan) -> Plan:
        """The plan with the speed of the body: on a straight walk what its feet turn only makes up for a drift. How it
        really turns the motion sensor says, also when somebody turned it."""
        x, y, _ = plan.velocity_estimate
        self._straight = self._straight and bool(x or y)
        if not self._straight:
            return plan
        here, turn = None if self._distrusted else self.at(now.t), 0.0
        if here is not None:
            if self._told is not None:
                turn = (here - self._told) / self._dt
            self._told = here
        aims = plan.aims and (plan.aims[0], plan.aims[1], 0.0)
        return replace(plan, velocity_estimate=(x, y, turn), aims=aims)
