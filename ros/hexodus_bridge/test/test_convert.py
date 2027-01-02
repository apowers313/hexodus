"""Numbers, names and times on their way to ROS."""

import json
import math
from typing import Any

import numpy as np
import pytest
from builtin_interfaces.msg import Time
from diagnostic_msgs.msg import DiagnosticStatus
from geometry_msgs.msg import Quaternion
from hexodus_bridge import convert
from rclpy.serialization import serialize_message
from sensor_msgs_py import point_cloud2

from hexodus.wire.messages import parse
from hexodus.wire.messages.guard import Pose, State
from hexodus.wire.messages.sensors import Column, Lens, Part
from hexodus_robot.messages.http import Meters
from hexodus_robot.paths import TREE

EXAMPLES = json.loads((TREE / "contracts/examples/guard.out.json").read_text())["examples"]
FULL = next(e["message"] for e in EXAMPLES if e["name"] == "state with everything")
BARE = next(e["message"] for e in EXAMPLES if e["name"] == "state after a start")
NAMES = ["a", "b"]


def state(base: dict[str, Any] = FULL, **changes: Any) -> State:
    return parse("ros.sock.out", json.dumps(base | changes))


def wall(seconds: float) -> Time:
    return convert.ros_time(1000 + seconds)


def test_the_clock_survives_delays_and_a_change_of_date() -> None:
    clock = convert.WallClock()
    # The robot's clock is 500 s behind ours. Messages take 5 to 90 ms.
    for i, delay in enumerate([0.09, 0.005, 0.05]):
        clock.heard(100.0 + i, 600.0 + i + delay)
    assert convert.seconds(clock.wall(102.0, 602.1, 1e9)) == pytest.approx(1e9 - 0.1 + 0.005, abs=1e-3)
    assert convert.seconds(clock.wall(102.0, 602.1, 2e9)) == pytest.approx(2e9 - 0.095, abs=1e-3)
    assert clock.wall(102.0, 602.2, 2e9 + 0.1002) == clock.wall(102.0, 602.1, 2e9), "one moment, one time"
    assert clock.robot(602.005) == pytest.approx(102.0, abs=1e-3)
    # Our clock runs 50 millionths too fast: after a day the old smallest difference would be 4 s wrong.
    for hour in range(25 * 60):
        robot = 102.0 + 60 * hour
        clock.heard(robot, robot + 500 + 60 * hour * 5e-5 + 0.005)
    assert clock.robot(robot + 500 + 60 * hour * 5e-5) == pytest.approx(robot, abs=0.02)


def test_only_new_readings_are_joint_states() -> None:
    before = state(measured=[0.1, 0.2], taken=[10.0, 11.0])
    now = state(measured=[0.1, 0.3], taken=[10.0, 12.0])
    fresh = convert.fresh_joints(NAMES, now, before)
    assert fresh
    assert list(fresh[0].name) == ["b"] and list(fresh[0].position) == [0.3] and fresh[1] == 12.0
    assert convert.fresh_joints(NAMES, now, now) is None
    first = convert.fresh_joints(NAMES, state(measured=[0.1, None], taken=[10.0, None]), None)
    assert first and list(first[0].name) == ["a"]


def test_control_state_with_and_without_a_robot() -> None:
    full = convert.control_state(state(), 3, wall)
    assert (full.status, full.holder_kind, full.holder_name, full.in_control) == ("ready", "page", "Desktop", True)
    assert not convert.control_state(state(), 4, wall).in_control
    assert (full.last_end_reason, full.last_end_name) == ("taken_over", "walk.py")
    assert (full.last_stop_reason, full.last_stop_kind, full.last_stop_joint) == ("joint_blocked", "guard", "lf_hip")
    assert full.last_stop.sec == 5800
    assert list(full.warnings) == ["servo_warm", "battery_low"] and list(full.warning_joints) == ["lf_upper", ""]
    assert dict(zip(full.cannot, full.cannot_why, strict=True))["walk"] == "locked_hot"
    assert "motors_off" not in full.cannot, "ROS has no service for it"
    assert full.lie_down_in == 7.5
    bare = convert.control_state(state(BARE), 3, wall)
    assert bare.holder_kind == "" and bare.last_stop.sec == 0 and math.isnan(bare.lie_down_in)
    silent = convert.control_state(None, None, wall)
    assert {silent.status, silent.force, silent.posture, silent.supply} == {"not_known"}
    for message in (full, bare, silent):
        serialize_message(message)


