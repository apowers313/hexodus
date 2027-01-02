"""Drive a hexodus robot, or its simulator, from Python. No ROS needed.

    from hexodus import Robot

    with Robot() as robot, robot.control("first walk") as c:
        c.arm()
        c.stand()
        c.walk(forward=0.10, seconds=5)
        c.lie_down()

Meters, radians, seconds. x forward, y left, z up. `taken` is seconds on the robot's never-jumping clock.
"""

from typing import TYPE_CHECKING, Any

from hexodus.errors import (
    ConnectionLost,
    ControlLost,
    HeldByOther,
    NotArmed,
    NotSignedIn,
    OutOfLimits,
    Refused,
    RobotError,
    Stopped,
)
from hexodus.model import (
    Battery,
    Computer,
    ControlEnd,
    Description,
    Event,
    Floats,
    Gait,
    Imu,
    Joint,
    Joints,
    Media,
    Moved,
    Party,
    Replay,
    State,
    Velocity,
    Warn,
)

if TYPE_CHECKING:
    from hexodus.robot import Control, Robot
    from hexodus.sensors import Camera, Frame, Item, Kind, Lens, Lidar, Scan, Sensor

_LATER = {"Robot": "robot", "Control": "robot"} | dict.fromkeys(
    ("Camera", "Frame", "Item", "Kind", "Lens", "Lidar", "Scan", "Sensor"), "sensors"
)


def __getattr__(name: str) -> Any:
    """Loads what needs httpx, websockets and Pillow at its first use, so hexodus.path works without them."""
    if name not in _LATER:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    return getattr(import_module(f"{__name__}.{_LATER[name]}"), name)


__all__ = [
    "Battery",
    "Camera",
    "Computer",
    "ConnectionLost",
    "Control",
    "ControlEnd",
    "ControlLost",
    "Description",
    "Event",
    "Floats",
    "Frame",
    "Gait",
    "HeldByOther",
    "Imu",
    "Item",
    "Joint",
    "Joints",
    "Kind",
    "Lens",
    "Lidar",
    "Media",
    "Moved",
    "NotArmed",
    "NotSignedIn",
    "OutOfLimits",
    "Party",
    "Refused",
    "Replay",
    "Robot",
    "RobotError",
    "Scan",
    "Sensor",
    "State",
    "Stopped",
    "Velocity",
    "Warn",
]
