"""Which points of a scan are the robot itself: on a made-up robot with one leg, and on the ROSpider as on the page."""

import json
import math
import tomllib
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from tests.system.driving import by_hand

from hexodus import Robot, Scan
from hexodus.own_body import OwnBody
from hexodus_robot.robotfile import urdf_text
from patience import until
from simulated import SimulatedRobot, walls

TREE = Path(__file__).parents[2]
# The lidar stands 0.1 m above the body, turned left. A leg of 0.2 m hangs from the front and turns up about y.
URDF = f"""<robot name="made-up"><link name="base_link" />
<joint name="foot_mount" type="fixed"><parent link="leg" /><child link="foot" /><origin xyz="0 0 -0.2" /></joint>
<joint name="hip" type="revolute"><parent link="base_link" /><child link="leg" /><origin xyz="0.2 0 0" />
<axis xyz="0 1 0" /></joint>
<joint name="seat" type="fixed"><parent link="base_link" /><child link="lidar_link" />
<origin xyz="0 0 0.1" rpy="0 0 {math.pi / 2}" /></joint></robot>"""
OUTLINE = [[0.1, 0.1], [0.1, -0.1], [-0.1, -0.1], [-0.1, 0.1]]
AHEAD = -math.pi / 2  # of the robot, as this lidar counts

Point = tuple[float, float]  # angle and distance


def own(body: OwnBody, *points: Point, **joints: float) -> list[bool]:
    angles, ranges = np.array(points, np.float32).T
    return body.among(angles, ranges, "lidar_link", joints).tolist()


@pytest.mark.parametrize(
    ("hip", "point", "itself"),
    [
        (math.pi, (AHEAD, 0.2), True),  # the leg stands up, into the plane of the lidar
        (math.pi, (AHEAD, 0.3), False),  # behind the leg
        (math.pi, (0.0, 0.2), False),  # to the left
        (0.0, (AHEAD, 0.2), False),  # the leg hangs down
        (0.0, (math.pi, 0.08), True),  # above the body
        (0.0, (1.0, 0.04), True),  # at the lidar
    ],
)
def test_one_point(hip: float, point: Point, itself: bool) -> None:
    assert own(OwnBody(OUTLINE, URDF), point, (0.5, 3.0), (0.6, math.nan), hip=hip) == [itself, False, False]


def test_without_a_drawing_everything_far_enough_stays() -> None:
    assert own(OwnBody(OUTLINE, "<robot />"), (0.0, 0.04), (0.0, 0.2)) == [True, False]


def test_the_same_points_as_on_the_page() -> None:
    given = json.loads((TREE / "tests/own_body.json").read_text(encoding="ascii"))
    outline = json.loads((TREE / "robots/rospider/robot.json").read_text(encoding="ascii"))["body"]["outline"]
    body = OwnBody(outline, urdf_text("rospider"))
    assert all(own(body, *given["own"], **given["angles"]))
    assert not any(own(body, *given["things"], **given["angles"]))


def test_parts_of_the_real_robot_are_thick() -> None:
    given = json.loads((TREE / "tests/own_body.json").read_text(encoding="ascii"))["real"]["moments"]
    outline = json.loads((TREE / "robots/rospider/robot.json").read_text(encoding="ascii"))["body"]["outline"]
    body = OwnBody(outline, urdf_text("rospider"))
    assert [all(own(body, *moment["own"], **moment["angles"])) for moment in given] == [True] * 7


def test_a_link_behind_a_joint_that_follows_another() -> None:
    given = json.loads((TREE / "tests/own_body.json").read_text(encoding="ascii"))["follower"]
    body = OwnBody([], "".join(given["urdf"]))
    assert all(own(body, *given["own"], **given["angles"]))
    assert not any(own(body, *given["things"], **given["angles"]))


def test_nearest_leaves_the_robot_out() -> None:
    flat = np.zeros(3, np.float32)
    ranges, none = np.array([0.1, np.nan, 2], np.float32), np.zeros(3, np.bool_)
    assert Scan(1, 0.0, 0.1, flat, ranges, flat, np.array([True, False, False]), none).nearest(-1, 1) == 2
    assert Scan(1, 0.0, 0.1, flat, ranges, flat, ~np.isnan(ranges), none).nearest(-1, 1) is None


def test_the_floor_is_no_thing() -> None:
    """A lidar that leans with the body meets it."""
    moments = json.loads((TREE / "tests/own_body.json").read_text(encoding="ascii"))["floor"]["moments"]
    about = json.loads((TREE / "robots/rospider/robot.json").read_text(encoding="ascii"))
    legs = [leg["joints"] for leg in tomllib.loads((TREE / "robots/rospider/robot.toml").read_text())["leg"]]
    body = OwnBody(about["body"]["outline"], urdf_text("rospider"), legs)
    for moment in moments:
        angles, ranges = np.array(moment["floor"] + moment["things"], np.float32).T
        found = body.on_floor(angles, ranges, "lidar_link", moment["measured"], moment["ordered"])
        assert found.tolist() == [True] * len(moment["floor"]) + [False] * len(moment["things"]), moment["what"]
        assert not body.on_floor(angles, ranges, "lidar_link").any()  # it does not stand
        flat = np.zeros(len(ranges), np.float32)
        scan = Scan(1, 0.0, 0.1, angles, ranges, flat, np.zeros(len(ranges), np.bool_), found)
        assert scan.nearest(-math.pi, math.pi) == pytest.approx(min(far for _, far in moment["things"]))


def test_a_scan_knows_where_the_legs_are_now(real: SimulatedRobot) -> None:
    """A thing at the place of a leg is taken for the leg, and not while that leg is turned away."""
    given = json.loads((TREE / "tests/own_body.json").read_text(encoding="ascii"))
    angle, near = given["own"][1]
    real.lie_down()

    def one_thing(angles: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
        found = walls(angles)
        found[np.abs(angles - angle).argmin()] = near
        return found

    real.sensors.ranges = one_thing
    by_hand(real.sim, dict.fromkeys(given["angles"], 0.0) | {"lf_hip": -0.6})
    with Robot() as robot:
        until(lambda: np.nanmin(robot.lidar.scan().ranges) < 0.2 and not robot.lidar.scan().own.any())
        by_hand(real.sim, given["angles"])
        until(lambda: robot.lidar.scan().own.any())
        scan = robot.lidar.scan()
    there = scan.nearest(angle - 0.05, angle + 0.05)
    assert there is None or there > 0.2
