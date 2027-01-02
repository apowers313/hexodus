# ROS 2 for hexodus

Two packages for ROS 2 Lyrical. `hexodus_bridge` presents the robot as the topics, services and actions listed in
[section 12.1 of the architecture](../ARCHITECTURE.md#121-ros-2); `hexodus_msgs` holds the three types that are ours.
The bridge is a client like any other: it can be late, crash or be stopped without harm to the robot.

| To | Run |
|---|---|
| start the bridge on the robot | nothing: `rospider-ros-bridge.service` does it |
| try it beside the simulator | `tools/sandbox/ros ros2 launch hexodus_bridge robot.launch.py`, see [the tutorial](../docs/tutorials/ros.md) |
| work from a laptop, through SSH | `ros2 launch hexodus_bridge laptop.launch.py robot:=NAME` |
| look at everything | `rviz2 -d $(ros2 pkg prefix --share hexodus_bridge)/config/robot.rviz` |
| map a room and walk through it | `ros2 launch hexodus_bridge navigation.launch.py` |
| plan motions of the arm | `ros2 launch hexodus_bridge moveit.launch.py`, on a laptop with `robot:=NAME` |

Before anything moves, somebody must take control, arm the robot and let it stand:

```sh
ros2 service call /take_control hexodus_msgs/srv/TakeControl "{name: my laptop}"
ros2 service call /arm std_srvs/srv/Trigger
ros2 service call /stand std_srvs/srv/Trigger
```

Where the joints lie is no reason for the robot to refuse: it first brings back what is out of place, and then does what
was asked. MoveIt itself plans nothing for an arm that is beyond its limits ("Start state out of bounds"). Call `/stand`
then, also when the robot stands: it brings the arm inside.

`cmd_vel` is a `geometry_msgs/TwistStamped` with the present time in its header, sent at least five times a second; the
robot stops when it falls silent. Only one program may send it. `/stop` stops the robot at once, and only the page
allows motion again.

The action `walk` walks a distance, turns by an angle or walks a number of steps, and says how far the robot came,
and in `by` whether the lidar measured that or steps were counted, where feet that slip are not noticed:

```sh
ros2 action send_goal /walk hexodus_msgs/action/Walk "{velocity: {linear: {x: 0.1}}, meters: 0.5}"
```

## Build and test

`tools/check ros` builds both packages in the sandbox and tests them against a fake robot, over Fast DDS and Zenoh, in a
network that holds nothing but loopback. `tools/dev python ros/simulated.py` runs the bridge against the whole simulated
robot, once `tools/check ros` has built what it needs. There the robot and all ROS programs have one clock, which waits for
all of them ([how](../tests/simulated_time/README.md)): no answer comes too late because the computer is busy. The examples are tested only where their
programs are installed; [test_examples.py](hexodus_bridge/test/test_examples.py) says how.

The sandbox holds the ROS packages of the release, of the day that `deploy/pins.env` names. When that day has rclpy
10.0.12 or newer, `velocity` in `node.py` can take message and info as two arguments again.

## From a laptop

`laptop.launch.py` forwards the robot's sockets through SSH. The account that SSH opens on the robot must be in the
groups `rospider-ros` and `rospider-sensors`; `host/install` puts the owner into both. Otherwise the bridge writes "No
connection to the safety program" every few seconds.

With `ros.transport = "zenoh"` in the robot's settings, every program on the laptop that talks to the bridge needs
`export RMW_IMPLEMENTATION=rmw_zenoh_cpp` first: RViz, `ros2 service call` and the examples too. On the robot
`rospider-ros@NAME` sets it.

The laptop needs this repository's Python packages `rospider_os` and `hexodus` beside ROS, of the same version as
the robot.
