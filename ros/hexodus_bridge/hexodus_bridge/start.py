"""What the launch files of robot and laptop have in common."""

import os
import subprocess
from pathlib import Path

from launch import LaunchContext
from launch.action import Action
from launch.actions import LogInfo, SetEnvironmentVariable, Shutdown
from launch.events.process import ProcessExited
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue

from hexodus_robot import settings

TRANSPORTS = {"fastdds": "rmw_fastrtps_cpp", "zenoh": "rmw_zenoh_cpp"}
THERE = "/run/hexodus"
# A dead connection is noticed after 3 s. The robot does not wait for that: silence stops it after half a second.
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=1", "-o", "ServerAliveCountMax=3"]
# `ros2 launch` that is told to end by SIGTERM leaves its programs behind. The kernel ends them with it.
TOGETHER = "setpriv --pdeathsig TERM"


def ended(event: ProcessExited, context: LaunchContext) -> Shutdown | None:
    """For a program without which the others are no use: all end. After a fault `ros2 launch` ends with a fault too."""
    if context.is_shutdown:
        return None
    if event.returncode:
        raise RuntimeError(f"{event.process_name} has ended with code {event.returncode}")
    return Shutdown(reason=f"{event.process_name} has ended")


def read_there(robot: str, path: Path) -> str:
    """A file of the settings program, as joined_path() and about_path() name it, from a robot behind SSH."""
    if robot.startswith("-"):
        raise RuntimeError(f"{robot!r} is not the name of a robot")
    answer = subprocess.run(
        [*SSH, robot, f"cat {THERE}/settings/{path.name}"], capture_output=True, text=True, timeout=30
    )
    if answer.returncode:
        raise RuntimeError(f"The settings of {robot} could not be read: {answer.stderr.strip()}")
    return answer.stdout


def nodes(prefix: str) -> list[Action]:
    """The bridge and the program that knows where every link of the robot is."""
    joined = settings.load_joined()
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
        actions.append(
            Node(
                package="rmw_zenoh_cpp",
                executable="rmw_zenohd",
                exec_name="rmw_zenohd",
                additional_env=only_here,
                prefix=TOGETHER,
                respawn=True,
                respawn_delay=1.0,
            )
        )
    return [
        *actions,
        Node(
            package="robot_state_publisher",
            executable="robot_state_publisher",
            exec_name="robot_state_publisher",
            namespace=prefix,
            parameters=[
                {
                    "robot_description": ParameterValue(settings.load_about().urdf, value_type=str),
                    "frame_prefix": frames,
                    "publish_frequency": 100.0,  # higher than a round, so that no reading is left out
                }
            ],
            prefix=TOGETHER,
            respawn=True,
            respawn_delay=1.0,
        ),
        Node(
            package="hexodus_bridge",
            executable="bridge",
            exec_name="bridge",
            namespace=prefix,
            parameters=[{"frame_prefix": frames}],
            output="screen",
            prefix=TOGETHER,
            on_exit=ended,
        ),
    ]
