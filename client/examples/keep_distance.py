"""Slow down before an obstacle, until somebody stops the robot.

A silent lidar raises Python's own TimeoutError, and the robot settles."""

from rospider_client import Robot, Stopped

with Robot() as robot, robot.control("keep away") as c:
    c.arm()
    c.stand()
    if carry := robot.description.poses.get("carry"):
        c.move_joints(carry, seconds=3)  # the limb may lie in front of the lidar
    try:
        for scan in robot.lidar.scans(timeout=0.4):
            free = scan.nearest(-0.4, 0.4)  # meters, straight ahead; None if not known
            c.drive(forward=0.08 if free is not None and free > 0.6 else 0.0)
    except TimeoutError:
        print("lidar silent")
    except Stopped as stop:
        print("stopped:", stop.reason, "by", stop.by and stop.by.name)
