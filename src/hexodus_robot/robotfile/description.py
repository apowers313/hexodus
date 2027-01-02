"""The robot as programs see it: names, geometry, and the limits in force."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from hexodus_robot.robotfile.model import RobotFile

PAST_END = 0.34  # radians past the drawn end of a joint that a touch may lead: a horn on the next tooth, and a little


@dataclass(frozen=True)
class Joint:
    limits: tuple[float, float]  # radians, those in force: robot file, calibration, owner's file
    speed: float  # rad/s
    group: str  # "legs", "limb", "gripper"
    direct: bool  # may stand in a wish
    opening: tuple[float, float] | None = None  # gripper only: angle when closed, angle when open
    squeeze: float = 0.0  # gripper only: radians it presses on what it holds


@dataclass(frozen=True)
class Leg:
    """Where the foot is for the joint angles a, b, c:

    direction = zero[0] + a; upper = zero[1] + b; lower = zero[2] + b + c
    reach = lengths[0] + lengths[1] * cos(upper) + lengths[2] * cos(lower)
    foot = hip_at + (reach * cos(direction), reach * sin(direction), lengths[1] * sin(upper) + lengths[2] * sin(lower))
    """

    name: str
    joints: Sequence[str]  # hip, upper, lower
    hip_at: tuple[float, float, float]  # meters, in the body
    lengths: Sequence[float]  # meters
    zero: tuple[float, float, float]  # radians: where the links point while the joints are at 0


@dataclass(frozen=True)
class PairLimit:
    """factors[0] * joints[0] + factors[1] * joints[1] <= max."""

    joints: tuple[str, str]
    factors: tuple[float, float]
    max: float


@dataclass(frozen=True)
class RobotDescription:
    """The robot file with the limits in force."""

    joints: Mapping[str, Joint]  # its order is the order of every joint array
    legs: Sequence[Leg]
    pair_limits: Sequence[PairLimit]
    max_speed: tuple[float, float, float]  # x, y, turn: m/s, m/s, rad/s
    pose_limits: Mapping[str, tuple[float, float]]  # height, roll, pitch: lowest, highest
    max_ending: float  # seconds
    step_cycle: float  # seconds: no gait may take longer for one cycle
    round_seconds: float
    urdf: str  # text of robot.urdf: shape, masses, where the limb and the sensors sit
    # Those that a walk may ask for by name, and how fast each is: x, y, turn. Empty with an own walking program
    gaits: Mapping[str, tuple[float, float, float]] = field(default_factory=dict[str, tuple[float, float, float]])
    # Joints that their own metal ends, and how far a wish that names one in `touch` may lead it. The others: nowhere
    touch: Mapping[str, tuple[float, float]] = field(default_factory=dict[str, tuple[float, float]])


def describe(
    robot: RobotFile,
    urdf: str,
    limits: Mapping[str, tuple[float, float]] | None = None,
    max_speed: tuple[float, float, float] | None = None,
) -> RobotDescription:
    """Without `limits` and `max_speed` those of the robot file hold."""
    body, own = robot.body, limits or {}
    most = max_speed or (body.max_speed.x, body.max_speed.y, body.max_speed.turn) if body.max_speed else (0.0, 0.0, 0.0)
    pose = body.pose
    return RobotDescription(
        joints={
            j.name: Joint(
                limits=own.get(j.name, j.limits),
                speed=j.speed,
                group=j.group,
                direct=j.direct,
                opening=(j.gripper.closed, j.gripper.open) if j.gripper else None,
                squeeze=j.gripper.squeeze if j.gripper else 0.0,
            )
            for j in robot.joint
        },
        legs=[Leg(leg.name, leg.joints, leg.hip_at, leg.lengths, leg.zero) for leg in robot.leg],
        pair_limits=[PairLimit(p.joints, p.factors, p.max) for p in robot.pair_limit],
        max_speed=most,
        pose_limits={"height": pose.height, "roll": pose.roll, "pitch": pose.pitch} if pose else {},
        max_ending=body.max_ending,
        step_cycle=body.step_cycle,
        round_seconds=robot.round_seconds,
        urdf=urdf,
        gaits={
            g.name: (min(g.max_speed.x, most[0]), min(g.max_speed.y, most[1]), min(g.max_speed.turn, most[2]))
            for g in robot.gait
        },
        touch={
            j.name: (
                own.get(j.name, j.limits)[0] if j.ends.low is None else j.ends.low - PAST_END,
                own.get(j.name, j.limits)[1] if j.ends.high is None else j.ends.high + PAST_END,
            )
            for j in robot.joint
            if j.ends
        },
    )
