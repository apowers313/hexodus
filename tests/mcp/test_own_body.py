"""Which points of a scan are the robot itself, on a made-up robot with one leg."""

import math

import numpy as np
import pytest

from rospider_client import Scan
from rospider_os.mcp.own_body import without_itself

# The lidar stands 0.1 m above the body, turned left. A leg of 0.2 m hangs from the front and turns up about y.
URDF = f"""<robot name="made-up"><link name="base_link" />
<joint name="foot_mount" type="fixed"><parent link="leg" /><child link="foot" /><origin xyz="0 0 -0.2" /></joint>
<joint name="hip" type="revolute"><parent link="base_link" /><child link="leg" /><origin xyz="0.2 0 0" />
<axis xyz="0 1 0" /></joint>
<joint name="seat" type="fixed"><parent link="base_link" /><child link="lidar_link" />
<origin xyz="0 0 0.1" rpy="0 0 {math.pi / 2}" /></joint></robot>"""
ABOUT = {
    "sensors": [{"name": "camera", "frame": "eye"}, {"name": "scan", "frame": "lidar_link"}],
    "outline": [[0.1, 0.1], [0.1, -0.1], [-0.1, -0.1], [-0.1, 0.1]],
}


def scan(*points: tuple[float, float]) -> Scan:
    """points: angle and distance."""
    angles, ranges = np.array(points, np.float32).T
    return Scan(number=1, taken=0.0, seconds=0.1, angles=angles, ranges=ranges, strength=np.ones_like(ranges))


AHEAD = -math.pi / 2  # of the robot, as this lidar counts


@pytest.mark.parametrize(
    ("hip", "point", "own"),
    [
        (math.pi, (AHEAD, 0.2), True),  # the leg stands up, into the plane of the lidar
        (math.pi, (AHEAD, 0.3), False),  # behind the leg
        (math.pi, (0.0, 0.2), False),  # to the left
        (0.0, (AHEAD, 0.2), False),  # the leg hangs down
        (0.0, (math.pi, 0.08), True),  # above the body
        (0.0, (1.0, 0.04), True),  # at the lidar
    ],
)
def test_one_point(hip: float, point: tuple[float, float], own: bool) -> None:
    given = scan(point, (0.5, 3.0), (0.6, math.nan))
    seen = without_itself(given, ABOUT, URDF, {"hip": hip})
    assert np.isnan(seen.ranges).tolist() == [own, False, True]
    assert (seen is given) is not own


def test_without_a_drawing_everything_far_enough_stays() -> None:
    seen = without_itself(scan((0.0, 0.04), (0.0, 0.2)), ABOUT, "<robot />", {})
    assert np.isnan(seen.ranges).tolist() == [True, False]
