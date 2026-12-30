"""The example settings, with the real programs they are for: slam_toolbox, Nav2, MoveIt and RViz.

These programs are large and nothing else here needs them, so this file is passed over where they are not installed:

tools/sandbox/enter sh -c 'export FAKEROOTDONTTRYCHOWN=1; fakeroot-sysv apt-get install -y --no-install-recommends \\
  $(cat /src/ros/rospider_bridge/test/examples.txt)'
"""

import math
import os
import resource
import signal
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import Pose, PoseStamped
from nav_msgs.msg import OccupancyGrid
from rospider_msgs.msg import ControlState
from rospider_msgs.srv import TakeControl
from sensor_msgs.msg import JointState
from std_srvs.srv import Trigger

from conftest import Launched, Program, make_run_folder, wait_until
from fake_robot import PILLAR, FakeRobot
from rospider_os.robotfile import load_robot

pytest.importorskip("nav2_msgs", reason="the programs of the examples are not installed")
from action_msgs.msg import GoalStatus
from moveit_msgs.action import MoveGroup
from moveit_msgs.msg import (
    BoundingVolume,
    Constraints,
    JointConstraint,
    MoveItErrorCodes,
    PositionConstraint,
    RobotState,
)
from moveit_msgs.srv import GetStateValidity
from nav2_msgs.action import NavigateToPose
from shape_msgs.msg import SolidPrimitive

resource.setrlimit(resource.RLIMIT_CORE, (0, 0))  # move_group sometimes crashes while it ends


@pytest.fixture
def standing(program: Program, tmp_path: Path) -> Iterator[FakeRobot]:
    """A robot under control, on its feet, with the bridge."""
    with FakeRobot(make_run_folder(tmp_path)) as robot:
        robot.room = True
        launched = Launched(tmp_path / "bridge.log", "robot.launch.py")
        try:
            states = program.listen("control_state", ControlState, kept=True)
            wait_until(lambda: states and states[-1].status != "not_known", 30)
            assert program.call(TakeControl, "take_control").ok and program.call(Trigger, "arm").success
            assert program.call(Trigger, "stand").success
            wait_until(lambda: states[-1].posture == "standing")
            yield robot
        finally:
            launched.close()
            print(launched.log)


def test_walk_around_a_pillar(standing: FakeRobot, program: Program, tmp_path: Path) -> None:
    launched = Launched(tmp_path / "navigation.log", "navigation.launch.py")
    try:
        maps = program.listen("map", OccupancyGrid, kept=True)
        wait_until(lambda: maps, 60)
        wait_until(lambda: launched.log.count("Managed nodes are active") == 2, 60)
        goal = NavigateToPose.Goal(pose=PoseStamped())
        goal.pose.header.frame_id = "map"
        goal.pose.pose.position.x, goal.pose.pose.orientation.w = 1.5, 1.0
        handle = program.send_goal(NavigateToPose, "navigate_to_pose", goal)
        assert handle.accepted
        result, nearest = handle.get_result_async(), math.inf
        end = time.monotonic() + 90
        while not result.done() and time.monotonic() < end:
            x, y, _ = standing.guard.moved
            nearest = min(nearest, math.hypot(x - PILLAR[0], y - PILLAR[1]) - PILLAR[2])
            time.sleep(0.05)
        assert result.done() and result.result().status == GoalStatus.STATUS_SUCCEEDED
        x, y, _ = standing.guard.moved
        assert math.hypot(x - 1.5, y) < 0.25 and nearest > 0.2
        fastest = max(abs(w.velocity[0]) for w in standing.guard.wishes if w.velocity)
        assert 0.05 < fastest <= 0.101
    finally:
        assert launched.close() == 0
        print(launched.log)


