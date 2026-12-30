"""On the robot, or beside the simulator: the bridge and robot_state_publisher.

ros2 launch rospider_bridge robot.launch.py [prefix:=NAME]
"""

from launch import LaunchContext, LaunchDescription
from launch.action import Action
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from rospider_bridge.start import nodes

from rospider_os import settings


def _start(context: LaunchContext) -> list[Action]:
    return nodes(settings.load_joined(), LaunchConfiguration("prefix").perform(context))


def generate_launch_description() -> LaunchDescription:
    return LaunchDescription(
        [
            DeclareLaunchArgument("prefix", default_value="", description="Namespace and prefix of all frames"),
            OpaqueFunction(function=_start),
        ]
    )
