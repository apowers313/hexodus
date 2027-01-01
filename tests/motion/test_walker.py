"""Walks as far and as straight as ordered, on tiles and on a carpet, and what happens when a sensor is wrong."""

import dataclasses
import math
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from tests.robots.floor import DT, ROBOT, Floor, Lidar, Place, went

from rospider_os.lidar.turns import Scan
from rospider_os.motion import MotionSettings, Until, legged, way
from rospider_os.motion.order import MORE, MORE_METERS
from rospider_os.motion.walker import Walker

Velocity = tuple[float, float, float]
REST = 20  # rounds: long enough to learn what the motion sensor shows at rest


def robot(carpet: bool, lidar: Lidar | None = None, turning: Callable[[float], float] | None = None) -> Floor:
    floor = Floor(Walker(legged.Body(ROBOT, MotionSettings(0.15)), ROBOT, lidar), carpet, lidar)
    floor.turning = turning or (lambda rate: rate - 0.007)  # as the real one shows at rest
    for _ in range(REST):
        floor.go(floor.still())
    return floor


def walk(floor: Floor, velocity: Velocity, until: Until) -> Place:
    """Until the order is over. Where the robot really is then, seen from its start."""
    assert isinstance(floor.body, Walker)
    before, wish = floor.place(), dataclasses.replace(floor.still(), velocity=velocity, until=until)
    speed = abs(velocity[2]) if until.unit == "radians" else math.hypot(*velocity[:2])
    for _ in range(round((3 * until.amount / speed + 5) / DT)):
        floor.go(wish)
        if floor.body.order.done:
            for _ in range(10):
                floor.go(wish)
            return went(before, floor.place())
    pytest.fail("the walk has no end")


def order(floor: Floor) -> tuple[bool, str, float]:
    assert isinstance(floor.body, Walker)
    return floor.body.order.reached, floor.body.order.by, floor.body.order.gone


def said(floor: Floor) -> np.ndarray:
    """As the guard adds up `moved`."""
    return np.array([plan.velocity_estimate for plan in floor.plans]).sum(0) * DT


@pytest.mark.parametrize("carpet", [False, True])
@pytest.mark.parametrize("velocity", [(0.06, 0.0, 0.0), (-0.06, 0.0, 0.0), (0.0, 0.04, 0.0), (0.0, -0.04, 0.0)])
def test_it_comes_as_far_and_as_straight_as_ordered(velocity: Velocity, carpet: bool) -> None:
    floor = robot(carpet, Lidar())
    place = walk(floor, velocity, Until(1, "meters", 0.5))
    reached, by, gone = order(floor)
    assert (reached, by) == (True, "lidar")
    came = np.array(place[:2]) @ np.sign(velocity[:2])
    assert came == pytest.approx(0.5, abs=0.02)
    assert gone == pytest.approx(0.5, abs=0.02)
    assert abs(place.turn) < math.radians(2)
    assert said(floor)[:2] @ np.sign(velocity[:2]) == pytest.approx(gone, abs=0.004)
    assert said(floor)[2] == 0


@pytest.mark.parametrize("carpet", [False, True])
def test_it_turns_as_far_as_ordered(carpet: bool) -> None:
    floor = robot(carpet, Lidar())
    place = walk(floor, (0.0, 0.0, 0.4), Until(1, "radians", math.pi / 2))
    reached, by, gone = order(floor)
    assert (reached, by) == (True, "lidar")
    assert place.turn == pytest.approx(math.pi / 2, abs=0.06)  # by steps 0.1 short, and 0.4 on the carpet
    assert said(floor)[2] == pytest.approx(gone, abs=0.02)


def test_without_a_lidar_it_counts_steps_and_still_walks_straight() -> None:
    floor = robot(carpet=True)
    place = walk(floor, (0.06, 0.0, 0.0), Until(1, "meters", 0.5))
    assert order(floor) == (True, "steps", pytest.approx(0.5, abs=0.005))
    assert place.x == pytest.approx(0.37, abs=0.03)
    assert abs(place.turn) < math.radians(2)


@pytest.mark.parametrize("velocity", [(0.1, 0.0, 0.0), (0.0, 0.05, 0.0)])
def test_it_keeps_its_heading_without_an_end_too(velocity: Velocity) -> None:
    floor = robot(carpet=True)
    before = floor.place()
    for _ in range(round(6 / DT)):
        floor.go(dataclasses.replace(floor.still(), velocity=velocity))
    assert abs(went(before, floor.place()).turn) < math.radians(2)


def test_after_a_turn_it_keeps_the_new_heading() -> None:
    floor = robot(carpet=True)
    for _ in range(60):
        floor.go(dataclasses.replace(floor.still(), velocity=(0.06, 0.0, 0.4)))
    for _ in range(20):
        floor.go(dataclasses.replace(floor.still(), velocity=(0.06, 0.0, 0.0)))
    before = floor.place()
    for _ in range(150):
        floor.go(dataclasses.replace(floor.still(), velocity=(0.06, 0.0, 0.0)))
    assert abs(went(before, floor.place()).turn) < math.radians(2)


