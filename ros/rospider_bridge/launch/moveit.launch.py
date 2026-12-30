"""Example: plan motions of the limb with MoveIt 2. Everything it must know comes from the robot itself.

ros2 launch rospider_bridge moveit.launch.py [robot:=NAME]

Start it beside robot.launch.py, or with `robot` beside laptop.launch.py, without a prefix. Groups are `limb` and
`gripper`; named positions are those of the robot file. The limb of the ROSpider has five joints, so a goal for its tip
is a place, not a direction. Control, arming and Stop are as in navigation.launch.py; the robot need not stand.
"""

import xml.etree.ElementTree as ET
from itertools import combinations
from typing import Any

from launch import LaunchContext, LaunchDescription
from launch.action import Action
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from rospider_bridge.start import settings_of

from rospider_os import settings
from rospider_os.robotfile import RobotDescription, load_robot

ACCELERATION = 4.0  # rad/s2; the robot file knows no limit, and a gentle start keeps the body still


def below(urdf: ET.Element, joint: str) -> set[str]:
    """The links that move with a joint."""
    children: dict[str, list[str]] = {}
    for j in urdf.iter("joint"):
        children.setdefault(j.find("parent").get("link"), []).append(j.find("child").get("link"))
    found, waiting = set(), [urdf.find(f"joint[@name='{joint}']/child").get("link")]
    while waiting:
        found.add(link := waiting.pop())
        waiting += children.get(link, [])
    return found


def srdf(robot: RobotDescription, poses: dict[str, dict[str, float]]) -> str:
    """The groups, and the pairs of links that never need a look: MoveIt guards the limb and not the legs."""
    urdf = ET.fromstring(robot.urdf)
    root = ET.Element("robot", name=urdf.get("name"))
    limb = [name for name, joint in robot.joints.items() if joint.group == "limb"]
    moving, hand = below(urdf, limb[0]), below(urdf, limb[-1])
    arm = ET.SubElement(root, "group", name="limb")
    base = urdf.find(f"joint[@name='{limb[0]}']/parent").get("link")
    ET.SubElement(arm, "chain", base_link=base, tip_link=tip(urdf, hand))
    for name, joint in robot.joints.items():
        if joint.opening:
            ET.SubElement(ET.SubElement(root, "group", name="gripper"), "joint", name=name)
            for state, angle in zip(("closed", "open"), joint.opening, strict=True):
                pose = ET.SubElement(root, "group_state", name=state, group="gripper")
                ET.SubElement(pose, "joint", name=name, value=str(angle))
    for state, angles in poses.items():
        pose = ET.SubElement(root, "group_state", name=state, group="limb")
        for name in limb:
            ET.SubElement(pose, "joint", name=name, value=str(angles.get(name, 0.0)))
    neighbors = {frozenset((j.find("parent").get("link"), j.find("child").get("link"))) for j in urdf.iter("joint")}
    solid = [link.get("name") for link in urdf.iter("link") if link.find("collision") is not None]
    for a, b in combinations(solid, 2):
        if not {a, b} & moving or {a, b} <= hand or {a, b} in neighbors:
            ET.SubElement(root, "disable_collisions", link1=a, link2=b, reason="Never")
    return ET.tostring(root, encoding="unicode")


def tip(urdf: ET.Element, hand: set[str]) -> str:
    """The point that takes hold of things: a link without a body at the end of the limb."""
    return next(link.get("name") for link in urdf.iter("link") if link.get("name") in hand and not len(link))


def parameters(robot: RobotDescription, poses: dict[str, dict[str, float]]) -> dict[str, Any]:
    limb = [name for name, joint in robot.joints.items() if joint.group == "limb"]
    grip = [name for name, joint in robot.joints.items() if joint.opening]
    if not limb:
        raise RuntimeError("This robot has no limb to plan for")
    controllers: dict[str, Any] = {
        "controller_names": ["limb_controller"],
        "limb_controller": {
            "type": "FollowJointTrajectory", "action_ns": "follow_joint_trajectory", "default": True, "joints": limb,
        },
    }  # fmt: skip
    if grip:
        controllers["controller_names"].append("gripper_controller")
        controllers["gripper_controller"] = {
            "type": "ParallelGripperCommand", "action_ns": "gripper_cmd", "default": True, "joints": grip,
        }  # fmt: skip
    return {
        "robot_description": robot.urdf,
        "robot_description_semantic": srdf(robot, poses),
        "robot_description_kinematics": {
            "limb": {
                "kinematics_solver": "kdl_kinematics_plugin/KDLKinematicsPlugin",
                "kinematics_solver_timeout": 0.05,
                "position_only_ik": len(limb) < 6,
            }
        },
        # The limits in force, which calibration and settings may have made narrower than those of the drawing.
        "robot_description_planning": {
            "joint_limits": {
                name: {
                    "has_position_limits": True, "min_position": joint.limits[0], "max_position": joint.limits[1],
                    "has_velocity_limits": True, "max_velocity": 0.9 * joint.speed,
                    "has_acceleration_limits": True, "max_acceleration": ACCELERATION,
                }
                for name, joint in robot.joints.items() if name in limb + grip
            }
        },
        "planning_pipelines": ["ompl"],
        "default_planning_pipeline": "ompl",
        "ompl": {
            "planning_plugins": ["ompl_interface/OMPLPlanner"],
            "request_adapters": [
                "default_planning_request_adapters/ResolveConstraintFrames",
                "default_planning_request_adapters/ValidateWorkspaceBounds",
                "default_planning_request_adapters/CheckStartStateBounds",
                "default_planning_request_adapters/CheckStartStateCollision",
            ],
            "response_adapters": [
                "default_planning_response_adapters/AddTimeOptimalParameterization",
                "default_planning_response_adapters/ValidateSolution",
                "default_planning_response_adapters/DisplayMotionPath",
            ],
            "planner_configs": {"RRTConnect": {"type": "geometric::RRTConnect"}},
            "limb": {"planner_configs": ["RRTConnect"], "default_planner_config": "RRTConnect"},
        },
        "moveit_controller_manager": "moveit_simple_controller_manager/MoveItSimpleControllerManager",
        "moveit_simple_controller_manager": controllers,
        "trajectory_execution": {"allowed_start_tolerance": 0.1, "allowed_goal_duration_margin": 2.5},
        "publish_robot_description_semantic": True,
    }  # fmt: skip


def _start(context: LaunchContext) -> list[Action]:
    name = LaunchConfiguration("robot").perform(context)
    joined = settings.Joined.model_validate_json(settings_of(name)) if name else settings.load_joined()
    poses = load_robot(joined.owner.robot).limb_pose
    return [
        Node(
            package="moveit_ros_move_group",
            executable="move_group",
            parameters=[parameters(settings.description(joined), poses)],
            output="screen",
        )
    ]


def generate_launch_description() -> LaunchDescription:
    robot = DeclareLaunchArgument("robot", default_value="", description="As for laptop.launch.py; empty on the robot")
    return LaunchDescription([robot, OpaqueFunction(function=_start)])