def test_plan_and_move_the_limb(standing: FakeRobot, program: Program, tmp_path: Path) -> None:
    launched = Launched(tmp_path / "moveit.log", "moveit.launch.py")
    guard = standing.guard
    poses = load_robot("rospider").limb_pose

    def move(group: str, wanted: Constraints) -> int:
        goal = MoveGroup.Goal()
        goal.request.group_name, goal.request.goal_constraints = group, [wanted]
        goal.request.allowed_planning_time, goal.request.num_planning_attempts = 3.0, 3
        goal.request.max_velocity_scaling_factor = goal.request.max_acceleration_scaling_factor = 1.0
        handle = program.send_goal(MoveGroup, "move_action", goal)
        assert handle.accepted
        return program.wait(handle.get_result_async(), 30).result.error_code.val

    def angles(pose: dict[str, float]) -> Constraints:
        bounds = {"tolerance_above": 0.01, "tolerance_below": 0.01, "weight": 1.0}
        joints = [JointConstraint(joint_name=name, position=p, **bounds) for name, p in pose.items()]
        return Constraints(joint_constraints=joints)

    def touching(pose: dict[str, float]) -> list[tuple[str, str]]:
        joints = JointState(name=list(pose), position=list(pose.values()))
        state = RobotState(is_diff=True, joint_state=joints)
        answer = program.call(GetStateValidity, "check_state_validity", robot_state=state, group_name="limb")
        assert answer.valid is not bool(answer.contacts)
        return [(c.contact_body_1, c.contact_body_2) for c in answer.contacts]

    try:
        wait_until(lambda: "You can start planning now!" in launched.log, 60)
        assert {name: touching(pose) for name, pose in poses.items()} == {name: [] for name in poses}
        assert touching(poses["straight_up"] | {"limb_shoulder": -1.6, "limb_elbow": -1.8, "limb_wrist": -1.7})

        assert move("limb", angles(poses["look_ahead"])) == MoveItErrorCodes.SUCCESS
        assert all(abs(guard.commanded[n] - p) < 0.02 for n, p in poses["look_ahead"].items())

        place = PositionConstraint(link_name="gripper_tip", weight=1.0)
        place.header.frame_id = "base_link"
        at = Pose()
        at.position.x, at.position.z, at.orientation.w = 0.20, 0.15, 1.0
        ball = SolidPrimitive(type=SolidPrimitive.SPHERE, dimensions=[0.01])
        place.constraint_region = BoundingVolume(primitives=[ball], primitive_poses=[at])
        assert move("limb", Constraints(position_constraints=[place])) == MoveItErrorCodes.SUCCESS
        found = program.transform("base_link", "gripper_tip").translation
        assert math.dist((found.x, found.y, found.z), (0.20, 0.0, 0.15)) < 0.02

        assert move("gripper", angles({"gripper": 0.7})) == MoveItErrorCodes.SUCCESS
        assert abs(guard.commanded["gripper"] - 0.7) < 0.02
    finally:
        assert launched.close() == 0
        print(launched.log)


def test_rviz_shows_the_robot(standing: FakeRobot, program: Program, tmp_path: Path) -> None:
    config = Path(get_package_share_directory("rospider_bridge")) / "config/robot.rviz"
    screen = ["xvfb-run", "-a", "-s", "-screen 0 1280x800x24"]
    picture = Path(os.environ.get("RVIZ_PICTURE", tmp_path / "rviz.xwd"))
    look = f"rviz2 -d {config} & sleep 12; xwd -root -silent > {picture}; kill -INT $!; wait $!"
    process = subprocess.Popen(
        [*screen, "sh", "-c", look], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True
    )
    try:
        topics = ["scan", "robot_description", "camera/color/image_raw/compressed", "map", "plan"]
        wait_until(lambda: all(program.node.count_subscribers(topic) for topic in topics), 30)
        log = process.communicate(timeout=40)[0]
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
    print(log)
    errors = [line for line in log.splitlines() if "[ERROR]" in line and "persistent_settings" not in line]
    assert not errors and picture.stat().st_size > 1_000_000
    assert len(set(picture.read_bytes()[-1280 * 400 * 4 :: 4])) > 20, "more than an empty window"