def test_battery_says_what_is_not_measured() -> None:
    battery = convert.battery(state(), True)
    assert battery.voltage == pytest.approx(11.4) and battery.present
    assert all(map(math.isnan, (battery.percentage, battery.current, battery.charge, battery.temperature)))
    assert convert.battery(state(battery={"voltage": 11.4, "charge": 48}), True).percentage == pytest.approx(0.48)
    assert math.isnan(convert.battery(state(BARE), True).voltage)
    assert not convert.battery(state(), False).present


def test_tilt_becomes_an_orientation_without_heading() -> None:
    samples = [(10.0, 0.0, 0.0, 0.0, 0.0, 0.0, 9.8)]
    level = convert.tilt(state(tilt=[0.0, 0.0], imu=samples))
    assert level and (level.orientation.w, level.orientation_covariance[8]) == (1.0, 1e6)
    roll, pitch = 0.3, -0.5
    turned = convert.tilt(state(tilt=[roll, pitch], imu=samples))
    assert turned
    q = turned.orientation
    assert math.atan2(2 * (q.w * q.x + q.y * q.z), 1 - 2 * (q.x**2 + q.y**2)) == pytest.approx(roll)
    assert math.asin(2 * (q.w * q.y - q.z * q.x)) == pytest.approx(pitch)
    assert math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y**2 + q.z**2)) == pytest.approx(0)
    assert convert.tilt(state(BARE)) is None


def test_walked_distance_turns_with_the_robot_and_grows_uncertain() -> None:
    walked = convert.Walked()
    walked.add(state(moved=[5.0, 5.0, math.pi / 2], now=10.0))  # it has walked before we came
    walked.add(state(moved=[5.0, 6.0, math.pi / 2], now=20.0))  # one meter ahead
    walked.restart()  # the guard counts from zero again
    walked.add(state(moved=[0.0, 0.0, 0.0], now=30.0))
    walked.add(state(moved=[0.0, 0.0, math.pi / 2], now=31.0))
    first = walked.odometry("odom", "base_link")
    walked.add(state(moved=[0.0, 1.0, math.pi / 2], now=33.0))
    second = walked.odometry("odom", "base_link")
    assert (walked.x, walked.y, walked.yaw) == pytest.approx((1.0, 1.0, math.pi / 2))
    assert second.twist.twist.linear.x == pytest.approx(0.5) and second.twist.twist.linear.y == pytest.approx(0)
    assert first.twist.twist.angular.z == pytest.approx(math.pi / 2)
    assert second.pose.covariance[0] > first.pose.covariance[0] > 0
    assert second.pose.covariance[35] > first.pose.covariance[35] > 0
    transform = convert.as_transform(second)
    assert transform.child_frame_id == "base_link" and transform.transform.translation.y == pytest.approx(1.0)


@pytest.mark.parametrize("roll, pitch, yaw", [(0.1, -0.2, 0.0), (-0.15, 0.1, 2.0), (0.0, 0.0, -3.0)])
def test_tilt_of_an_orientation(roll: float, pitch: float, yaw: float) -> None:
    (cr, sr), (cp, sp), (cy, sy) = ((math.cos(a / 2), math.sin(a / 2)) for a in (roll, pitch, yaw))
    q = Quaternion(
        x=sr * cp * cy - cr * sp * sy,
        y=cr * sp * cy + sr * cp * sy,
        z=cr * cp * sy - sr * sp * cy,
        w=cr * cp * cy + sr * sp * sy,
    )
    assert convert.roll_pitch(q) == pytest.approx((roll, pitch))


def test_a_pose_there_and_back() -> None:
    message = convert.commanded_pose(Pose(height=0.09, roll=0.1, pitch=-0.2))
    pose = convert.body_pose(message)
    assert pose and (pose.height, pose.roll, pose.pitch) == pytest.approx((0.09, 0.1, -0.2))
    for height in (0.0, math.nan):  # not filled in, or the one that commanded_pose gives before anybody asked
        message.pose.position.z = height
        pose = convert.body_pose(message)
        assert pose and pose.height is None and pose.roll == pytest.approx(0.1)
    message.pose.position.z = math.inf
    assert convert.body_pose(message) is None
    level = convert.commanded_pose(None)
    assert math.isnan(level.pose.position.z) and level.pose.orientation.w == 1.0


def test_no_orientation() -> None:
    assert convert.roll_pitch(Quaternion(x=0.0, y=0.0, z=0.0, w=0.0)) is None
    assert convert.roll_pitch(Quaternion(w=math.nan)) is None


