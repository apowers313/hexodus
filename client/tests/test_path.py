import subprocess
import sys

import pytest

from rospider_client import Joint, OutOfLimits, Refused
from rospider_client.path import JointPath, shortest

JOINTS = {
    "yaw": Joint((-1.0, 1.0), 2.0, "limb", True, None),
    "elbow": Joint((-2.0, 0.5), 1.0, "limb", True, None),
    "hip": Joint((-1.0, 1.0), 3.0, "legs", False, None),
}


def test_straight_lines_between_points_each_joint_on_its_own() -> None:
    path = JointPath([(1.0, {"yaw": 1.0}), (2.0, {"elbow": -1.0}), (3.0, {"yaw": 0.0})], {"yaw": 0, "elbow": 0}, JOINTS)
    assert path.seconds == 3.0
    assert path.at(0.5) == pytest.approx({"yaw": 0.5, "elbow": -0.25})
    assert path.at(2.0) == pytest.approx({"yaw": 0.5, "elbow": -1.0})
    assert path.at(99) == pytest.approx({"yaw": 0.0, "elbow": -1.0})


def test_a_path_too_fast_is_refused_before_it_starts() -> None:
    with pytest.raises(OutOfLimits) as refused:
        JointPath([(1.0, {"yaw": 0.1}), (1.1, {"yaw": 0.5})], {"yaw": 0}, JOINTS)
    assert (refused.value.joint, refused.value.allowed) == ("yaw", (-2.0, 2.0))
    with pytest.raises(OutOfLimits):  # from where it is to the first point
        JointPath([(0.1, {"yaw": 0.5})], {"yaw": 0}, JOINTS)


def test_exactly_the_highest_speed_is_allowed() -> None:
    start, end = {"yaw": -0.7, "elbow": 0.3}, {"yaw": 0.9, "elbow": -1.1}
    seconds = shortest(end, start, JOINTS)
    assert seconds == pytest.approx(1.4)
    JointPath([(seconds, end)], start, JOINTS)


def test_a_point_at_zero_may_be_a_little_off() -> None:
    path = JointPath([(0.0, {"yaw": 0.05}), (1.0, {"yaw": 1.0})], {"yaw": 0}, JOINTS)
    assert path.at(0) == {"yaw": 0.05}
    with pytest.raises(OutOfLimits):
        JointPath([(0.0, {"yaw": 0.9}), (1.0, {"yaw": 1.0})], {"yaw": 0}, JOINTS)


def test_joints_and_ranges() -> None:
    with pytest.raises(OutOfLimits) as refused:
        JointPath([(5.0, {"elbow": 0.6})], {"elbow": 0}, JOINTS)
    assert (refused.value.joint, refused.value.allowed) == ("elbow", (-2.0, 0.5))
    for name, hint in (("hip", "gait"), ("tail", "no joint")):
        with pytest.raises(Refused, match=hint) as no:
            JointPath([(5.0, {name: 0.0})], {name: 0}, JOINTS)
        assert no.value.code == "not_supported"


@pytest.mark.parametrize("times", [(1.0, 1.0), (2.0, 1.0), (-1.0, 1.0), (float("nan"), 1.0), (1.0, float("inf"))])
def test_times_must_rise(times: tuple[float, float]) -> None:
    with pytest.raises(ValueError, match="times"):
        JointPath([(t, {"yaw": 0.0}) for t in times], {"yaw": 0}, JOINTS)


def test_not_a_number_is_no_target() -> None:
    with pytest.raises(ValueError, match="yaw"):
        JointPath([(1.0, {"yaw": float("nan")})], {"yaw": 0}, JOINTS)


def test_the_ros_bridge_needs_no_web_libraries() -> None:
    code = (
        "import sys; sys.modules.update(dict.fromkeys(['httpx', 'websockets', 'PIL']));"
        "from rospider_client.path import JointPath; from rospider_client import OutOfLimits, Joint;"
        "print(JointPath([(1.0, {'a': 1.0})], {'a': 0.0}, {'a': Joint((-1, 1), 2, 'limb', True, None)}).at(0.5))"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout == "{'a': 0.5}\n"
