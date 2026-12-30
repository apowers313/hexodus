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
from launch_ros.actions import ComposableNodeContainer
from launch_ros.descriptions import ComposableNode

SERVERS = {  # name of the node -> package and class; started in this order
    "controller_server": ("nav2_controller", "nav2_controller::ControllerServer"),
    "planner_server": ("nav2_planner", "nav2_planner::PlannerServer"),
    "behavior_server": ("nav2_behaviors", "behavior_server::BehaviorServer"),
    "velocity_smoother": ("nav2_velocity_smoother", "nav2_velocity_smoother::VelocitySmoother"),
    "bt_navigator": ("nav2_bt_navigator", "nav2_bt_navigator::BtNavigator"),
}


def manager(name: str, nodes: list[str], bond_timeout: float) -> ComposableNode:
    return ComposableNode(
        package="nav2_lifecycle_manager",
        plugin="nav2_lifecycle_manager::LifecycleManager",
        name=name,
        parameters=[{"autostart": True, "node_names": nodes, "bond_timeout": bond_timeout}],
    )


def generate_launch_description() -> LaunchDescription:
    default = Path(get_package_share_directory("rospider_bridge")) / "config/navigation.yaml"
    params = [LaunchConfiguration("params")]
    # Whatever wants to walk goes through the smoother, which alone publishes on cmd_vel.
    wanted = [("cmd_vel", "cmd_vel_wanted"), ("cmd_vel_smoothed", "cmd_vel")]
    mapping = ComposableNode(
        package="slam_toolbox", plugin="slam_toolbox::AsynchronousSlamToolbox", name="slam_toolbox", parameters=params
    )
    servers = [
        ComposableNode(package=package, plugin=plugin, name=name, parameters=params, remappings=wanted)
        for name, (package, plugin) in SERVERS.items()
    ]
    # All in one process. In processes of their own they now and then miss each other's answers while they start, and
    # then wait for ever. slam_toolbox fails when a manager watches it, so it has one that only starts it.
    return LaunchDescription(
        [
            DeclareLaunchArgument("params", default_value=str(default), description="Settings of all the programs"),
            ComposableNodeContainer(
                package="rclcpp_components",
                executable="component_container_isolated",
                name="navigation",
                namespace="",
                parameters=params,  # the two cost maps look for theirs here
                composable_node_descriptions=[
                    mapping,
                    *servers,
                    manager("start_mapping", ["slam_toolbox"], 0.0),
                    manager("start_navigation", list(SERVERS), 10.0),
                ],
                output="screen",
            ),
        ]
    )
