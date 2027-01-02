"""The bridge with a simulated robot that lacks limb, gripper and camera. ros/simulated.py starts it."""

import os
from pathlib import Path

import pytest
from geometry_msgs.msg import TwistStamped
from hexodus_msgs.msg import ControlState
from hexodus_msgs.srv import TakeControl
from nav_msgs.msg import Odometry
from sensor_msgs.msg import LaserScan
from std_srvs.srv import Trigger

from conftest import Launched, Program, Repeated, speed

pytestmark = pytest.mark.skipif("HEXODUS_PARTS_MISSING" not in os.environ, reason="needs ros/simulated.py")


def test_it_walks_and_offers_only_what_is_there(program: Program, tmp_path: Path) -> None:
    launched = Launched(tmp_path / "log", "robot.launch.py")
    try:
        states = program.listen("control_state", ControlState, kept=True)
        odom, scans = program.listen("odom", Odometry), program.listen("scan", LaserScan)
        program.until(lambda: states and states[-1].status != "not_known" and scans)
        program.driven = states
        assert program.call(TakeControl, "take_control").ok
        assert program.call(Trigger, "arm").success and program.call(Trigger, "stand").success
        program.until(lambda: states[-1].posture == "standing" and states[-1].status == "ready")
        walk = program.node.create_publisher(TwistStamped, "cmd_vel", 1)
        program.until(walk.get_subscription_count)
        first, message = odom[-1], TwistStamped()
        message.twist.linear.x = 0.08
        with Repeated(program, walk, message):
            program.until(lambda: odom[-1].pose.pose.position.x - first.pose.pose.position.x > 0.15)
        assert speed(first, odom[-1]) < 0.09
        names = {name for name, _ in program.node.get_topic_names_and_types()}
        names |= {name for name, _ in program.node.get_service_names_and_types()}
        assert "/scan" in names and not {n for n in names if "camera" in n or "controller" in n}
    finally:
        code = launched.close()
        print(launched.log)
    assert code == 0 and "Traceback" not in launched.log
