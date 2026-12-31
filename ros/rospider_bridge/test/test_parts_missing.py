"""The bridge with a simulated robot that lacks limb, gripper and camera. ros/simulated.py starts it."""

import os
import time
from pathlib import Path

import pytest
from geometry_msgs.msg import TwistStamped
from nav_msgs.msg import Odometry
from rospider_msgs.msg import ControlState
from rospider_msgs.srv import TakeControl
from sensor_msgs.msg import LaserScan
from std_srvs.srv import Trigger

from conftest import Launched, Program, wait_until

pytestmark = pytest.mark.skipif("ROSPIDER_PARTS_MISSING" not in os.environ, reason="needs ros/simulated.py")


def test_it_walks_and_offers_only_what_is_there(program: Program, tmp_path: Path) -> None:
    launched = Launched(tmp_path / "log", "robot.launch.py")
    try:
        states = program.listen("control_state", ControlState, kept=True)
        odom, scans = program.listen("odom", Odometry), program.listen("scan", LaserScan)
        wait_until(lambda: states and states[-1].status != "not_known" and scans)
        assert program.call(TakeControl, "take_control").ok
        assert program.call(Trigger, "arm").success and program.call(Trigger, "stand").success
        wait_until(lambda: states[-1].posture == "standing" and states[-1].status == "ready")
        walk = program.node.create_publisher(TwistStamped, "cmd_vel", 1)
        wait_until(walk.get_subscription_count)
        begin, first = time.monotonic(), odom[-1].pose.pose.position.x
        while time.monotonic() < begin + 3:
            message = TwistStamped()
            message.header.stamp = program.now()
            message.twist.linear.x = 0.08
            walk.publish(message)
            time.sleep(0.05)
        assert 0.12 < odom[-1].pose.pose.position.x - first < 0.09 * (time.monotonic() - begin)
        names = {name for name, _ in program.node.get_topic_names_and_types()}
        names |= {name for name, _ in program.node.get_service_names_and_types()}
        assert "/scan" in names and not {n for n in names if "camera" in n or "controller" in n}
    finally:
        code = launched.close()
        print(launched.log)
    assert code == 0 and "Traceback" not in launched.log
