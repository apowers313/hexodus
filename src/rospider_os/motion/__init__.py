"""Walking, body pose, limb and gripper: turns a wish into joint targets with a safe ending (section 11.5).

An own gait is a folder /etc/rospider/gaits/<name>/ whose __init__.py has a class Body like the one of `legged`.
"""

from rospider_os.motion.interface import (
    Body,
    JointVector,
    LastPlan,
    MotionSettings,
    Observation,
    Plan,
    Until,
    WayPoint,
    Wish,
)
from rospider_os.motion.limb import Limb
from rospider_os.motion.trial import GaitFailed, check
from rospider_os.robotfile import Joint, Leg, PairLimit, RobotDescription

__all__ = [
    "Body",
    "GaitFailed",
    "Joint",
    "JointVector",
    "LastPlan",
    "Leg",
    "Limb",
    "MotionSettings",
    "Observation",
    "PairLimit",
    "Plan",
    "RobotDescription",
    "Until",
    "WayPoint",
    "Wish",
    "check",
]
