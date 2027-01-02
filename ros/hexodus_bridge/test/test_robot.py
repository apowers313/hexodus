"""The launched bridge between a ROS program and the simulated robot: every name of section 12.1, and what may
not happen."""

import json
import math
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from action_msgs.msg import GoalStatus
from control_msgs.action import FollowJointTrajectory, ParallelGripperCommand
from diagnostic_msgs.msg import DiagnosticArray
from geometry_msgs.msg import PoseStamped, TwistStamped
from hexodus_msgs.action import Walk
from hexodus_msgs.msg import ControlState
from hexodus_msgs.srv import TakeControl
from nav_msgs.msg import Odometry
from rcl_interfaces.msg import Parameter, ParameterType, ParameterValue
from rcl_interfaces.srv import SetParameters
from rclpy.time import Time
from sensor_msgs.msg import (
    BatteryState,
    CameraInfo,
    CompressedImage,
    Image,
    Imu,
    JointState,
    Joy,
    LaserScan,
    PointCloud2,
)
from std_msgs.msg import String
from std_srvs.srv import Trigger
from tf2_msgs.msg import TFMessage
from tf2_ros import Buffer, TransformListener
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

from conftest import Launched, Program, Repeated, wait_until
from hexodus.path import WITHIN
from hexodus_robot.sim.board import Gamepad
from simulated import HEIGHT, WIDTH, SimulatedRobot

FOLLOW = "limb_controller/follow_joint_trajectory"
GRIP = "gripper_controller/gripper_cmd"


@pytest.fixture(scope="module")
def bridge(robot: SimulatedRobot, program: Program, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Launched]:
    launched = Launched(tmp_path_factory.mktemp("log") / "launch.log", "robot.launch.py")
    try:
        states = program.listen("control_state", ControlState, kept=True)
        wait_until(lambda: states and states[-1].status != "not_known")
        yield launched
    finally:
        code = launched.close()
        print(launched.log)
    assert code == 0, "it ends in good order"
    assert "Traceback" not in launched.log


@pytest.fixture
def ready(bridge: Launched, robot: SimulatedRobot, program: Program) -> dict[str, Any]:
    """The ROS programs are in control, and the robot is armed and stands. Gives the wish that it keeps at rest."""
    states = program.got["control_state"]
    robot.leave()
    wait_until(lambda: not states[-1].in_control)
    taken = program.call(TakeControl, "take_control", name="test")
    assert taken.ok, taken.reason
    assert program.call(Trigger, "arm").success and program.call(Trigger, "stand").success
    wait_until(lambda: robot.status == "ready" and states[-1].status == "ready")
    robot.wishes.clear()
    return robot.state["wish"]


def trajectory(points: list[tuple[float, list[float]]], names: list[str]) -> FollowJointTrajectory.Goal:
    goal = FollowJointTrajectory.Goal(trajectory=JointTrajectory(joint_names=names))
    for seconds, positions in points:
        point = JointTrajectoryPoint(positions=positions)
        point.time_from_start.sec, point.time_from_start.nanosec = int(seconds), int(seconds % 1 * 1e9)
        goal.trajectory.points.append(point)
    return goal


def falls_quiet(robot: SimulatedRobot, told: Callable[[], object], seconds: float) -> None:
    """Waits until something has stayed the same for so long."""

    def same() -> bool:
        before = told()
        robot.pause(seconds)
        return told() == before

    wait_until(same)


@pytest.fixture(scope="module")
def cmd_vel(program: Program, bridge: Launched) -> Any:
    publisher = program.node.create_publisher(TwistStamped, "cmd_vel", 1)
    wait_until(lambda: publisher.get_subscription_count() > 0)
    return publisher


def forward(speed: float) -> TwistStamped:
    message = TwistStamped()
    message.twist.linear.x = speed
    return message


# ---------------------------------------------------------------- what the robot tells


