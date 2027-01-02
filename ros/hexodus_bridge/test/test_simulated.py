"""The bridge with the real guard and the simulated robot. ros/simulated.py starts it."""

import math
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from action_msgs.msg import GoalStatus
from control_msgs.action import FollowJointTrajectory, ParallelGripperCommand
from geometry_msgs.msg import PoseStamped, TwistStamped
from hexodus_bridge.convert import duration
from hexodus_msgs.action import Walk
from hexodus_msgs.msg import ControlState
from hexodus_msgs.srv import TakeControl
from nav_msgs.msg import Odometry
from sensor_msgs.msg import CameraInfo, CompressedImage, Image, Imu, JointState, LaserScan
from std_srvs.srv import Trigger
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

from conftest import Launched, Program, Repeated, speed
from hexodus_robot import paths, settings

pytestmark = pytest.mark.skipif("HEXODUS_SIMULATED" not in os.environ, reason="needs ros/simulated.py")


@pytest.fixture(scope="module")
def states(program: Program, tmp_path_factory: pytest.TempPathFactory) -> Iterator[list[ControlState]]:
    launched = Launched(tmp_path_factory.mktemp("bridge") / "log", "robot.launch.py")
    try:
        states = program.listen("control_state", ControlState, kept=True)
        program.until(lambda: states and states[-1].status != "not_known")
        program.driven = states
        yield states
    finally:
        code = launched.close()
        print(launched.log)
    assert code == 0 and "Traceback" not in launched.log


def trigger(program: Program, name: str) -> None:
    answer = program.call(Trigger, name)
    assert answer.success, f"{name}: {answer.message}"


def test_a_walk(states: list[ControlState], program: Program) -> None:
    joints, odom = program.listen("joint_states", JointState), program.listen("odom", Odometry)
    imu = program.listen("imu/data_raw", Imu)
    assert program.call(TakeControl, "take_control").ok
    trigger(program, "arm")
    trigger(program, "stand")
    program.until(lambda: states[-1].posture == "standing" and states[-1].status == "ready")
    names = set(settings.description(settings.load_joined()).joints)
    assert set().union(*(m.name for m in joints)) == names
    assert abs(sum(m.linear_acceleration.z for m in imu[-100:]) / 100 - 9.8) < 0.5

    walk = program.node.create_publisher(TwistStamped, "cmd_vel", 1)
    program.until(walk.get_subscription_count)
    begin, message = odom[-1], TwistStamped()
    message.twist.linear.x = 0.08
    with Repeated(program, walk, message):
        program.until(lambda: odom[-1].pose.pose.position.x - begin.pose.pose.position.x > 0.3)
    assert speed(begin, odom[-1]) < 0.09
    program.until(lambda: states[-1].status == "ready")  # silence stops it, and control stays
    assert states[-1].in_control
    program.forget(program.node.destroy_publisher, walk)

    goal, first = Walk.Goal(meters=0.2), odom[-1].pose.pose.position.x
    goal.velocity.linear.x = 0.1
    handle = program.send_goal(Walk, "walk", goal)
    assert handle.accepted
    done = program.wait(handle.get_result_async())
    assert done.status == GoalStatus.STATUS_SUCCEEDED, done.result.error_string
    assert done.result.gone == pytest.approx(0.2, abs=0.005)
    program.until(lambda: states[-1].status == "ready")
    assert odom[-1].pose.pose.position.x - first == pytest.approx(0.2, abs=0.01)

    lift = program.node.create_publisher(PoseStamped, "cmd_pose", 1)
    program.until(lift.get_subscription_count)
    pose = PoseStamped()
    pose.header.stamp, pose.header.frame_id = program.now(), "base_link"
    pose.pose.position.z, pose.pose.orientation.w = 0.110, 1.0
    told = program.listen("commanded_pose", PoseStamped, kept=True)
    program.until(lambda: told)
    assert math.isnan(told[-1].pose.position.z), "nobody has asked for a height"
    knee = [p for m in joints for n, p in zip(m.name, m.position, strict=True) if n == "lm_upper"][-1]
    lift.publish(pose)
    program.until(lambda: any(abs(p - knee) > 0.1 for m in joints[-5:] for n, p in zip(m.name, m.position, strict=True)
                           if n == "lm_upper"))  # fmt: skip
    pose.header.stamp, pose.pose.position.z = program.now(), 0.0
    pose.pose.orientation.x, pose.pose.orientation.w = math.sin(0.03), math.cos(0.03)
    lift.publish(pose)
    program.until(lambda: told[-1].pose.orientation.x > 0.02)
    assert told[-1].pose.position.z == pytest.approx(0.110), "tilt alone keeps the height"


