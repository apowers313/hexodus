"""Works on every robot: center each joint a program may move."""

from rospider_client import Robot

with Robot() as robot, robot.control("center") as c:
    c.arm()
    c.stand()
    centers = {name: sum(joint.limits) / 2 for name, joint in robot.description.joints.items() if joint.direct}
    print("centering", ", ".join(centers) or "nothing: a program may move no joint of this robot")
    if centers:
        c.move_joints(centers, seconds=3)
    c.lie_down()
