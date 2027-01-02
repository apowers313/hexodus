"""about.json in /run/rospider/settings: what this robot is. Written by the settings program, for every program."""

from hexodus.wire.messages.common import Code, Message
from rospider_os.messages.http import RobotInfo


class About(Message):
    robot: RobotInfo  # as in GET robot, without what only the web program knows: own_build, and a later lie_down_after
    urdf: str  # the drawing
    sockets: dict[Code, str]  # by sensor: lidar.sock lies in /run/rospider/sensors/lidar/