@pytest.mark.parametrize("clockwise", [False, True])
def test_scan(clockwise: bool) -> None:
    count, step = 90, math.radians(4) * (-1 if clockwise else 1)
    first = math.pi if clockwise else -math.pi
    angles = first + step * np.arange(count)
    data = angles.astype("<f4").tobytes() + np.arange(count, dtype="<f4").tobytes()  # each distance tells its angle
    part = Part(kind="scan", **{"as": "raw"}, bytes=len(data), count=count, first_angle=first, step=step, seconds=0.089)
    scan, taken = convert.scan(part, data, 50.0, 10.0)
    found = scan.angle_min + scan.angle_increment * np.arange(count)
    assert scan.angle_increment > 0 and scan.angle_max == pytest.approx(found[-1])
    assert list(scan.ranges) == pytest.approx(list(found), abs=1e-5)
    # The ray that was measured first keeps its time.
    where = int(np.argmin(scan.intensities))
    assert taken + where * scan.time_increment == pytest.approx(50.0)


def test_pictures() -> None:
    lens = Lens(fx=450.0, fy=451.0, cx=320.0, cy=200.0, distortion=[0.1, 0.0, 0.0, 0.0, 0.0])
    part = Part(kind="depth", **{"as": "raw"}, bytes=24, width=4, height=3, lens=lens)
    image = convert.picture(part, bytes(range(24)))
    assert (image.encoding, image.step, image.is_bigendian) == ("16UC1", 8, 0) and bytes(image.data) == bytes(range(24))
    info = convert.camera_info(part, lens)
    assert (info.k[0], info.k[4], info.p[2], info.d[0], info.distortion_model) == (450, 451, 320, 0.1, "plumb_bob")
    more = lens.model_copy(update={"distortion": [0.1] * 8})
    assert convert.camera_info(part, more).distortion_model == "rational_polynomial"


def test_a_table_keeps_its_columns() -> None:
    kinds = {"x": ("f4", 1), "y": ("f4", 1), "mark": ("u1", 5), "when": ("f8", 1), "n": ("u2", 1)}
    rows = np.zeros(3, dtype=[(n, "<" + t, (c,)) if c > 1 else (n, "<" + t) for n, (t, c) in kinds.items()])
    rows["x"], rows["mark"], rows["when"], rows["n"] = [1, 2, 3], 7, 1e9, [4, 5, 6]
    columns = [Column(name=n, type=t, count=c) for n, (t, c) in kinds.items()]  # type: ignore[arg-type]
    part = Part(kind="features", **{"as": "table"}, bytes=rows.nbytes, rows=3, columns=columns)
    cloud = convert.table(part, rows.tobytes())
    assert cloud.point_step == rows.dtype.itemsize and cloud.width == 3 and len(cloud.data) == rows.nbytes
    read = point_cloud2.read_points(cloud, field_names=["x", "when", "n"])
    assert list(read["x"]) == [1, 2, 3] and list(read["n"]) == [4, 5, 6] and read["when"][0] == 1e9


def test_meters_in_the_diagnostics() -> None:
    given = {"now": 1.0, "up": 5.0, "load": 0.25, "cores": [0.25], "memory": [1, 4], "temperature": 61.5,
             "temperatures": {"cpu": 61.5}, "network": {}, "programs": {}, "slowed": True}  # fmt: skip
    meters = Meters.model_validate_json(json.dumps(given))
    lost = [0] * (len(NAMES) - 1) + [4]
    found = {s.name: s for s in convert.diagnostics(state(lost=lost), NAMES, {}, [], meters).status}
    computer = found["computer"]
    assert computer.level == DiagnosticStatus.WARN and "61.5 C" in computer.message
    values = {pair.key: pair.value for pair in computer.values}
    assert values["load"] == "0.25" and values["cores.0"] == "0.25" and values["temperatures.cpu"] == "61.5"
    assert {pair.key: pair.value for pair in found["guard"].values}[f"lost.{NAMES[-1]}"] == "4"
    assert "computer" not in {s.name for s in convert.diagnostics(state(), NAMES, {}, []).status}


def test_diagnostics() -> None:
    message = convert.diagnostics(state(), NAMES, {"scan": "", "camera": "not_installed"}, ["cmd_vel does nothing"])
    levels = {s.name: s.level for s in message.status}
    assert levels["guard"] == DiagnosticStatus.WARN and levels["sensor scan"] == DiagnosticStatus.OK
    assert levels["sensor camera"] == levels["bridge"] == DiagnosticStatus.WARN
    guard = message.status[0]
    assert {v.key: v.value for v in guard.values}["readings_failed"] == "3" and "lf_upper: " in guard.message
    assert "71.0" in next(s for s in message.status if s.name.startswith("temperature")).message
    serialize_message(message)
    worse = state(warnings=[{"code": "motor_off", "part": "lf_upper"}])
    assert convert.diagnostics(worse, NAMES, {}, []).status[0].level == DiagnosticStatus.ERROR
    assert convert.diagnostics(None, NAMES, {}, []).status[0].level == DiagnosticStatus.ERROR
