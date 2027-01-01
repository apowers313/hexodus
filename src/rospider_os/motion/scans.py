"""How the robot has moved, from one scan of the lidar to the next. No socket, no clock: tests pass all in.

Each scan is laid on an earlier one, the key, so that its points lie on the walls of that one. This tells where the
body is: x, y and turn since the first scan. When the key is too far behind, the newest scan becomes the key.
"""

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float64]

NEAR, FAR = 0.25, 8.0  # meters: what is nearer may be the robot itself or a hand, what is farther is uncertain
POINTS = 180  # of a scan that are laid on the key. With all 500 the result is the same within 2 mm
GATES = 0.12, 0.096, 0.077, 0.061, *[0.05] * 6  # meters between a point and its wall at most, turn by turn
CLOSE = 0.015  # meters from a wall at which a point counts half
NEIGHBORS = 7  # so many points say where the wall at one of them faces
FLAT = 0.05  # how thick they may lie, as a part of their length, both squared
LONG = 0.35  # meters from a point to the farthest of its neighbors
KEY_WAY, KEY_TURN, KEY_SHARE = 0.2, 0.2, 0.7  # meters, radians, and part of the share that fitted first: then a new key
# What a result must have to count.
SHARE = 0.3  # of the points on a wall. In the recordings of a real robot it was 0.30 at least, mostly 0.6
ACROSS = 0.05  # of the walls, how many must stand across the worst direction. In a bare corridor none does
LEAP = 0.1, 0.35  # meters and radians between two scans: no walk is that quick


@dataclass(frozen=True)
class Seen:
    """One turn of the lidar: what a sensor socket delivers."""

    taken: float  # of the first ray
    seconds: float  # to the last ray
    first_angle: float
    step: float
    distances: NDArray[np.float32]


def after(a: Array, b: Array) -> Array:
    """A place b, seen from place a, in the axes of a's own origin. Places are x, y, turn."""
    c, s = math.cos(a[2]), math.sin(a[2])
    return np.array([a[0] + c * b[0] - s * b[1], a[1] + s * b[0] + c * b[1], a[2] + b[2]])


def since(a: Array, b: Array) -> Array:
    """Place b as seen from place a."""
    c, s, x, y = math.cos(a[2]), math.sin(a[2]), b[0] - a[0], b[1] - a[1]
    return np.array([c * x + s * y, c * y - s * x, b[2] - a[2]])


class Way:
    """Feed it the scans one after the other. `place` is where the body was at the end of the last one."""

    def __init__(self, lidar: tuple[float, float, float]) -> None:
        self._lidar = lidar  # x, y and turn of the lidar in the body
        self.place: Array = np.zeros(3)
        self._speed: Array = np.zeros(3)
        self._time: float | None = None
        self._key: Array = np.zeros((0, 2))  # points of a scan on something flat, and where that faces
        self._normals: Array = self._key
        self._key_place: Array = np.zeros(3)
        self._key_share = 0.0

    def feed(self, scan: Seen) -> bool:
        """False: this scan does not say where the body is, and neither will a later one."""
        time = scan.taken + scan.seconds
        if self._time is None:
            self._time = time
            self._renew(scan)
            return len(self._key) >= 10
        dt = time - self._time
        self._time = time
        fresh, place, share = self._key_share == 0, after(self.place, self._speed * dt), 0.0
        for _ in range(2):  # the second time with the points where this speed has them
            points = self._points(scan)
            points = points[:: max(1, len(points) // POINTS)]
            found = self._lay(points, since(self._key_place, place)) if len(points) >= 10 else None
            if found is None:
                return False
            place, share = after(self._key_place, found[0]), found[1]
            step = since(self.place, place)
            if share < SHARE or math.hypot(step[0], step[1]) > LEAP[0] or abs(step[2]) > LEAP[1]:
                return False
            self._speed = step / dt
        self.place = place
        if fresh:
            self._key_share = share
        way = since(self._key_place, place)
        if math.hypot(way[0], way[1]) > KEY_WAY or abs(way[2]) > KEY_TURN or share < KEY_SHARE * self._key_share:
            self._renew(scan)
        return True

    def _points(self, scan: Seen) -> Array:
        """What the scan shows, in the body at its end: the body has gone on while the lidar turned."""
        distances = scan.distances.astype(np.float64)
        rays = np.arange(len(distances))
        angles = scan.first_angle + scan.step * rays + self._lidar[2]
        x = distances * np.cos(angles) + self._lidar[0]
        y = distances * np.sin(angles) + self._lidar[1]
        back = (rays / max(len(rays) - 1, 1) - 1) * scan.seconds
        turned = self._speed[2] * back
        c, s = np.cos(turned), np.sin(turned)
        points = np.stack([c * x - s * y + self._speed[0] * back, s * x + c * y + self._speed[1] * back], -1)
        with np.errstate(invalid="ignore"):
            return points[(distances > NEAR) & (distances < FAR)]

    def _renew(self, scan: Seen) -> None:
        """This scan is the key from now on: its points that lie on something flat, and where that faces."""
        points = self._points(scan)
        self._key_place, self._key_share = self.place, 0.0
        if len(points) < 10:
            self._key = self._normals = np.zeros((0, 2))
            return
        apart = ((points[:, None] - points) ** 2).sum(-1)
        nearest = np.argpartition(apart, NEIGHBORS - 1, axis=1)[:, :NEIGHBORS]
        around = points[nearest]
        x, y = np.moveaxis(around - around.mean(1, keepdims=True), -1, 0)
        xx, yy, xy = (x * x).sum(1), (y * y).sum(1), (x * y).sum(1)
        along = np.arctan2(2 * xy, xx - yy) / 2  # of the line through them
        half, rest = (xx + yy) / 2, np.hypot((xx - yy) / 2, xy)
        flat = (half - rest < FLAT * (half + rest)) & (np.take_along_axis(apart, nearest, 1).max(1) < LONG**2)
        self._key = points[flat]
        self._normals = np.stack([-np.sin(along), np.cos(along)], -1)[flat]

    def _lay(self, points: Array, place: Array) -> tuple[Array, float] | None:
        """Moves the points until they lie on the walls of the key. Their place, and the share that lies on a wall."""
        if len(self._key) < 10:
            return None
        share = 0.0
        for gate in GATES:
            c, s = math.cos(place[2]), math.sin(place[2])
            turned: Array = points @ np.array([[c, s], [-s, c]])
            here: Array = turned + place[:2]
            apart: Array = (here[:, :1] - self._key[:, 0]) ** 2 + (here[:, 1:] - self._key[:, 1]) ** 2
            nearest: NDArray[np.intp] = apart.argmin(1)
            good = apart[np.arange(len(nearest)), nearest] < gate**2
            share = float(good.mean())
            normals: Array = self._normals[nearest[good]]
            arms: Array = turned[good]
            off: Array = ((here[good] - self._key[nearest[good]]) * normals).sum(1)
            weights: Array = 1 / (1 + (off / CLOSE) ** 2)
            rows: Array = np.column_stack([normals, normals[:, 1] * arms[:, 0] - normals[:, 0] * arms[:, 1]])
            sums: Array = rows.T @ (rows * weights[:, None])
            if len(rows) < 10 or np.linalg.eigvalsh(sums[:2, :2])[0] < ACROSS * weights.sum():
                return None
            change: Array = -np.linalg.inv(sums + 1e-9 * np.eye(3)) @ (rows.T @ (weights * off))
            place = place + change
            if gate == GATES[-1] and np.abs(change).max() < 1e-4:
                break
        return place, share
