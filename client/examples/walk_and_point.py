"""Walk for 5 seconds while the limb points and the body leans: one wish for the whole robot.

What is not named keeps its last target."""

from rospider_client import Robot

with Robot() as robot, robot.control("point") as c:
    c.arm()
    c.stand()
    end = robot.now() + 5
    for state in robot.states(rate=10):
        if state.taken > end:
            break
        c.drive(forward=0.05, pitch=0.1, joints={"limb_yaw": 0.3})
