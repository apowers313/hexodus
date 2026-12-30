"""What the launch files of robot and laptop have in common."""

import os
import subprocess

from launch.action import Action
from launch.actions import LogInfo, SetEnvironmentVariable, Shutdown
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue

from rospider_os import settings
from rospider_os.settings.model import Joined

TRANSPORTS = {"fastdds": "rmw_fastrtps_cpp", "zenoh": "rmw_zenoh_cpp"}
THERE = "/run/rospider"
# A dead connection is noticed after 3 s. The robot does not wait for that: silence stops it after half a second.
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=1", "-o", "ServerAliveCountMax=3"]


def settings_of(robot: str) -> str:
    """The joined settings of a robot that is reached through SSH."""
    if robot.startswith("-"):
        raise RuntimeError(f"{robot!r} is not the name of a robot")
    answer = subprocess.run([*SSH, robot, f"cat {THERE}/settings.json"], capture_output=True, text=True, timeout=30)
    if answer.returncode:
        raise RuntimeError(f"The settings of {robot} could not be read: {answer.stderr.strip()}")
    return answer.stdout


def nodes(joined: Joined, prefix: str) -> list[Action]:
    """The bridge and the program that knows where every link of the robot is."""
    if not joined.owner.ros.enabled:
        return [LogInfo(msg="ROS is switched off in the settings of the robot (ros.enabled).")]
    frames = f"{prefix}/" if prefix else ""
    transport = os.environ.get("RMW_IMPLEMENTATION") or TRANSPORTS[joined.owner.ros.transport]
    actions: list[Action] = [SetEnvironmentVariable("RMW_IMPLEMENTATION", transport)]
    if "ROS_AUTOMATIC_DISCOVERY_RANGE" not in os.environ:
        actions.append(SetEnvironmentVariable("ROS_AUTOMATIC_DISCOVERY_RANGE", "LOCALHOST"))
    if transport == TRANSPORTS["zenoh"]:
        # Programs find each other through this router. By itself it would listen on every network.
        only_here = {"ZENOH_CONFIG_OVERRIDE": 'listen/endpoints=["tcp/127.0.0.1:7447"]'}
        actions.append(Node(package="rmw_zenoh_cpp", executable="rmw_zenohd", additional_env=only_here))
    return [
        *actions,
        Node(
            package="robot_state_publisher",
            executable="robot_state_publisher",
            namespace=prefix,
            parameters=[
                {
                    "robot_description": ParameterValue(settings.description(joined).urdf, value_type=str),
                    "frame_prefix": frames,
                    "publish_frequency": 100.0,  # higher than a round, so that no reading is left out
                }
            ],
            respawn=True,
            respawn_delay=1.0,
        ),
        Node(
            package="rospider_bridge",
            executable="bridge",
            namespace=prefix,
            parameters=[{"frame_prefix": frames}],
            output="screen",
            on_exit=Shutdown(reason="The bridge has ended"),
        ),
    ]