def test_the_limb_and_the_gripper(states: list[ControlState], program: Program) -> None:
    def send(kind: Any, name: str, goal: Any) -> Any:
        handle = program.send_goal(kind, name, goal)
        assert handle.accepted
        return program.wait(handle.get_result_async())

    names = ["limb_yaw", "limb_shoulder", "limb_elbow", "limb_wrist", "limb_roll"]
    points = [
        JointTrajectoryPoint(positions=positions, time_from_start=duration(t))
        for t, positions in ((2.0, [0.0, 0.92, -1.55, -1.05, 0.0]), (4.0, [0.5, 0.6, -1.2, -1.0, 0.3]))
    ]
    goal = FollowJointTrajectory.Goal(trajectory=JointTrajectory(joint_names=names, points=points))
    done = send(FollowJointTrajectory, "limb_controller/follow_joint_trajectory", goal)
    assert done.status == GoalStatus.STATUS_SUCCEEDED, done.result.error_string
    commanded, measured = program.transform("base_link", "gripper_tip"), program.listen("joint_states", JointState)
    assert math.atan2(commanded.translation.y, commanded.translation.x) > 0.2
    program.until(lambda: any("limb_yaw" in m.name for m in measured))
    yaw = next(m.position[m.name.index("limb_yaw")] for m in measured if "limb_yaw" in m.name)
    assert abs(yaw - 0.5) < 0.1

    grip = ParallelGripperCommand.Goal(command=JointState(name=["gripper"], position=[0.7]))
    opened = send(ParallelGripperCommand, "gripper_controller/gripper_cmd", grip)
    assert opened.status == GoalStatus.STATUS_SUCCEEDED and opened.result.reached_goal
    assert abs(opened.result.state.position[0] - 0.7) < 0.1


def test_the_sensors(states: list[ControlState], program: Program) -> None:
    scans, small = (
        program.listen("scan", LaserScan),
        program.listen("camera/color/image_raw/compressed", CompressedImage),
    )
    color, depth = program.listen("camera/color/image_raw", Image), program.listen("camera/depth/image_raw", Image)
    lens = program.listen("camera/color/camera_info", CameraInfo)
    program.until(lambda: all(len(m) > 5 for m in (scans, small, color, depth, lens)))
    seen = [r for r in scans[-1].ranges if math.isfinite(r)]
    assert len(seen) > 50 and all(0.02 < r < 20 for r in seen)
    assert bytes(small[-1].data).startswith(b"\xff\xd8") and small[-1].format == "jpeg"
    assert color[-1].encoding == "rgb8" and len(set(bytes(color[-1].data))) > 20
    assert depth[-1].encoding == "16UC1" and len(depth[-1].data) == depth[-1].step * depth[-1].height
    assert lens[-1].k[0] > 100 and (lens[-1].width, lens[-1].height) == (color[-1].width, color[-1].height)


def test_navigation(states: list[ControlState], program: Program, tmp_path: Path) -> None:
    """Nav2 and slam_toolbox with a robot that slips, on the real steps of its legs."""
    nav2 = pytest.importorskip("nav2_msgs.action", reason="the programs of the examples are not installed")
    odom = program.listen("odom", Odometry)
    launched = Launched(tmp_path / "log", "navigation.launch.py")
    try:
        program.until(lambda: launched.log.count("Managed nodes are active") == 2)
        start = odom[-1].pose.pose.position
        goal = nav2.NavigateToPose.Goal(pose=PoseStamped())
        goal.pose.header.frame_id = "base_link"
        goal.pose.header.stamp = program.now(ago=0.3)
        goal.pose.pose.position.x, goal.pose.pose.position.y, goal.pose.pose.orientation.w = 0.4, 0.4, 1.0
        handle = program.send_goal(nav2.NavigateToPose, "navigate_to_pose", goal)
        assert handle.accepted
        assert program.wait(handle.get_result_async()).status == GoalStatus.STATUS_SUCCEEDED
        end = odom[-1].pose.pose.position
        assert 0.4 < math.hypot(end.x - start.x, end.y - start.y) < 0.75
        program.until(lambda: states[-1].status == "ready")
    finally:
        launched.close()
        print(launched.log)


def test_the_program_of_the_tutorial(states: list[ControlState], program: Program, tmp_path: Path) -> None:
    trigger(program, "lie_down")
    program.until(lambda: states[-1].posture == "lying" and not states[-1].in_control)
    odom = program.listen("odom", Odometry)
    page = (paths.TREE / "docs/tutorials/ros.md").read_text(encoding="utf-8")
    file = tmp_path / "curve.py"
    file.write_text(page.partition("```python curve.py\n")[2].partition("```")[0])
    with subprocess.Popen([sys.executable, str(file)]) as curve:
        try:
            program.until(lambda: curve.poll() is not None)
        finally:
            curve.kill()
    assert curve.returncode == 0
    assert states[-1].posture == "lying"
    walked = odom[-1].pose.pose.position, odom[0].pose.pose.position
    assert math.dist((walked[0].x, walked[0].y), (walked[1].x, walked[1].y)) > 0.2
    for service, kind in (("take_control", TakeControl), ("arm", Trigger), ("stand", Trigger)):
        program.call(kind, service)
    program.until(lambda: states[-1].posture == "standing" and states[-1].status == "ready")


def test_the_way_down(states: list[ControlState], program: Program) -> None:
    trigger(program, "lie_down")
    program.until(lambda: states[-1].posture == "lying" and not states[-1].in_control)
    assert program.call(TakeControl, "take_control").ok
    program.driven = []  # from here on it is right that it stops
    trigger(program, "stop")
    program.until(lambda: states[-1].status == "stopped")
    refused = program.call(TakeControl, "take_control")
    assert not refused.ok and refused.reason.startswith("stopped: ")
