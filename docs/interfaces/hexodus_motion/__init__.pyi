"""Level 3: hexodus_robot.motion. An own gait is a folder in /etc/hexodus/gaits/<name>/ whose __init__.py has a class Body.
Our motion program loads it, so socket, timing and memory locking stay ours. Experimental until 1.0."""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol
import numpy as np
from numpy.typing import NDArray

JointVector = NDArray[np.float64]                    # radians, in the order of RobotDescription.joints

@dataclass(frozen=True)
class Joint:                                         # the same fields as Joint in hexodus
    limits: tuple[float, float]
    speed: float
    group: str                                       # "legs", "limb", "gripper"
    direct: bool
    opening: tuple[float, float] | None
    squeeze: float                                   # gripper only: radians it presses on what it holds
@dataclass(frozen=True)
class Leg:
    """Joint angles a, b, c: direction = zero[0]+a, upper = zero[1]+b, lower = zero[2]+b+c;
    reach = lengths[0] + lengths[1]*cos(upper) + lengths[2]*cos(lower);
    foot = hip_at + (reach*cos(direction), reach*sin(direction), lengths[1]*sin(upper) + lengths[2]*sin(lower))"""
    name: str
    joints: Sequence[str]
    hip_at: tuple[float, float, float]               # meters, in the body
    lengths: Sequence[float]                         # meters
    zero: tuple[float, float, float]                 # radians: where the links point while the joints are at 0
@dataclass(frozen=True)
class PairLimit:                                     # factors[0] * joints[0] + factors[1] * joints[1] <= max
    joints: tuple[str, str]
    factors: tuple[float, float]
    max: float
@dataclass(frozen=True)
class RobotDescription:                              # the robot file, with the limits in force
    joints: Mapping[str, Joint]                      # its order is the order of JointVector
    legs: Sequence[Leg]
    pair_limits: Sequence[PairLimit]
    max_speed: tuple[float, float, float]            # x, y, turn
    pose_limits: Mapping[str, tuple[float, float]]   # height, roll, pitch: lowest, highest
    max_ending: float                                # seconds
    step_cycle: float                                # seconds: no gait may take longer for one cycle
    round_seconds: float
    urdf: str                                        # text of robot.urdf: shape, masses, where limb and sensors sit
    gaits: Mapping[str, tuple[float, float, float]] = ...   # that a walk may name, and how fast each is; empty with an own program
    touch: Mapping[str, tuple[float, float]] = ...   # joints that their own metal ends, and how far a touch may lead each
@dataclass(frozen=True)
class MotionSettings:
    walk_speed: float                                # m/s, the owner's limit

@dataclass(frozen=True)
class LastPlan:
    used: Literal["first", "second", "ending", "refused", "none"]
    error: str = ""                                  # the check that failed
    joint: str = ""
@dataclass(frozen=True)
class Observation:
    round: int
    t: float                                         # seconds, never-jumping clock
    commanded: JointVector
    measured: JointVector                            # nan: not known
    taken: JointVector                               # when each was measured
    imu: NDArray[np.float64]                         # n x 7: taken, 3 turn rates, 3 accelerations; n may be 0
    last_plan: LastPlan
@dataclass(frozen=True)
class Until:                                         # where a walk ends by itself. Our program watches meters and radians, for every gait
    number: int                                      # of the order: another one is a new walk
    unit: Literal["meters", "radians", "steps"]
    amount: float                                    # a step: every leg has moved once. A gait that counts them comes to rest after the last
@dataclass(frozen=True)
class Wish:                                          # complete: joints a client left out are already filled in
    velocity: tuple[float, float, float]
    pose: tuple[float, float, float]                 # height, roll, pitch; nan: not asked for since arming, keep what the body has
    joints: Mapping[str, float]
    within: float
    until: Until | None = None
    leg: Mapping[str, float] = ...                   # three joints of one leg that moves alone; empty: all stand
    gait: str | None = None                          # one of ours by name; None: the body chooses. An own gait is never asked for one
    touch: str | None = None                         # this joint of `leg` may go past its limits, slowly and never far ahead
@dataclass(frozen=True)
class WayPoint:
    seconds: float                                   # from the start of the ending, increasing, the last at most max_ending
    joints: JointVector
@dataclass(frozen=True)
class Plan:
    first: JointVector
    second: JointVector
    ending: Sequence[WayPoint]                       # 2 to 5; the last one is rest on all feet
    velocity_estimate: tuple[float, float, float]
    done: bool                                       # the wish is reached and no target changes any more
    gripped: bool = False                            # the gripper holds something
    coasts: float = 0.0                              # seconds: what the body still goes, at this speed, when the next wish has none
    steps: int | None = None                         # whole ones since wish.until.number was new. None: this gait does not count
    aims: tuple[float, float, float] | None = None   # the speed it walks up to: the wished one, or less where the legs cannot do it. None: not told

class Body(Protocol):
    """No clock, no files, no sockets. After reset(), the same sequence of calls gives the same sequence of plans."""
    def __init__(self, robot: RobotDescription, settings: MotionSettings) -> None: ...
    def reset(self, now: Observation) -> None: ...   # at every arming and after every stand-up; take the present pose from now.commanded
    def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan: ...   # end_by: round in which the ending must be over. The wish then has no speed, and its joints are where the ending leaves them

class Limb:                                          # limb and gripper planning, used by our gait and free for others
    def __init__(self, robot: RobotDescription) -> None: ...
    def at_once(self) -> None: ...                   # no catching up any more; for plans with end_by
    def plan(self, now: Observation, wish: Wish, ending: Sequence[float], *, held: bool = False) -> Plan: ...
    # held: all but the grippers stay where they are; what they missed they catch up gently afterwards, once
    # way points at exactly these seconds; leg joints: held where they are. The gait chooses the times, within end_by, and fills in the legs
    # They stay at the second target, but for a closing gripper: that goes back to its last reading and the squeeze

class GaitFailed(AssertionError): ...                # says which rule was broken, in which round and with which wish
def check(body: type[Body], robot: str | None = None) -> None: ...   # raises GaitFailed. robot: the one of the settings, or this name
# The test our own gait must pass: limits; every round of every ending; every direction and pose; velocity_estimate; limb wishes