def test_state_topics(ready: dict[str, Any], robot: SimulatedRobot, program: Program) -> None:
    joints, commanded = program.listen("joint_states", JointState), program.listen("commanded_joint_states", JointState)
    tilt = program.listen("imu/data", Imu)
    begun, imu, odom = time.time(), program.listen("imu/data_raw", Imu), program.listen("odom", Odometry)
    battery = program.listen("battery_state", BatteryState, kept=True)
    joy, tell = program.listen("joy", Joy), program.listen("diagnostics", DiagnosticArray)
    wait_until(lambda: len(joints) > 60 and battery and tell and tilt and len(imu) > 100 and len(odom) > 30)
    robot.sim.board.gamepad = Gamepad(buttons=1)
    wait_until(lambda: joy and any(joy[-1].buttons))
    robot.sim.board.gamepad = None
    assert list(joy[-1].buttons)[:2] == [1, 0]

    everything = set(robot.names)
    assert set().union(*(m.name for m in joints)) == everything, "each joint is read in turn"
    assert max(len(m.name) for m in joints[3:]) < len(everything), "only what was read in this round"
    assert set(commanded[-1].name) == everything
    stamps = [m.header.stamp.sec + m.header.stamp.nanosec * 1e-9 for m in imu]
    assert stamps == sorted(stamps) and begun < stamps[-1] <= time.time()
    assert imu[-1].orientation_covariance[0] == -1 and imu[-1].header.frame_id == "imu_link"
    assert odom[-1].header.frame_id == "odom" and odom[-1].child_frame_id == "base_link"
    assert battery[-1].voltage == pytest.approx(robot.state["battery"]["voltage"], abs=0.1)
    assert tilt[-1].orientation.w == pytest.approx(1, abs=0.001) and tilt[-1].header.frame_id == "imu_link"
    notes = {s.name: s for s in tell[-1].status}
    assert notes.keys() >= {"guard", "bridge", "computer", "sensor scan", "sensor camera"}
    assert notes["sensor camera"].message == "Not asked, because nobody listens."


def test_description_and_transforms(bridge: Launched, robot: SimulatedRobot, program: Program) -> None:
    description = program.listen("robot_description", String, kept=True)
    buffer = Buffer()
    listener = TransformListener(buffer, program.node)
    wait_until(lambda: description)
    assert "gripper_tip" in description[-1].data
    for link in ("lidar_link", "camera_color", "gripper_tip", "gripper_right_link", "lf_foot"):
        wait_until(lambda link=link: buffer.can_transform("odom", link, Time()))
    program.forget(listener.unregister)


def test_sensors_are_asked_only_while_somebody_listens(
    bridge: Launched, robot: SimulatedRobot, program: Program
) -> None:
    falls_quiet(robot, lambda: robot.sensors.asked["camera"], 0.5)
    scan = program.listen("scan", LaserScan)
    color, small = (
        program.listen("camera/color/image_raw", Image),
        program.listen("camera/color/image_raw/compressed", CompressedImage),
    )
    depth, table = program.listen("camera/depth/image_raw", Image), program.listen("camera/features", PointCloud2)
    info, depth_info = (
        program.listen("camera/color/camera_info", CameraInfo),
        program.listen("camera/depth/camera_info", CameraInfo),
    )
    wait_until(lambda: all(len(m) > 5 for m in (scan, color, small, depth, table, info, depth_info)))

    def at(angle: float) -> float:
        return scan[-1].ranges[round((angle - scan[-1].angle_min) / scan[-1].angle_increment) % 360]

    assert scan[-1].header.frame_id == "lidar_link" and math.isnan(at(3.1))
    assert (at(0.0), at(math.pi / 2), at(-math.pi / 2)) == pytest.approx((2.0, 1.0, 5.0)), "ahead, left, right"
    assert color[-1].encoding == "rgb8" and bytes(color[-1].data[3 * WIDTH - 3 : 3 * WIDTH]) == bytes([200, 40, 40])
    assert depth[-1].encoding == "16UC1" and depth[-1].step == 2 * WIDTH and depth[-1].height == HEIGHT
    assert int.from_bytes(depth[-1].data[-2:], "little") == 1234
    assert small[-1].format == "jpeg" and bytes(small[-1].data).startswith(b"\xff\xd8")
    assert [f.name for f in table[-1].fields] == ["x", "id"] and table[-1].width == 3
    assert info[-1].k[0] == 450 and info[-1].header.frame_id == "camera_color"

    def together() -> int:  # color, depth and both infos of one exposure carry one time
        some = (color, depth, info, depth_info)
        return len(
            set.intersection(*({(m.header.stamp.sec, m.header.stamp.nanosec) for m in list(one)} for one in some))
        )

    wait_until(lambda: together() >= 4)  # a busy computer may lose a picture of one and not of the other
    pictures = [(m.header.stamp.sec, m.header.stamp.nanosec) for m in info]
    assert len(pictures) == len(set(pictures)), "one camera_info for each picture"

    for topic in list(program.got):
        if topic.startswith("camera"):
            for subscription in list(program.node.subscriptions):
                if subscription.topic_name == f"/{topic}":
                    program.forget(program.node.destroy_subscription, subscription)
    falls_quiet(robot, lambda: robot.sensors.asked["camera"], 0.7)


