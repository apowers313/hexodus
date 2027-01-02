"""Bytes of a made-up lidar in a made-up room. No packet of a real one is stored yet: first contact with the robot."""

import math
import random
import struct
from collections.abc import Callable, Iterator

import numpy as np
import pytest

from hexodus_robot.lidar.turns import BYTE_SECONDS, Scan, Turns, checksum

# From the public specification of the robot: 12 points from 359.00 to 6.92 degrees, 1000 to 1110 mm.
PACKET_A = bytes.fromhex(
    "54 2C 10 0E 3C 8C E8 03 C8 F2 03 C9 FC 03 CA 06 04 CB 10 04 CC 1A 04 CD 24 04 CE 2E 04 CF"
    "38 04 D0 42 04 D1 4C 04 D2 56 04 D3 B4 02 D2 04 EE"
)
Room = Callable[[float], tuple[int, int]]  # degrees clockwise from ahead -> mm, strength


def room(angle: float) -> tuple[int, int]:
    """A distance that names its direction."""
    return 1000 + round(angle * 10), round(angle / 2)


def packets(
    turns: float, room: Room = room, *, step: float = 0.7143, speed: int = 3600, start: float = 0.0, t0: float = 100.0
) -> Iterator[tuple[float, bytes]]:
    """Time of the last point, and the packet."""
    each = step / speed
    for n in range(int(turns * 360 / step / 12)):
        angles = [(start + step * (12 * n + i)) % 360 for i in range(12)]
        points = [value for angle in angles for value in room(angle)]
        last = t0 + (12 * n + 11) * each
        first_angle, last_angle = (round(a * 100) % 36000 for a in (angles[0], angles[-1]))
        stamp = int(last * 1000) % 30000
        body = struct.pack("<2sHH" + 12 * "HB" + "HH", b"\x54\x2c", speed, first_angle, *points, last_angle, stamp)
        yield last, body + bytes([checksum(body)])


def feed_all(turns: Turns, sent: Iterator[tuple[float, bytes]]) -> list[Scan]:
    return [scan for time, data in sent for scan in turns.feed(data, time + 47 * BYTE_SECONDS)]


def bearing(scan: Scan) -> np.ndarray:
    """Degrees counterclockwise from ahead, of every ray."""
    return np.degrees(scan.first_angle + scan.step * np.arange(len(scan.distances)))


def test_checksum_of_the_specification() -> None:
    assert checksum(PACKET_A[:-1]) == PACKET_A[-1]
    assert checksum(PACKET_A) == 0


def test_the_packet_of_the_specification() -> None:
    turns = Turns()
    turns.feed(PACKET_A, 1.0)
    points = turns._points  # pyright: ignore[reportPrivateUsage]
    # The specification counts from ahead, we from behind.
    assert [a + 180 for a, _, _ in points] == pytest.approx([359 + 0.72 * n for n in range(12)], abs=0.001)
    assert points[-1][0] - 180 == pytest.approx(6.92)
    assert [mm for _, mm, _ in points] == [1000 + 10 * n for n in range(12)]
    assert [strength for *_, strength in points] == [200 + n for n in range(12)]


def test_a_turn() -> None:
    scans = feed_all(Turns(), packets(4))
    assert len(scans) == 3  # the first began in the middle
    for scan in scans:
        assert len(scan.distances) in (503, 504, 505)
        assert np.isfinite(scan.distances).all()
        angles = bearing(scan)
        assert 179 < angles[0] <= 180
        assert -180 < angles[-1] < -179
        # what stands to the left, counterclockwise 90, the lidar calls 270
        expected = 1.0 + (-angles % 360) / 100
        near_front = np.abs(angles) < 1  # there the made-up room jumps from 4.6 to 1.0 m
        assert np.abs(scan.distances - expected)[~near_front].max() < 0.006
        assert np.abs(scan.strengths - (-angles % 360) / 2)[~near_front].max() < 1.1
        assert scan.seconds == pytest.approx(0.1, abs=0.001)


