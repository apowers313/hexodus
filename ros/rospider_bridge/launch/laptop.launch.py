"""On a laptop: the same bridge, connected to the sockets of a robot through SSH. No ROS message crosses the network.

ros2 launch rospider_bridge laptop.launch.py robot:=NAME [prefix:=NAME]

`robot` is what you would write after `ssh`. The key must work without a question; `ssh-add` helps.
"""

import os
import shutil
import tempfile
from pathlib import Path

from launch import LaunchContext, LaunchDescription
from launch.action import Action
from launch.actions import (
    DeclareLaunchArgument,
    ExecuteProcess,
    OpaqueFunction,
    RegisterEventHandler,
)
from launch.event_handlers import OnShutdown
from launch.substitutions import LaunchConfiguration
from rospider_bridge.start import SSH, THERE, TOGETHER, ended, nodes, settings_of

from rospider_os import paths, settings
from rospider_os.robotfile import load_robot


def _start(context: LaunchContext) -> list[Action]:
    robot = LaunchConfiguration("robot").perform(context)
    text = settings_of(robot)
    here = Path(tempfile.mkdtemp(prefix="rospider-"))  # readable by this account only
    os.environ["ROSPIDER_RUN"] = str(here)
    settings.joined_path().parent.mkdir()
    settings.joined_path().write_text(text, encoding="utf-8")
    joined = settings.load_joined()
    sensors = {paths.sensor_socket(sensor.socket) for sensor in load_robot(joined.owner.robot).sensor}
    sockets = [paths.guard_socket("ros"), *sorted(sensors)]
    for path in sockets:
        path.parent.mkdir(parents=True, exist_ok=True)
    forward = [word for path in sockets for word in ("-L", f"{path}:{THERE}/{path.relative_to(here)}")]
    return [
        RegisterEventHandler(OnShutdown(on_shutdown=lambda *_: shutil.rmtree(here, ignore_errors=True))),
        ExecuteProcess(
            cmd=[*SSH, "-N", "-o", "ExitOnForwardFailure=yes", *forward, robot],
            name="ssh",
            output="screen",
            prefix=TOGETHER,
            on_exit=ended,
        ),
        *nodes(joined, LaunchConfiguration("prefix").perform(context)),
    ]


def generate_launch_description() -> LaunchDescription:
    return LaunchDescription(
        [
            DeclareLaunchArgument("robot", description="The robot, as you would write it after ssh"),
            DeclareLaunchArgument("prefix", default_value="", description="Namespace and prefix of all frames"),
            OpaqueFunction(function=_start),
        ]
    )