def test_the_lens_alone(bridge: Launched, robot: SimulatedRobot, program: Program) -> None:
    """Programs for calibration read camera_info and no picture."""
    for name in ("color", "depth"):
        info = program.listen(f"camera/{name}/camera_info", CameraInfo)
        wait_until(lambda info=info: len(info) > 3)
        assert info[-1].k[0] == 450
        for subscription in [s for s in program.node.subscriptions if s.topic_name.endswith("/camera_info")]:
            program.forget(program.node.destroy_subscription, subscription)


# ---------------------------------------------------------------- control


def test_control_by_services(bridge: Launched, robot: SimulatedRobot, program: Program) -> None:
    robot.lie_down()
    states = program.got["control_state"]
    wait_until(lambda: not states[-1].in_control)
    answer = program.call(Trigger, "arm")
    assert not answer.success and answer.message.startswith("no_lease: ")

    robot.take_over()
    wait_until(lambda: states[-1].holder_name == "Desktop")
    refused = program.call(TakeControl, "take_control", name="walker")
    assert (refused.ok, refused.holder) == (False, "page Desktop") and refused.reason.startswith("held_by_other: ")
    robot.page.do("release")

    assert not program.call(TakeControl, "take_control", name="x" * 41).ok
    assert program.call(TakeControl, "take_control", name="walker").ok
    wait_until(lambda: states[-1].in_control and states[-1].holder_name == "walker")
    assert program.call(Trigger, "arm").success and program.call(Trigger, "stand").success
    wait_until(lambda: states[-1].posture == "standing" and states[-1].status == "ready")
    robot.pause(4)
    assert states[-1].in_control, "at rest `keep` holds control for longer than 3 s"
    assert program.call(Trigger, "lie_down").success
    wait_until(lambda: not states[-1].in_control and states[-1].last_end_reason == "lay_down")

    assert program.call(TakeControl, "take_control").ok
    assert program.call(Trigger, "release_control").success
    wait_until(lambda: states[-1].last_end_reason == "released")
    assert program.call(Trigger, "stop").success, "nobody needs control for a stop"
    wait_until(lambda: states[-1].status == "stopped" and states[-1].last_stop_kind == "ros")
    refused = program.call(TakeControl, "take_control")
    assert not refused.ok and refused.reason.startswith("stopped: ")
    names = {name for name, _ in program.node.get_service_names_and_types()}
    assert not {n for n in names if "clear" in n or "motors" in n}


@pytest.mark.parametrize("end, why", [("stop", "the robot was stopped"), ("take_over", "control was lost")])
def test_a_wait_for_a_robot_that_can_no_longer_do_it_ends_at_once(
    ready: dict[str, Any], robot: SimulatedRobot, program: Program, end: str, why: str
) -> None:
    program.driven = program.got["control_state"]
    try:
        program.until(lambda: program.driven[-1].in_control)
        begun = robot.round
        if end == "stop":
            robot.press_stop()
        else:
            robot.take_over()
        with pytest.raises(AssertionError, match=f"it cannot happen any more: {why}"):
            program.until(lambda: False)
        assert robot.round - begun < 300, "seconds, not the time after which a test hangs"
    finally:
        program.driven = []


def test_walking_by_cmd_vel(ready: dict[str, Any], robot: SimulatedRobot, program: Program, cmd_vel: Any) -> None:
    states, odom = program.got["control_state"], program.listen("odom", Odometry)
    wait_until(lambda: odom)
    start, begun = odom[-1].pose.pose.position.x, robot.round - 2  # the message may be older
    with Repeated(program, cmd_vel, forward(0.1)):
        wait_until(lambda: odom[-1].pose.pose.position.x - start > 0.1)
        wait_until(lambda: states[-1].status == "moving" and abs(odom[-1].twist.twist.linear.x - 0.1) < 0.05)
    wait_until(lambda: states[-1].status == "ready")
    assert states[-1].in_control, "silence on cmd_vel stops the robot and keeps control"
    assert odom[-1].pose.pose.position.x - start < 0.1 * (robot.round - begun) / 30
    # Nothing goes on by itself.
    robot.wishes.clear()
    robot.pause(0.5)
    assert robot.wishes and not any(any(w["velocity"]) for w in robot.wishes)