@pytest.mark.parametrize("step", [0.45, 0.72, 0.8, 1.03])
def test_other_numbers_of_points_and_no_place_is_lost(step: float) -> None:
    for scan in feed_all(Turns(), packets(4, step=step, start=77.7)):
        assert len(scan.distances) == pytest.approx(360 / step, abs=1.5)
        assert np.isfinite(scan.distances).all()


def test_pieces_of_any_size_give_the_same() -> None:
    whole = feed_all(Turns(), packets(4))
    data = b"".join(packet for _, packet in packets(4))
    chance = random.Random(1)
    turns, scans, at = Turns(), list[Scan](), 0
    while at < len(data):
        size = chance.randint(1, 200)
        scans += turns.feed(data[at : at + size], 100 + min(at + size, len(data)) * 0.1 / 504 * 12 / 47)
        at += size
    assert len(scans) == len(whole)
    for one, other in zip(scans, whole, strict=True):
        np.testing.assert_array_equal(one.distances, other.distances)
    assert turns.bad == 0


def test_blind_sector_and_missing_values() -> None:
    def left_only(angle: float) -> tuple[int, int]:
        return (0, 9) if 20 < angle < 30 else (2000, 200)

    for scan in feed_all(Turns([(math.radians(120), math.radians(240))]), packets(4, left_only)):
        angles = bearing(scan)
        behind = np.abs(angles) > 120
        nothing = (angles < -20.4) & (angles > -29.6)  # 20 to 30 degrees to the right
        assert behind.sum() == pytest.approx(168, abs=2)
        assert np.isnan(scan.distances[behind | nothing]).all()
        assert np.isnan(scan.strengths[behind | nothing]).all()
        assert np.isfinite(scan.distances[~behind & ((angles > -19.6) | (angles < -30.4))]).all()


def test_a_blind_sector_on_one_side_lies_on_that_side() -> None:
    scan = feed_all(Turns([(0.5, 1.0)]), packets(3))[-1]
    blind = np.radians(bearing(scan))[np.isnan(scan.distances)]
    assert blind.min() == pytest.approx(0.5, abs=0.02)
    assert blind.max() == pytest.approx(1.0, abs=0.02)


def test_damaged_and_lost_bytes_leave_gaps_but_no_wrong_value() -> None:
    chance = random.Random(7)
    turns, scans = Turns(), list[Scan]()
    for time, packet in packets(40):
        data = bytearray(packet)
        match chance.randrange(12):
            case 0:
                data[chance.randrange(47)] ^= 1 << chance.randrange(8)
            case 1:
                del data[chance.randrange(47)]
            case 2:
                data = bytearray()
            case 3:
                data += bytes(chance.randrange(256) for _ in range(9)) + b"\x54\x2c"
            case _:
                pass
        scans += turns.feed(bytes(data), time)
    assert len(scans) == 39
    assert turns.bad > 50
    missing = 0
    for scan in scans:
        angles = bearing(scan)
        good = np.isfinite(scan.distances) & (np.abs(angles) > 1)
        assert np.abs(scan.distances - 1 - (-angles % 360) / 100)[good].max() < 0.012
        missing += int(np.isnan(scan.distances).sum())
    assert 1000 < missing < 8000


def test_noise_alone_gives_nothing() -> None:
    turns = Turns()
    assert turns.feed(random.Random(3).randbytes(200_000), 5.0) == []
    assert turns.good <= 1


def test_after_a_pause_no_scan_is_made_of_two_turns() -> None:
    sent = list(packets(8))
    kept = [p for p in sent if not 100.23 < p[0] < 100.42]
    scans = feed_all(Turns(), iter(kept))
    assert all(np.isfinite(scan.distances).all() for scan in scans)
    assert all(scan.seconds < 0.11 for scan in scans)
    assert len(scans) == 4  # 100.05 to .15, then .45 to .75


