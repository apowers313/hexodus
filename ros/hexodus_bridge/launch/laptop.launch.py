"""On a laptop: the same bridge, connected to the sockets of a robot through SSH. No ROS message crosses the network.

ros2 launch hexodus_bridge laptop.launch.py robot:=NAME [prefix:=NAME]

`robot` is what you would write after `ssh`. The key must work without a question; `ssh-add` helps.
"""

import os
import shutil
import tempfile
from pathlib import Path

from hexodus_bridge.start import SSH, THERE, TOGETHER, ended, nodes, read_there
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

from hexodus_robot import paths, settings


def _start(context: LaunchContext) -> list[Action]:
    robot = LaunchConfiguration("robot").perform(context)
    found = [(path.name, read_there(robot, path)) for path in (settings.joined_path(), settings.about_path())]
    here = Path(tempfile.mkdtemp(prefix="hexodus-"))  # readable by this account only
    os.environ["HEXODUS_RUN"] = str(here)
    settings.joined_path().parent.mkdir()
    for name, text in found:
        settings.joined_path().with_name(name).write_text(text, encoding="utf-8")
    sensors = {paths.sensor_socket(name) for name in settings.load_about().sockets.values()}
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
        *nodes(LaunchConfiguration("prefix").perform(context)),
    ]


def generate_launch_description() -> LaunchDescription:
    return LaunchDescription(
        [
            DeclareLaunchArgument("robot", description="The robot, as you would write it after ssh"),
            DeclareLaunchArgument("prefix", default_value="", description="Namespace and prefix of all frames"),
            OpaqueFunction(function=_start),
        ]
    )