def test_the_gait_of_a_walk_and_of_cmd_vel(
    ready: dict[str, Any], robot: SimulatedRobot, program: Program, cmd_vel: Any, bridge: Launched
) -> None:
    result(program, program.send_goal(Walk, "walk", walk(steps=1, gait="wave")))
    assert {w.get("gait") for w in robot.wishes if "until" in w} == {"wave"}

    def choose(name: str) -> None:
        value = ParameterValue(type=ParameterType.PARAMETER_STRING, string_value=name)
        gait = Parameter(name="gait", value=value)
        answer = program.call(SetParameters, "hexodus_bridge/set_parameters", parameters=[gait])
        assert answer.results[0].successful

    with Repeated(program, cmd_vel, forward(0.1)):
        wait_until(lambda: any(any(w["velocity"]) and "until" not in w and "gait" not in w for w in robot.wishes))
        choose("tripod")
        wait_until(lambda: any(w.get("gait") == "tripod" for w in robot.wishes))
        choose("gallop")
        wait_until(lambda: 'cmd_vel was dropped. This robot has no gait "gallop"' in bridge.log)
        choose("")


@pytest.mark.parametrize("ago", [0.8, 0.4, -5.0])
def test_cmd_vel_with_a_wrong_time_is_dropped(
    ready: dict[str, Any], robot: SimulatedRobot, program: Program, cmd_vel: Any, bridge: Launched, ago: float
) -> None:
    with Repeated(program, cmd_vel, forward(0.1), ago):
        when = r"\d\.\d s in the future" if ago < 0 else r"\d\.\d+ s old, more than 0\.3 s"
        wait_until(lambda: re.search(rf"its time stamp is {when}\. Are the clocks", bridge.log))
        robot.pause(0.5)
    assert all(wish == ready for wish in robot.wishes)


def test_two_programs_on_cmd_vel_are_both_refused(
    ready: dict[str, Any], robot: SimulatedRobot, program: Program, cmd_vel: Any, bridge: Launched
) -> None:
    def moving() -> bool:
        return any(any(w["velocity"]) for w in robot.wishes)

    second = program.node.create_publisher(TwistStamped, "cmd_vel", 1)
    wait_until(lambda: second.get_subscription_count() > 0)
    with Repeated(program, cmd_vel, forward(0.1)):
        wait_until(moving)  # one that is silent disturbs nobody
        with Repeated(program, second, forward(0.1)):
            wait_until(lambda: "2 programs send it" in bridge.log)

            def still() -> bool:
                robot.wishes.clear()
                robot.pause(0.7)
                return not moving()

            wait_until(still)
        wait_until(moving)
    program.forget(program.node.destroy_publisher, second)


TELEOP = """
import rclpy, time
from geometry_msgs.msg import TwistStamped
rclpy.init()
node = rclpy.create_node("teleop")
publisher = node.create_publisher(TwistStamped, "cmd_vel", 1)
while True:
    message = TwistStamped()
    message.header.stamp = node.get_clock().now().to_msg()
    message.twist.linear.x = 0.05
    publisher.publish(message)
    time.sleep(0.05)
"""


def test_a_killed_teleop_starts_again(ready: dict[str, Any], robot: SimulatedRobot, program: Program) -> None:
    for _ in range(2):  # ROS takes the first for alive for a long time
        robot.wishes.clear()
        teleop = subprocess.Popen([sys.executable, "-c", TELEOP])
        try:
            wait_until(lambda: any(any(w["velocity"]) for w in robot.wishes))
        finally:
            teleop.kill()
            teleop.wait()


def test_a_second_take_disturbs_nobody(ready: dict[str, Any], robot: SimulatedRobot, program: Program) -> None:
    goal = trajectory([(1.5, [0.4])], ["limb_yaw"])
    handle = program.send_goal(FollowJointTrajectory, FOLLOW, goal)
    wait_until(lambda: robot.wishes and robot.wishes[-1] != ready)
    assert program.call(TakeControl, "take_control", name="another program").ok
    status, found = result(program, handle)
    assert status == GoalStatus.STATUS_SUCCEEDED, found.error_string


def test_cmd_vel_without_control(robot: SimulatedRobot, program: Program, cmd_vel: Any, bridge: Launched) -> None:
    robot.leave()
    with Repeated(program, cmd_vel, forward(0.1)):
        wait_until(lambda: "cmd_vel does nothing: no_lease" in bridge.log)
        assert program.call(TakeControl, "take_control").ok  # taking control arms nothing
        robot.pause(0.5)
        assert not any(any(w["velocity"]) for w in robot.wishes)