def test_times_are_those_of_the_rays_though_the_bytes_come_late() -> None:
    chance = random.Random(5)
    turns, scans, waiting = Turns(), list[Scan](), b""
    for time, packet in packets(400):  # 40 s: the lidar's clock starts again on the way
        waiting += packet
        if chance.random() < 0.2:
            scans += turns.feed(waiting, time + 47 * BYTE_SECONDS + chance.choice([0, 0.001, 0.004, 0.02]))
            waiting = b""
    assert len(scans) == 399
    late = [scan.taken - (100.05 + 0.1 * n) for n, scan in enumerate(scans)]
    assert min(late) > -0.002
    assert max(late) < 0.004
    for scan in scans:
        assert scan.seconds == pytest.approx(0.1, abs=0.004)


def test_a_head_that_stands_still_ends_no_turn_and_fills_no_memory() -> None:
    turns = Turns()
    for n in range(2000):
        body = struct.pack("<2sHH" + 12 * "HB" + "HH", b"\x54\x2c", 3600, 9000, *(12 * [500, 9]), 9000, n * 3 % 30000)
        assert turns.feed(body + bytes([checksum(body)]), n * 0.003) == []
    assert len(turns._points) <= 5012  # pyright: ignore[reportPrivateUsage]


def packet_at(first: float, last: float, time: float) -> bytes:
    """Degrees clockwise from ahead, of the first and the last point."""
    angles = [first + (last - first) * i / 11 for i in range(12)]
    points = [value for angle in angles for value in room(angle % 360)]
    ends = (round(first * 100) % 36000, round(last * 100) % 36000)
    body = struct.pack(
        "<2sHH" + 12 * "HB" + "HH", b"\x54\x2c", 3600, ends[0], *points, ends[1], int(time * 1000) % 30000
    )
    return body + bytes([checksum(body)])


@pytest.mark.parametrize("back", [0.05, 0.2, 0.6, 3.0])
def test_a_packet_that_begins_before_the_cut(back: float) -> None:
    turns, scans, first, time = Turns(), list[Scan](), 359.4, 10.0
    for _ in range(220):
        last = first + 7.92
        scans += turns.feed(packet_at(first, last, time), time)
        over = last % 360 - 180
        first, time = last + (-over - back if 0 <= over < 0.72 else 0.72), time + 0.0024
        if back == 3.0 and 90 < over < 98:  # and elsewhere
            first -= back
    assert len(scans) >= 4
    for scan in scans:
        angles = bearing(scan)
        assert 0.6 < -math.degrees(scan.step) < 0.8
        assert len(angles) == pytest.approx(500, abs=12)
        good = np.isfinite(scan.distances) & (np.abs(angles) > 1)
        assert good.sum() > 480
        assert np.abs(scan.distances - 1 - (-angles % 360) / 100)[good].max() < 0.012


@pytest.mark.parametrize("off", range(40, 330, 10))
def test_a_wrong_angle_with_a_right_checksum_costs_a_turn_and_gives_no_false_one(off: int) -> None:
    for at in range(45, 85, 3):
        turns, scans = Turns(), list[Scan]()
        for n, (time, packet) in enumerate(packets(5)):
            if n == at:
                first = n * 12 * 0.7143 + off
                packet = packet_at(first, first + 7.86, time)
            scans += turns.feed(packet, time)
        assert len(scans) in (2, 3, 4)
        for scan in scans:
            angles = bearing(scan)
            assert angles[0] - angles[-1] > 289
            assert scan.seconds * 3600 == pytest.approx(angles[0] - angles[-1], abs=30)
            good = np.isfinite(scan.distances) & (np.abs(angles) > 1)
            assert good.sum() > 380
            assert np.abs(scan.distances - 1 - (-angles % 360) / 100)[good].max() < 0.012
