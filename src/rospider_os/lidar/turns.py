"""From the bytes of an LDROBOT lidar (LD19, STL-19P) to scans. No port, no socket, no clock: tests pass all in.

A packet has 47 bytes, numbers lowest byte first: 54 2C, speed (degrees/s), first angle (1/100 degree), 12 times
distance (mm) and strength, last angle, time (ms, starts again from 0 after 30000), checksum. The lidar counts its
angles clockwise from ahead.
"""

import math
import struct
from collections.abc import Sequence
from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray

HEADER = b"\x54\x2c"
SIZE = 47
BYTE_SECONDS = 10 / 230400  # start bit, 8 bits, stop bit
STAMP_WRAP = 30000  # ms
LARGEST_STEP = 200  # 1/100 degree between two points. 72 at ten turns a second; more is a damaged packet
LONGEST_TURN = 5000  # points: a head that stands still never ends a turn
ODD = 30  # degrees: a packet may begin that far before the end of the last one, and a scan may differ from its time
SPAN = 290  # degrees that a scan must span at least. Its first and last packets may be lost
DRIFT = 1e-3  # how much slower than ours the lidar's clock may run

_LAYOUT = struct.Struct("<2xHH" + 12 * "HB" + "HHx")


def _crc_table() -> bytes:
    table = bytearray()
    for value in range(256):
        for _ in range(8):
            value = (value << 1 ^ (0x4D if value & 0x80 else 0)) & 0xFF
        table.append(value)
    return bytes(table)


_CRC = _crc_table()


def checksum(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc = _CRC[crc ^ byte]
    return crc


class Scan(NamedTuple):
    """One turn, cut behind the robot. The rays stand in the order of measuring: from left rear to right rear."""

    taken: float  # of the first ray, on the robot's clock
    seconds: float  # from the first ray to the last
    first_angle: float  # radians, counterclockwise from ahead
    step: float  # radians, negative: the head turns clockwise
    distances: NDArray[np.float32]  # meters; not a number: no value
    strengths: NDArray[np.float32]  # 0 to 255


class _LidarClock:
    """The robot's time of the lidar's stamps.

    Bytes reach us late by a varying time, never early. So the lidar's clock gives the spacing and the promptest
    arrivals give the position.
    """

    def __init__(self) -> None:
        self._stamp, self._time = 0, float("-inf")

    def time(self, stamp: int, arrived: float) -> float:
        self._time += (stamp - self._stamp) % STAMP_WRAP / 1000 * (1 + DRIFT)
        self._stamp = stamp
        if not arrived - 0.1 <= self._time <= arrived:
            self._time = arrived
        return self._time


class Turns:
    """Collects packets until a turn is complete. `good` and `bad` count packets."""

    def __init__(self, blind: Sequence[tuple[float, float]] = ()) -> None:
        self._blind = blind  # radians, counterclockwise from ahead
        self._rest = bytearray()
        self._clock = _LidarClock()
        self._points: list[tuple[float, int, int]] = []  # degrees clockwise from behind, mm, strength
        self._whole = False  # the points begin at the start of a turn
        self._first = self._last = float("-inf")  # times of the first and the last point
        self.good = self.bad = 0

    def feed(self, data: bytes, now: float) -> list[Scan]:
        """The scans completed by these bytes, of which the last arrived at `now`."""
        self._rest += data
        scans: list[Scan] = []
        while (start := self._rest.find(HEADER)) >= 0:
            packet = bytes(self._rest[start : start + SIZE])
            if len(packet) < SIZE:
                del self._rest[:start]
                return scans
            if checksum(packet[:-1]) != packet[-1]:
                self.bad += 1
                del self._rest[: start + len(HEADER)]  # the true start may lie inside
                continue
            del self._rest[: start + SIZE]
            scan = self._packet(packet, now - len(self._rest) * BYTE_SECONDS)
            if scan:
                scans.append(scan)
        del self._rest[:-1]  # it may be the first half of a header
        return scans

    def _packet(self, packet: bytes, arrived: float) -> Scan | None:
        speed, start, *points, end, stamp = _LAYOUT.unpack(packet)
        step = (end - start) % 36000 / 11
        if speed == 0 or step > LARGEST_STEP:
            self.bad += 1
            return None
        self.good += 1
        last = self._clock.time(stamp, arrived)  # assumed to be the time of the last point  # not measured
        each = step / 100 / speed
        first = last - 11 * each
        if (first - self._last) * speed > 180 or len(self._points) > LONGEST_TURN:
            self._points, self._whole = [], False  # so much is missing that two turns could be taken for one
        scan = None
        for i in range(12):
            angle = (start - 18000 + step * i) % 36000 / 100
            if self._points:
                before = self._points[-1][0]
                onward = (angle - before) % 360
                if onward > 360 - ODD and angle > before:
                    continue  # back across the cut, into the turn that is finished
                if 180 < onward <= 360 - ODD:  # no head turns like this: a damaged packet, now or before
                    self._points, self._whole = [], False
                elif onward <= 180 and angle < before:
                    scan = self._finish(first + (i - 1) * each if i else self._last, speed)
                    self._points, self._whole = [], True
            if not self._points:
                self._first = first + i * each
            self._points.append((angle, points[2 * i], points[2 * i + 1]))
        self._last = last
        return scan

    def _finish(self, last: float, speed: int) -> Scan | None:
        if not self._whole or len(self._points) < 2:
            return None
        angle, millimeters, strength = np.array(sorted(self._points), np.float64).T
        span = angle[-1] - angle[0]
        if span < SPAN or abs(span - (last - self._first) * speed) > ODD:
            return None  # cut by a damaged packet with a right checksum
        # Points lie evenly, but packets may be missing between them: count the places first, then divide.
        gaps = np.diff(angle)
        middle = float(np.median(gaps))
        if middle <= 0:
            return None
        step = float(angle[-1] - angle[0]) / float(np.rint(gaps / middle).sum())
        place = np.rint((angle - angle[0]) / step).astype(int)
        distances = np.full(int(place.max()) + 1, np.nan, np.float32)
        strengths = distances.copy()
        # The lidar sends distance 0 for "nothing measured". Where two points share a place, the nearer one stays.
        order = np.argsort(-millimeters, kind="stable")
        order = order[millimeters[order] > 0]
        distances[place[order]] = millimeters[order] / 1000
        strengths[place[order]] = strength[order]
        first_angle, turn = math.pi - math.radians(angle[0]), -math.radians(step)
        rays = first_angle + turn * np.arange(len(distances))
        for low, high in self._blind:
            hidden = (rays - low) % math.tau <= high - low
            distances[hidden] = strengths[hidden] = np.nan
        return Scan(self._first, max(0.0, last - self._first), first_angle, turn, distances, strengths)