def test_pose(ready: dict[str, Any], robot: SimulatedRobot, program: Program, bridge: Launched) -> None:
    publisher = program.node.create_publisher(PoseStamped, "cmd_pose", 1)
    wait_until(lambda: publisher.get_subscription_count() > 0)
    message = PoseStamped()
    message.header.stamp = program.now()
    message.pose.position.z, message.pose.orientation.x = 0.09, math.sin(0.05)
    message.pose.orientation.w = math.cos(0.05)
    publisher.publish(message)
    wait_until(lambda: robot.wishes and robot.wishes[-1] != ready)
    assert robot.wishes[-1]["pose"] == pytest.approx({"height": 0.09, "roll": 0.1, "pitch": 0.0})
    message.header.stamp, message.pose.position.z = program.now(), 0.5
    publisher.publish(message)
    wait_until(lambda: "outside_limits" in bridge.log and "height" in bridge.log)
    message.header.stamp, message.pose.position.z = program.now(), 0.0
    message.pose.orientation.x = 0.0
    message.pose.orientation.w = 1.0
    publisher.publish(message)
    wait_until(lambda: robot.wishes[-1]["pose"]["roll"] == 0)
    assert robot.wishes[-1]["pose"]["height"] == pytest.approx(0.09), "tilt alone keeps the height"


# ---------------------------------------------------------------- actions


def result(program: Program, handle: Any) -> tuple[int, Any]:
    answer = program.wait(handle.get_result_async())
    return answer.status, answer.result


def test_a_path_of_the_limb_while_walking(
    ready: dict[str, Any], robot: SimulatedRobot, program: Program, cmd_vel: Any
) -> None:
    names, feedback = ["limb_yaw", "limb_elbow"], list[Any]()
    goal = trajectory([(1.0, [0.5, -0.5]), (2.0, [0.0, -0.5])], names)
    with Repeated(program, cmd_vel, forward(0.05)):
        handle = program.send_goal(FollowJointTrajectory, FOLLOW, goal, feedback.append)
        assert handle.accepted
        status, found = result(program, handle)
    assert (status, found.error_code) == (GoalStatus.STATUS_SUCCEEDED, 0), found.error_string
    both = [w for w in robot.wishes if w["joints"]["limb_yaw"] > 0.01 and any(w["velocity"])]
    assert len(both) > 30, "one wish holds path and speed"
    assert robot.q("limb_elbow") == pytest.approx(-0.5, abs=0.01)
    assert max(w["joints"]["limb_yaw"] for w in robot.wishes) == pytest.approx(0.5, abs=0.04)
    assert 15 <= len(feedback) <= 26 and all(w["within"] == pytest.approx(WITHIN) for w in both)
    assert list(feedback[5].feedback.joint_names) == names and abs(feedback[5].feedback.error.positions[0]) < 0.2


Goals = Callable[[], FollowJointTrajectory.Goal]
R = FollowJointTrajectory.Result


def old() -> FollowJointTrajectory.Goal:
    goal = trajectory([(1.0, [0.1])], ["limb_yaw"])
    goal.trajectory.header.stamp.sec = 1000
    return goal


@pytest.mark.parametrize(
    "goal, code, text",
    [
        (
            lambda: trajectory([(0.1, [1.5])], ["limb_yaw"]),
            R.INVALID_GOAL,
            "limb_yaw would have to turn",
        ),
        (lambda: trajectory([(9.0, [2.5])], ["limb_yaw"]), R.INVALID_GOAL, "outside_limits: limb_yaw cannot go to 2.5"),
        (lambda: trajectory([(1.0, [0.1])], ["lf_hip"]), R.INVALID_JOINTS, "lf_hip"),
        (lambda: trajectory([(1.0, [0.1, 0.1])], ["limb_yaw", "limb_yaw"]), R.INVALID_JOINTS, "twice"),
        (lambda: trajectory([(1.0, [0.1]), (1.0, [0.2])], ["limb_yaw"]), R.INVALID_GOAL, "times of a path"),
        (lambda: trajectory([(1.0, [])], ["limb_yaw"]), R.INVALID_GOAL, "one position for each joint"),
        (lambda: trajectory([(1.0, [math.nan])], ["limb_yaw"]), R.INVALID_GOAL, "not a number"),
        (lambda: trajectory([], ["limb_yaw"]), R.INVALID_GOAL, "no points"),
        (old, R.OLD_HEADER_TIMESTAMP, "clocks"),
    ],
)
def test_a_bad_path_never_starts(
    ready: dict[str, Any], robot: SimulatedRobot, program: Program, goal: Goals, code: int, text: str
) -> None:
    status, found = result(program, program.send_goal(FollowJointTrajectory, FOLLOW, goal()))
    assert status == GoalStatus.STATUS_ABORTED and found.error_code == code and text in found.error_string
    assert all(wish == ready for wish in robot.wishes)