def frozen() -> Callable[[Scan], Scan | None]:
    kept = list[Scan]()

    def show(scan: Scan) -> Scan:
        kept.append(scan)
        return scan._replace(distances=kept[0].distances)

    return show


def half_blind(scan: Scan) -> Scan:
    return scan._replace(distances=np.where(np.arange(len(scan.distances)) % 40 == 0, scan.distances, np.nan))


def corridor(scan: Scan) -> Scan:
    """Two bare walls, to the left and to the right: nothing tells how far along them the robot is."""
    angles = scan.first_angle + scan.step * np.arange(len(scan.distances))
    with np.errstate(divide="ignore"):
        away = (0.6 / np.abs(np.sin(angles))).astype(np.float32)
    return scan._replace(distances=np.where(away < 8, away, np.nan))


def shrunk(scan: Scan) -> Scan:
    return scan._replace(distances=scan.distances * 0.6)


def silent(_: Scan) -> None:
    pass


LIES: dict[str, Callable[[Scan], Scan | None]] = {
    "frozen": frozen(),
    "nothing": silent,
    "few rays": half_blind,
    "corridor": corridor,
    "shrunk": shrunk,
}  # fmt: skip


@pytest.mark.parametrize("carpet", [False, True])
@pytest.mark.parametrize("lie", LIES)
def test_a_lidar_that_is_wrong_never_makes_it_walk_much_too_far(lie: str, carpet: bool) -> None:
    lidar = Lidar()
    lidar.shows = frozen() if lie == "frozen" else LIES[lie]
    floor = robot(carpet, lidar)
    place = walk(floor, (0.06, 0.0, 0.0), Until(1, "meters", 0.5))
    reached, by, _ = order(floor)
    assert place.x < 0.5 + min(MORE * 0.5, MORE_METERS)
    if lie != "shrunk":  # where nothing contradicts it, only the end by steps holds the robot
        assert (reached, by) == (True, "steps")
        assert place.x < 0.51


def test_a_lidar_that_ends_on_the_way() -> None:
    lidar, seen = Lidar(), list[Scan]()

    def dies(scan: Scan) -> Scan | None:
        seen.append(scan)
        return scan if len(seen) < 80 else None

    lidar.shows = dies
    floor = robot(True, lidar)
    place = walk(floor, (0.06, 0.0, 0.0), Until(1, "meters", 0.8))
    assert order(floor)[:2] == (True, "steps")
    assert 0.5 < place.x < 0.8  # as far as by steps, no farther


WRONG: dict[str, Callable[[float], float]] = {
    "stuck": lambda rate: 0.0,
    "turned round": lambda rate: -rate,
    "turns by itself": lambda rate: rate + 0.3,
}


@pytest.mark.parametrize("wrong", WRONG)
@pytest.mark.parametrize("with_lidar", [False, True])
def test_a_wrong_motion_sensor_only_bends_the_way_a_little(wrong: str, with_lidar: bool) -> None:
    """It becomes wrong as the robot starts to walk."""
    floor = robot(False, Lidar() if with_lidar else None)
    floor.turning = WRONG[wrong]
    place = walk(floor, (0.06, 0.0, 0.0), Until(1, "meters", 0.5))
    assert order(floor)[0]
    assert math.hypot(place.x, place.y) < 0.53
    assert abs(place.turn) < 0.5 * 0.5 + 0.1  # STEER for each meter, and what the robot does without it


@pytest.mark.parametrize("wrong", WRONG)
def test_a_turn_needs_both_sensors(wrong: str) -> None:
    floor = robot(True, Lidar())
    floor.turning = WRONG[wrong]
    place = walk(floor, (0.0, 0.0, 0.4), Until(1, "radians", math.pi / 2))
    assert order(floor)[:2] == (True, "steps")
    assert 0.9 < place.turn < math.pi / 2


def test_a_robot_that_was_turned_by_hand_does_not_turn_back() -> None:
    floor = robot(True)
    wish = dataclasses.replace(floor.still(), velocity=(0.06, 0.0, 0.0))
    for _ in range(60):
        floor.go(wish)
    floor.turning = lambda rate: 2.0  # rad/s
    for _ in range(10):
        floor.go(wish)
    floor.turning = lambda rate: rate
    before = floor.place()
    for _ in range(90):
        floor.go(wish)
    assert went(before, floor.place()).turn > -0.02


def test_the_program_that_measures_says_when_it_cannot(tmp_path: Path) -> None:
    lidar = way.Lidar(tmp_path / "nobody.sock", (0.09, 0.0, 0.0))
    with lidar.program:  # it ends with its input
        lidar.begin(7)
        while not (found := lidar.news()):
            time.sleep(0.01)
        assert found == [None]  # no lidar program


def test_when_the_program_that_measures_has_ended_steps_count(tmp_path: Path) -> None:
    lidar = way.Lidar(tmp_path / "nobody.sock", (0.09, 0.0, 0.0))
    with lidar.program:
        lidar.program.kill()
        lidar.program.wait()
        lidar.begin(7)
        assert lidar.news() == [None]
