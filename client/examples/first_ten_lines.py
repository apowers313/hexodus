"""A first program: stand up, walk half a meter, take a picture, lie down."""

from rospider_client import Robot

with Robot() as robot, robot.control("first walk") as c:
    c.arm()
    c.stand()
    c.walk(forward=0.10, seconds=5)
    robot.camera.frame().save("view.jpg")
    c.lie_down()