def test_a_stop_ends_both_actions_for_good(ready: dict[str, Any], robot: SimulatedRobot, program: Program) -> None:
    limb = program.send_goal(FollowJointTrajectory, FOLLOW, trajectory([(5.0, [1.0])], ["limb_roll"]))
    goal = ParallelGripperCommand.Goal(command=JointState(position=[0.7], velocity=[0.1]))
    gripper = program.send_goal(ParallelGripperCommand, GRIP, goal)
    before = robot.q("gripper")
    wait_until(lambda: robot.q("limb_roll") > 0.05 and robot.q("gripper") != before)
    robot.press_stop()
    status, found = result(program, limb)
    assert status == GoalStatus.STATUS_ABORTED and found.error_string.startswith("stopped: ")
    assert result(program, gripper)[0] == GoalStatus.STATUS_ABORTED
    assert not program.send_goal(FollowJointTrajectory, FOLLOW, trajectory([(1.0, [0.0])], ["limb_roll"])).accepted
    robot.leave()  # cleared by a person
    assert program.call(TakeControl, "take_control").ok and program.call(Trigger, "arm").success
    at = robot.q("limb_roll")
    robot.pause(1)
    assert robot.q("limb_roll") == at, "control again: the old path does not go on"


def test_cancel(ready: dict[str, Any], robot: SimulatedRobot, program: Program) -> None:
    handle = program.send_goal(FollowJointTrajectory, FOLLOW, trajectory([(5.0, [1.5])], ["limb_wrist"]))
    wait_until(lambda: robot.q("limb_wrist") > 0.1)
    program.wait(handle.cancel_goal_async())
    assert result(program, handle)[0] == GoalStatus.STATUS_CANCELED
    falls_quiet(robot, lambda: robot.q("limb_wrist"), 0.5)
    assert robot.q("limb_wrist") < 1.45


def test_a_cancel_is_never_a_failure(ready: dict[str, Any], robot: SimulatedRobot, program: Program) -> None:
    """The cancellation crosses two threads. `bridge` looks for tracebacks at the end."""
    goal, found = trajectory([(5.0, [1.0])], ["limb_roll"]), set[tuple[int, str]]()
    for number in range(300):
        handle = program.send_goal(FollowJointTrajectory, FOLLOW, goal)
        time.sleep(number % 4 * 0.01)
        program.wait(handle.cancel_goal_async())
        status, why = result(program, handle)
        found.add((status, why.error_string))
    assert {status for status, _ in found} == {GoalStatus.STATUS_CANCELED}, found


def test_a_newer_goal_takes_the_place_of_the_older(
    ready: dict[str, Any], robot: SimulatedRobot, program: Program
) -> None:
    first = program.send_goal(FollowJointTrajectory, FOLLOW, trajectory([(5.0, [-1.5])], ["limb_shoulder"]))
    wait_until(lambda: robot.q("limb_shoulder") < -0.1)
    second = program.send_goal(FollowJointTrajectory, FOLLOW, trajectory([(0.5, [0.0])], ["limb_shoulder"]))
    assert result(program, first)[0] == GoalStatus.STATUS_ABORTED
    program.wait(first.cancel_goal_async())  # too late, and not about the second
    assert result(program, second)[0] == GoalStatus.STATUS_SUCCEEDED
    assert robot.q("limb_shoulder") == pytest.approx(0.0, abs=0.01)


def test_the_result_is_what_was_measured(ready: dict[str, Any], robot: SimulatedRobot, program: Program) -> None:
    yaw = robot.q("limb_yaw")
    goal = trajectory([(0.5, [yaw + 0.2])], ["limb_yaw"])
    goal.goal_time_tolerance.sec = 1
    robot.sim.hardware.fault("joint-blocked", "limb_yaw")
    try:
        status, found = result(program, program.send_goal(FollowJointTrajectory, FOLLOW, goal))
    finally:
        robot.sim.hardware.clear("joint-blocked", "limb_yaw")
    assert status == GoalStatus.STATUS_ABORTED and found.error_code == R.GOAL_TOLERANCE_VIOLATED
    assert re.search(r"limb_yaw is 0\.(19|20)\d rad off", found.error_string)


def walk(
    meters: float = 0.0, radians: float = 0.0, steps: int = 0, x: float = 0.1, turn: float = 0.0, gait: str = ""
) -> Walk.Goal:
    goal = Walk.Goal(meters=meters, radians=radians, steps=steps, gait=gait)
    goal.velocity.linear.x, goal.velocity.angular.z = x, turn
    return goal


