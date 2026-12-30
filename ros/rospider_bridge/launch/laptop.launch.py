"""On a laptop: the same bridge, connected to the sockets of a robot through SSH. No ROS message crosses the network.

ros2 launch rospider_bridge laptop.launch.py robot:=NAME [prefix:=NAME]

`robot` is what you would write after `ssh`. The key must work without a question; `ssh-add` helps.
"""

import shutil
import subprocess
import tempfile
from pathlib import Path

from launch import LaunchContext, LaunchDescription
from launch.action import Action
from launch.actions import (
    DeclareLaunchArgument,
    ExecuteProcess,
    OpaqueFunction,
    RegisterEventHandler,
    SetEnvironmentVariable,
    Shutdown,
)
from launch.event_handlers import OnShutdown
from launch.substitutions import LaunchConfiguration
from rospider_bridge.start import nodes

from rospider_os import settings
from rospider_os.robotfile import load_robot

THERE = "/run/rospider"
# A dead connection is noticed after 3 s. The robot does not wait for that: silence stops it after half a second.
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=1", "-o", "ServerAliveCountMax=3"]


def _start(context: LaunchContext) -> list[Action]:
    robot = LaunchConfiguration("robot").perform(context)
    if robot.startswith("-"):
        raise RuntimeError(f"{robot!r} is not the name of a robot")
    answer = subprocess.run([*SSH, robot, f"cat {THERE}/settings.json"], capture_output=True, text=True, timeout=30)
    if answer.returncode:
        raise RuntimeError(f"The settings of {robot} could not be read: {answer.stderr.strip()}")
    here = Path(tempfile.mkdtemp(prefix="rospider-"))  # readable by this account only
    (here / "settings.json").write_text(answer.stdout, encoding="utf-8")
    joined = settings.load_joined(here / "settings.json")
    sockets = ["ros.sock", *sorted({sensor.socket for sensor in load_robot(joined.owner.robot).sensor})]
    forward = [word for name in sockets for word in ("-L", f"{here}/{name}:{THERE}/{name}")]
    return [
        SetEnvironmentVariable("ROSPIDER_RUN", str(here)),
        RegisterEventHandler(OnShutdown(on_shutdown=lambda *_: shutil.rmtree(here, ignore_errors=True))),
        ExecuteProcess(
            cmd=[*SSH, "-N", "-o", "ExitOnForwardFailure=yes", *forward, robot],
            name="ssh",
            output="screen",
            on_exit=Shutdown(reason="The connection to the robot has ended"),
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
