"""Example: map a room with slam_toolbox and walk through it with Nav2, on the settings in config/navigation.yaml.

ros2 launch rospider_bridge navigation.launch.py [params:=FILE]

Start it beside robot.launch.py or laptop.launch.py without a prefix, and only one of the two. Before the robot goes
anywhere, take control, arm it and let it stand: `ros2 service call /take_control rospider_msgs/srv/TakeControl`, then
`/arm` and `/stand` with std_srvs/srv/Trigger. Stop is `/stop`, the page, or the button on the robot.
"""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

PROGRAMS = [  # package, program, name of the node; started in this order
    ("slam_toolbox", "async_slam_toolbox_node", "slam_toolbox"),
    ("nav2_controller", "controller_server", "controller_server"),
    ("nav2_planner", "planner_server", "planner_server"),
    ("nav2_behaviors", "behavior_server", "behavior_server"),
    ("nav2_velocity_smoother", "velocity_smoother", "velocity_smoother"),
    ("nav2_bt_navigator", "bt_navigator", "bt_navigator"),
]


def manager(name: str, nodes: list[str], bond_timeout: float) -> Node:
    return Node(
        package="nav2_lifecycle_manager",
        executable="lifecycle_manager",
        name=name,
        parameters=[{"autostart": True, "node_names": nodes, "bond_timeout": bond_timeout}],
        output="screen",
    )


def generate_launch_description() -> LaunchDescription:
    default = Path(get_package_share_directory("rospider_bridge")) / "config/navigation.yaml"
    # Whatever wants to walk goes through the smoother, which alone publishes on cmd_vel.
    wanted = [("cmd_vel", "cmd_vel_wanted"), ("cmd_vel_smoothed", "cmd_vel")]
    return LaunchDescription(
        [
            DeclareLaunchArgument("params", default_value=str(default), description="Settings of all the programs"),
            *(
                Node(
                    package=package,
                    executable=program,
                    name=name,
                    parameters=[LaunchConfiguration("params")],
                    remappings=wanted,
                    output="screen",
                )
                for package, program, name in PROGRAMS
            ),
            # slam_toolbox fails when a manager watches it (it needs a "bond"), so it has one that only starts it.
            manager("start_mapping", ["slam_toolbox"], 0.0),
            manager("start_navigation", [name for _, _, name in PROGRAMS if name != "slam_toolbox"], 10.0),
        ]
    )
