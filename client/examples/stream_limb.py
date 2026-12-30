"""Wave the limb for 10 seconds: one target after the other, paced by the robot's own rounds."""

import math

from rospider_client import Robot

with Robot() as robot, robot.control("wave") as c:
    c.arm()
    c.stand()
    start = robot.now()
    for state in robot.states(rate=30):
        t = state.taken - start
        if t > 10:
            break
        c.drive(joints={"limb_yaw": 0.4 * math.sin(t)})
    c.walk(seconds=0)  # until it is at rest