def test_walks_with_an_end_of_their_own(ready: dict[str, Any], robot: SimulatedRobot, program: Program) -> None:
    feedback = list[Any]()
    status, found = result(program, program.send_goal(Walk, "walk", walk(meters=0.1), feedback.append))
    assert (status, found.error_string) == (GoalStatus.STATUS_SUCCEEDED, "")
    assert (found.gone, found.x, found.y) == pytest.approx((0.1, 0.1, 0), abs=0.01), "measured, so not exact"
    assert found.by == "lidar"
    assert feedback and 0 <= feedback[0].feedback.gone < 0.1
    _, found = result(program, program.send_goal(Walk, "walk", walk(radians=0.3, x=0.0, turn=-0.5)))
    assert found.turn == pytest.approx(-0.3, abs=0.02)
    status, found = result(program, program.send_goal(Walk, "walk", walk(steps=2)))
    assert status == GoalStatus.STATUS_SUCCEEDED and round(found.gone) == 2
    wait_until(lambda: program.got["control_state"][-1].status == "ready")
    assert program.got["control_state"][-1].in_control


@pytest.mark.parametrize(
    "goal, text",
    [
        (walk(), "one of meters, radians, steps"),
        (walk(meters=1.0, steps=1), "one of meters, radians, steps"),
        (walk(meters=-1.0), "more than 0"),
        (walk(meters=math.nan), "not nan"),
        (walk(meters=math.inf), "not inf"),
        (walk(radians=1.0), "give turn"),
        (walk(steps=1, gait="gallop"), 'no gait "gallop". It has wave, ripple, tripod'),
        (walk(meters=61.0), "outside_limits: That is too far for one walk: at this speed at most 60 meters"),
    ],
)
def test_a_walk_that_makes_no_sense(
    ready: dict[str, Any], robot: SimulatedRobot, program: Program, goal: Walk.Goal, text: str
) -> None:
    status, found = result(program, program.send_goal(Walk, "walk", goal))
    assert status == GoalStatus.STATUS_ABORTED and text in found.error_string
    assert all(wish == ready for wish in robot.wishes)


@pytest.mark.parametrize("why", ["stopped", "taken_over", "canceled", "replaced"])
def test_a_walk_that_ends_early_says_how_far_it_came(
    ready: dict[str, Any], robot: SimulatedRobot, program: Program, cmd_vel: Any, why: str
) -> None:
    handle = program.send_goal(Walk, "walk", walk(meters=5.0))
    wait_until(lambda: robot.status == "moving" and 0.03 < robot.state.get("walked", {}).get("gone", 0) < 1)
    match why:
        case "stopped":
            robot.press_stop()
        case "taken_over":
            robot.take_over()
        case "canceled":
            program.wait(handle.cancel_goal_async())
        case _:
            message = forward(0.05)
            message.header.stamp = program.now()
            cmd_vel.publish(message)
    status, found = result(program, handle)
    assert status == (GoalStatus.STATUS_CANCELED if why == "canceled" else GoalStatus.STATUS_ABORTED)
    said = {"canceled": "The goal was canceled", "replaced": "A cmd_vel took its place"}.get(why, f"{why}: ")
    assert found.error_string.startswith(said)
    assert 0.02 < found.gone < 5 and found.x == pytest.approx(found.gone, abs=0.01)


def test_gripper(ready: dict[str, Any], robot: SimulatedRobot, program: Program) -> None:
    def move(angle: float, name: str = "gripper") -> tuple[int, Any]:
        goal = ParallelGripperCommand.Goal(command=JointState(name=[name], position=[angle]))
        return result(program, program.send_goal(ParallelGripperCommand, GRIP, goal))

    status, found = move(0.7)
    assert status == GoalStatus.STATUS_SUCCEEDED and found.reached_goal and not found.stalled
    assert found.state.position[0] == pytest.approx(0.7, abs=0.01)
    robot.sim.hardware.fault("joint-blocked", "gripper")  # something lies between the jaws
    status, found = move(-0.5)
    assert status == GoalStatus.STATUS_SUCCEEDED and found.stalled and not found.reached_goal
    robot.sim.hardware.clear("joint-blocked", "gripper")  # it slipped out where the jaws are nearly closed
    assert move(-0.4)[0] == GoalStatus.STATUS_SUCCEEDED
    before = len(robot.wishes)
    assert move(-0.5)[0] == GoalStatus.STATUS_SUCCEEDED
    sent = [wish["joints"]["gripper"] for wish in robot.wishes[before:]]
    first = next(angle for angle in sent if angle < -0.401)  # a wish of the goal before may arrive after its result
    assert -0.5 < first < -0.4  # motion takes the angle it had last for no new order
    status, found = move(0.7)  # `gripped` is still true at the start; opening is not gripping
    assert status == GoalStatus.STATUS_SUCCEEDED and found.reached_goal and not found.stalled
    assert move(2.0)[0] == GoalStatus.STATUS_ABORTED and move(0.0, "limb_yaw")[0] == GoalStatus.STATUS_ABORTED


