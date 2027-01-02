"""The lidar as its line shows it: 47-byte packets of 12 points, clockwise from ahead (the maker's LD19 layout)."""

from math import pi, tau

import numpy as np

from hexodus_robot.robotfile.model import Sensor
from hexodus_robot.sim.packets import LIDAR_POINTS, lidar_packet
from hexodus_robot.sim.world import World

TURNS = 10.0  # a second
POINTS = 504.3  # a turn; measured: 501 to 506, so no turn begins with a packet
PACKET_EVERY = LIDAR_POINTS / POINTS / TURNS
NEAREST, FARTHEST = 0.02, 12.0  # meters
NOISE = 0.004  # meters
HULL = 0.05  # meters: what the robot's own body shows in the directions it hides


class Lidar:
    """Time is passed in, as for the board."""

    def __init__(self, world: World, sensor: Sensor, seed: int = 1) -> None:
        self._world, self._link, self._blind = world, sensor.frame, sensor.blind
        self._noise = np.random.default_rng(seed)
        self._begin = world.now
        self._packets = 0
        self.works = True

    def next(self) -> float:
        """A packet leaves when its last point is measured."""
        return self._begin + (self._packets + 1) * PACKET_EVERY

    def run(self, until: float) -> bytes:
        sent = bytearray()
        while self.next() <= until:
            if self.works:
                sent += self._packet()
            self._packets += 1
        return bytes(sent)

    def _packet(self) -> bytes:
        clockwise = (self._packets * LIDAR_POINTS + np.arange(LIDAR_POINTS)) * tau / POINTS % tau
        left = -clockwise
        found = self._world.distances(self._link, np.stack((np.cos(left), np.sin(left), np.zeros(LIDAR_POINTS)), 1))
        found += np.where(found > 0, self._noise.normal(0, NOISE, LIDAR_POINTS), 0)
        for low, high in self._blind:
            found[(left % tau >= low) & (left % tau <= high)] = HULL
        seen = (found >= NEAREST) & (found <= FARTHEST)
        strength = np.clip(230 - 12 * found, 20, 230)
        points = [
            (round(d * 1000), round(s)) if ok else (0, 0)
            for d, s, ok in zip(found.tolist(), strength.tolist(), seen.tolist(), strict=True)
        ]
        first, last = clockwise[0] * 180 / pi, clockwise[-1] * 180 / pi
        milliseconds = round((self.next() - self._begin) * 1000)
        return lidar_packet(TURNS * 360, float(first), float(last), points, milliseconds)
