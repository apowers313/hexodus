"""What a gait receives and returns (section 11.5). Published in docs/interfaces/hexodus_motion/__init__.pyi."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

import numpy as np
from numpy.typing import NDArray

from hexodus_robot.robotfile import RobotDescription

JointVector = NDArray[np.float64]  # radians, in the order of RobotDescription.joints


@dataclass(frozen=True)
class MotionSettings:
    walk_speed: float  # m/s, the owner's limit


@dataclass(frozen=True)
class LastPlan:
    used: Literal["first", "second", "ending", "refused", "none"]
    error: str = ""  # the check that failed
    joint: str = ""


@dataclass(frozen=True)
class Observation:
    round: int
    t: float  # seconds, never-jumping clock
    commanded: JointVector
    measured: JointVector  # nan: not known
    taken: JointVector  # when each was measured
    imu: NDArray[np.float64]  # n x 7: taken, 3 turn rates, 3 accelerations; n may be 0
    last_plan: LastPlan


@dataclass(frozen=True)
class Until:
    """Where a walk ends by itself. The walking program watches the way and the angle; the gait counts steps."""

    number: int  # of the order: another one is a new walk
    unit: Literal["meters", "radians", "steps"]
    amount: float  # a step: every leg has moved once


@dataclass(frozen=True)
class Wish:
    """Complete: joints a client left out are already filled in."""

    velocity: tuple[float, float, float]
    pose: tuple[float, float, float]  # height, roll, pitch; nan: not asked for since arming, keep what the body has
    joints: Mapping[str, float]
    within: float
    until: Until | None = None
    leg: Mapping[str, float] = field(default_factory=dict[str, float])  # this leg moves alone; empty: all stand
    gait: str | None = None  # by name; None: the body chooses, as fits the speed. An own gait may ignore it
    touch: str | None = None  # this joint of `leg` may go slowly past its limits, as far as RobotDescription.touch


@dataclass(frozen=True)
class WayPoint:
    seconds: float  # from the start of the ending, increasing, the last at most max_ending
    joints: JointVector


@dataclass(frozen=True)
class Plan:
    first: JointVector  # target for the coming round
    second: JointVector  # used if the next plan is late
    ending: Sequence[WayPoint]  # 2 to 5; the last one is rest on all feet
    velocity_estimate: tuple[float, float, float]
    done: bool  # the wish is reached and no target changes any more
    gripped: bool = False  # the gripper holds something
    coasts: float = 0.0  # seconds: what the body still goes, at this speed, when the next wish has none
    steps: int | None = None  # whole ones since wish.until.number was new. None: this gait does not count
    aims: tuple[float, float, float] | None = None  # the speed it walks up to: wished, or less. None: not told


class Body(Protocol):
    """No clock, no files, no sockets. After reset(), the same sequence of calls gives the same sequence of plans."""

    def __init__(self, robot: RobotDescription, settings: MotionSettings) -> None: ...

    def reset(self, now: Observation) -> None:
        """At every arming and after every stand-up; take the present pose from now.commanded."""
        ...

    def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan:
        """end_by: round in which the ending must be over. Then the wish has no speed, and joints where they end."""
        ...