# ---------------------------------------------------------------- faults


def test_a_restart_of_the_guard(ready: dict[str, Any], robot: SimulatedRobot, program: Program) -> None:
    states = program.got["control_state"]
    odom = program.listen("odom", Odometry)
    wait_until(lambda: odom)
    handle = program.send_goal(FollowJointTrajectory, FOLLOW, trajectory([(5.0, [1.5])], ["limb_wrist"]))
    before = odom[-1].pose.pose.position.x
    robot.restart("guard")
    status, found = result(program, handle)
    assert status == GoalStatus.STATUS_ABORTED and found.error_string.startswith("guard_silent: ")
    wait_until(lambda: any(s.status == "not_known" for s in states[-20:]))
    wait_until(lambda: states[-1].status != "not_known")
    assert not states[-1].in_control
    seen = len(odom)
    wait_until(lambda: len(odom) > seen + 5)
    assert odom[-1].pose.pose.position.x == pytest.approx(before), "the robot did not jump"


def test_a_guard_that_hangs(ready: dict[str, Any], robot: SimulatedRobot, program: Program) -> None:
    states = program.got["control_state"]
    handle = program.send_goal(FollowJointTrajectory, FOLLOW, trajectory([(20.0, [1.5])], ["limb_wrist"]))
    guard = robot.sim.programs["guard"].pid
    assert guard
    os.kill(guard, signal.SIGSTOP)  # the connection stays open
    try:
        status, found = result(program, handle)
        assert status == GoalStatus.STATUS_ABORTED and found.error_string.startswith("guard_silent: ")
        wait_until(lambda: states[-1].status == "not_known")
    finally:
        os.kill(guard, signal.SIGCONT)
    wait_until(lambda: states[-1].status != "not_known")
    assert not states[-1].in_control


def test_frames(bridge: Launched, program: Program) -> None:
    transforms = program.listen("/tf", TFMessage)
    wait_until(lambda: any(t.header.frame_id == "odom" for m in transforms for t in m.transforms))


def test_only_the_names_of_the_list(bridge: Launched, program: Program) -> None:
    """contracts/ros.json and section 12.1 are a contract: nothing is missing, nothing is added in silence."""
    stored = json.loads((Path(__file__).parents[3] / "contracts/ros.json").read_text(encoding="ascii"))
    text = (Path(__file__).parents[3] / "ARCHITECTURE.md").read_text(encoding="utf-8")
    listed = {n.strip("`/ ") for line in text.split("### 12.1 ROS 2")[1].split("### 12.2")[0].splitlines()
              if line.startswith("| `") for n in line.split("|")[1].split(",")}  # fmt: skip
    listed = {n for n in listed if "<" not in n and "example" not in n} | {"camera/features"}
    ours = {"/hexodus_bridge", "/robot_state_publisher"}
    found: dict[str, dict[str, str]] = {"topic in": {}, "topic": {}, "service": {}, "action": {}}
    for name, space in program.node.get_node_names_and_namespaces():
        if f"/{name}" in ours:
            get = {
                "topic in": program.node.get_subscriber_names_and_types_by_node,
                "topic": program.node.get_publisher_names_and_types_by_node,
                "service": program.node.get_service_names_and_types_by_node,
            }
            for kind, ask in get.items():
                for path, types in ask(name, space):
                    thing, _, part = path.strip("/").partition("/_action/")
                    if part == "send_goal":
                        found["action"][thing] = types[0].removesuffix("_SendGoal")
                    elif not part and not thing.startswith(("hexodus_bridge/", "robot_state_publisher/")):
                        found[kind][thing] = types[0]
    for one in found.values():  # what every node of ROS has
        for name in ("rosout", "parameter_events"):
            one.pop(name, None)
    del found["topic in"]["joint_states"]  # robot_state_publisher reads what the bridge says
    assert found == stored
    assert set().union(*found.values()) == listed
