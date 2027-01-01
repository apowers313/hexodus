# First ROS 2 program

You will start the ROS 2 bridge beside the simulated robot, look at its topics, and write a node that walks a curve. You should know
what a node, a topic and a service are.

The bridge is a program that shows the robot as ordinary ROS topics, services and actions. The robot itself does not depend on it.

## 1. Get ROS 2

The project uses ROS 2 Lyrical on Ubuntu 26.04. You do not need to install either: this fetches both into the project's folder, without touching
your system. In the folder of the project, which needs about 3 GB:

```sh
tools/setup --sandbox
tools/check ros
```

Ubuntu 24.04 and newer forbid the first line until you allow programs without administrator rights to set up such a place:
`sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`. That lasts until the computer restarts.

The second line builds the bridge and tests it, which takes some minutes. From now on `tools/sandbox/ros COMMAND` runs a command
there. It sees the project's folder as `/src`, and nothing of your own files outside it.

## 2. Start robot and bridge

In a first terminal, start the simulator as in the [first tutorial](simulator.md). In a second one paste its three `export` lines, then start the bridge:

```sh
tools/sandbox/ros ros2 launch hexodus_bridge robot.launch.py
```

It says `Connected to rospider`. In a third terminal, look around:

```sh
tools/sandbox/ros ros2 topic list
tools/sandbox/ros ros2 topic echo --once /battery_state
```

## 3. Walk a curve

Make a folder `tmp` in the project's folder, if there is none; git ignores it. Save this in it as `curve.py`.

```python curve.py
"""Stand up, walk a curve for ten seconds, lie down."""

import time

import rclpy
from geometry_msgs.msg import TwistStamped
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from hexodus_msgs.msg import ControlState
from hexodus_msgs.srv import TakeControl
from std_srvs.srv import Trigger


class Curve(Node):
    def __init__(self) -> None:
        super().__init__("curve")
        self.state = ControlState()
        # The bridge keeps the last state for whoever comes later. We must ask for it in the same way.
        kept = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(ControlState, "control_state", self.on_state, kept)
        self.speed = self.create_publisher(TwistStamped, "cmd_vel", 1)

    def on_state(self, state: ControlState) -> None:
        self.state = state

    def ask(self, kind: type, service: str, /, **fields: str) -> None:
        client = self.create_client(kind, service)
        if not client.wait_for_service(10):
            raise SystemExit(f"There is no service {service}. Does the bridge run?")
        future = client.call_async(kind.Request(**fields))
        rclpy.spin_until_future_complete(self, future)
        answer = future.result()
        if not getattr(answer, "ok", getattr(answer, "success", False)):
            raise SystemExit(f"{service} was refused: {answer}")
        self.get_logger().info(f"{service}: done")

    def wait_until(self, status: str, posture: str) -> None:
        while (self.state.status, self.state.posture) != (status, posture):
            rclpy.spin_once(self)

    def walk(self, forward: float, turn: float, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            wish = TwistStamped()
            wish.header.stamp = self.get_clock().now().to_msg()  # one without the present time is dropped
            wish.twist.linear.x, wish.twist.angular.z = forward, turn
            self.speed.publish(wish)
            rclpy.spin_once(self, timeout_sec=0.05)
            if self.state.status == "stopped":
                raise SystemExit("Somebody stopped the robot.")


rclpy.init()
node = Curve()
node.ask(TakeControl, "take_control", name="curve")
node.ask(Trigger, "arm")
node.ask(Trigger, "stand")
node.wait_until("ready", "standing")
node.walk(forward=0.05, turn=0.3, seconds=10)
node.walk(forward=0.0, turn=0.0, seconds=1)
node.wait_until("ready", "standing")
node.ask(Trigger, "lie_down")
node.wait_until("watching", "lying")
```

Run it, and watch the robot on the website:

```console
$ tools/sandbox/ros python3 tmp/curve.py
[INFO] [...] [curve]: take_control: done
[INFO] [...] [curve]: arm: done
[INFO] [...] [curve]: stand: done
[INFO] [...] [curve]: lie_down: done
```

Four things differ from many other robots:

- **Nothing moves before `take_control`, `arm` and `stand`.** All ROS programs together count as one client. A page can take control away at any time.
- **`cmd_vel` is a `TwistStamped` with the present time**, sent at least five times a second. An old one is dropped, and when no new one comes the robot stands still.
- **For a distance, an angle or a number of steps** use the action `walk` instead of `cmd_vel`: `ros2 action send_goal /walk hexodus_msgs/action/Walk "{velocity: {linear: {x: 0.1}}, meters: 0.5}"`.
- **The robot chooses its gait by the speed.** To choose it yourself, give the action `walk` a `gait`: `wave`, `ripple` or `tripod`. For `cmd_vel` set the parameter: `ros2 param set /hexodus_bridge gait tripod`.
- **A stop cannot be cleared from ROS.** The service `stop` stops the robot; a person clears it on the website or at the robot.

## 4. End

Press Ctrl-C in the terminal of the bridge, then in that of the simulator.

## Go on

- [All topics, services and actions](../reference/ros.md).
- [ros/README.md](../../ros/README.md): RViz, mapping a room and walking through it with Nav2, planning motions of the arm with MoveIt, and the
  bridge on a laptop with a robot elsewhere.
- [Start your own program with the robot](../how-to/own-program.md), also one for ROS.

What has not been tried: ROS programs on a real robot that moves.
