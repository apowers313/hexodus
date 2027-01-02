"""robot.toml: everything the software knows about one robot (section 11.2)."""

from collections.abc import Mapping
from fnmatch import fnmatchcase
from itertools import pairwise
from typing import Annotated, Any, Literal, Self

from pydantic import Field, model_validator

from hexodus_robot.tomlfile import At, FileModel

Id = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Range = tuple[float, float]
Vector = tuple[float, float, float]
Positive = Annotated[float, Field(gt=0)]


class Temperature(FileModel):
    """Degrees Celsius. The guard refuses walking at `warn` and lies down at `lie_down`."""

    warn: Annotated[float, Field(ge=20, le=100)]
    lie_down: Annotated[float, Field(ge=20, le=100)]


class Gripper(FileModel):
    """Angles, and how far the closed gripper presses on what it holds (11.5)."""

    closed: float
    open: float
    squeeze: Annotated[float, Field(gt=0, le=0.5)]


class Ends(FileModel):
    """Angles beyond the limits at which the joint's own metal ends it, as drawn. No gait or program goes there."""

    low: float | None = None
    high: float | None = None


class Joint(FileModel):
    name: Id
    title: Annotated[str, Field(min_length=1, max_length=40)]
    kind: Literal["position"]  # "velocity" is reserved for wheels (11.1)
    number: int | None = None  # as people find it on the servo
    wire: dict[str, int | float | str]  # only the board driver and the simulator read this
    limits: Range  # radians
    ends: Ends | None = None  # left out: nothing solid ends it, or nobody knows where
    speed: Positive  # rad/s
    group: Id
    direct: bool = False  # may stand in a wish
    keep_within: Annotated[float, Field(gt=0, le=0.5)] = 0.02  # radians, see 10.3
    blocked_at: Annotated[float, Field(gt=0, le=1)] = 0.087  # radians: mean error over a step cycle, see 10.4
    zero_within: Annotated[float, Field(ge=0, le=0.5)] = 0.02  # how far a calibration may move the zero point
    temperature: Temperature | None = None  # left out: this servo has none
    gripper: Gripper | None = None
    words: tuple[str, str] | None = None  # directions of smaller and of larger angles, for people


class PairLimit(FileModel):
    """factors[0] * joints[0] + factors[1] * joints[1] <= max."""

    joints: tuple[Id, Id]
    factors: tuple[float, float]
    max: float


class Leg(FileModel):
    """A foot, seen from the body with hip angle a, upper angle b and lower angle c:

    direction = zero[0] + a; upper = zero[1] + b; lower = zero[2] + b + c
    reach = lengths[0] + lengths[1] * cos(upper) + lengths[2] * cos(lower)
    foot = hip_at + (reach * cos(direction), reach * sin(direction), lengths[1] * sin(upper) + lengths[2] * sin(lower))
    """

    name: Id
    title: Annotated[str, Field(min_length=1, max_length=40)]
    joints: tuple[Id, Id, Id]
    hip_at: Vector  # meters, in the body
    lengths: tuple[Positive, Positive, Positive]  # meters
    zero: Vector  # radians: where the links point while the joints are at 0


class PoseRange(FileModel):
    height: Range  # meters, floor to the origin of the body
    roll: Range
    pitch: Range


class Speed(FileModel):
    x: Annotated[float, Field(ge=0)]
    y: Annotated[float, Field(ge=0)]
    turn: Annotated[float, Field(ge=0)]


class Body(FileModel):
    outline: Annotated[list[Range], Field(min_length=3, max_length=40)]  # from above, meters, for drawings
    max_ending: Annotated[float, Field(gt=0, le=5)]  # seconds
    step_cycle: Annotated[float, Field(gt=0, le=10)] = 1.0  # seconds of the slowest gait, see 10.4
    max_tilt: Annotated[float, Field(gt=0, le=1.57)] = 0.61  # radians, 35 degrees
    posture_within: Annotated[float, Field(gt=0, le=2)] = 0.35  # radians a leg joint may be off a stored posture
    max_speed: Speed | None = None  # with `motion` only
    pose: PoseRange | None = None  # with `motion` only


class Gait(FileModel):
    """One that a walk may ask for by name. Our walking program knows them; see motion/legged.py."""

    name: Id
    title: Annotated[str, Field(min_length=1, max_length=40)]
    text: Annotated[str, Field(min_length=1, max_length=200)]  # for people, one sentence
    max_speed: Speed  # what it can do alone in each direction


class Step(FileModel):
    """One pose of a stored list. A joint not named keeps its position."""

    seconds: Positive  # at least; longer when a joint would exceed its speed
    joints: dict[str, float]  # names may hold * and ?; checked files hold plain names only


class PoseLists(FileModel):
    stand: list[Step] = Field(default_factory=list[Step])
    lie_down: list[Step] = Field(default_factory=list[Step])
    rest_limb: list[Step] = Field(default_factory=list[Step])  # for a hot servo of the limb alone
    raise_limb: list[Step] = Field(default_factory=list[Step])  # before rest_limb, when the limb lies elsewhere


class Sensor(FileModel):
    name: Id
    title: Annotated[str, Field(min_length=1, max_length=40)]
    kinds: Annotated[list[Id], Field(min_length=1)]
    socket: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,40}\.sock$")]
    frame: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,60}$")]  # a link of robot.urdf
    rate: Positive  # items a second
    blind: list[Range] = Field(
        default_factory=list[Range]
    )  # radians, counterclockwise from ahead: what the robot's own body hides


class Drop(FileModel):
    """Volts that the battery loses while the servos hold, and while the robot walks."""

    holding: Annotated[float, Field(ge=0, le=3)]
    walking: Annotated[float, Field(ge=0, le=3)]


class Power(FileModel):
    """Volts, each judged over 10 s (10.4). A supply that is not a battery has none."""

    battery: bool
    refuse_walk: float | None = None
    lie_down: float | None = None
    unlock: float | None = None
    power_off: float | None = None
    charge: list[Range] | None = None  # volts at rest and percent, both rising from (lie_down, 0) to 100
    drop: Drop | None = None

    @model_validator(mode="after")
    def _complete(self) -> Self:
        needed = [self.power_off, self.lie_down, self.refuse_walk, self.unlock]
        values = [v for v in needed if v is not None]
        if self.battery and (len(values) < len(needed) or values != sorted(values)):
            raise ValueError("a battery needs power_off < lie_down < refuse_walk < unlock")
        if not self.battery and (values or self.charge or self.drop):
            raise ValueError("only a battery has thresholds, a charge and a drop")
        if self.charge is not None and (
            len(self.charge) < 2
            or self.charge[0] != (self.lie_down, 0)
            or self.charge[-1][1] != 100
            or any(a[0] >= b[0] or a[1] >= b[1] for a, b in pairwise(self.charge))
        ):
            raise ValueError("charge must rise from [lie_down, 0] to [volts, 100]")
        return self


class RobotFile(FileModel):
    format: Literal[1]
    name: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,39}$")]
    title: Annotated[str, Field(min_length=1, max_length=40)]
    driver: Id
    motion: Literal["legged"] | None = None  # which body model walks; left out: the robot only stands and lies
    rounds_per_second: Annotated[int, Field(ge=5, le=200)]
    device: dict[Id, dict[str, Any]]
    joint: Annotated[list[Joint], Field(min_length=1, max_length=64)]
    pair_limit: list[PairLimit] = Field(default_factory=list[PairLimit])
    leg: list[Leg] = Field(default_factory=list[Leg])
    body: Body
    gait: list[Gait] = Field(default_factory=list[Gait])  # with `motion` only
    pose_list: PoseLists = PoseLists()
    limb_pose: dict[Id, dict[Id, float]] = Field(default_factory=dict[Id, dict[Id, float]])
    limb_pose_title: dict[Id, Annotated[str, Field(min_length=1, max_length=40)]] = Field(
        default_factory=dict[Id, str]
    )  # for people, where the name of the pose does not serve
    sensor: list[Sensor] = Field(default_factory=list[Sensor])
    power: dict[Annotated[str, Field(pattern=r"^[a-z0-9-]{1,40}$")], Power]
    texts: dict[Id, str] = Field(default_factory=dict[Id, str])  # where to find buttons and switches, for people
    places: dict[Id, Range] = Field(default_factory=dict[Id, Range])  # the same from above, meters, for drawings

    @model_validator(mode="after")
    def _fits_together(self) -> Self:
        joints = {j.name: j for j in self.joint}
        _unique("joint", [j.name for j in self.joint])
        _unique("leg", [leg.name for leg in self.leg])
        _unique("sensor", [s.name for s in self.sensor])
        _unique("gait", [g.name for g in self.gait])
        for i, gait in enumerate(self.gait):
            most = self.body.max_speed if self.motion else None
            if not most or any(getattr(gait.max_speed, k) > getattr(most, k) for k in ("x", "y", "turn")):
                raise At(("gait", i, "max_speed"), "is faster than max_speed of the body allows")
        for i, joint in enumerate(self.joint):
            _check_joint(("joint", i), joint)
        for i, pair in enumerate(self.pair_limit):
            _known(("pair_limit", i, "joints"), pair.joints, joints)
        for i, leg in enumerate(self.leg):
            _known(("leg", i, "joints"), leg.joints, joints)
        if self.motion and not (self.body.max_speed and self.body.pose):
            raise At(("body",), "needs max_speed and pose, because the robot has a value for motion")
        if self.body.pose:
            for part in ("height", "roll", "pitch"):
                _rising(("body", "pose", part), getattr(self.body.pose, part))
        for name, pose in self.limb_pose.items():
            _known(("limb_pose", name), pose, joints)
            for joint in pose:
                if not joints[joint].direct:
                    raise At(("limb_pose", name, joint), "is not a joint that may be moved directly")
            self._check_pose(("limb_pose", name), pose)
        for name in self.limb_pose_title:
            if name not in self.limb_pose:
                raise At(("limb_pose_title", name), "is not a pose of limb_pose")
        self._check_lists(joints)
        return self

    def _check_lists(self, joints: Mapping[str, Joint]) -> None:
        for name in ("stand", "lie_down", "rest_limb", "raise_limb"):
            steps: list[Step] = getattr(self.pose_list, name)
            for i, step in enumerate(steps):
                path = ("pose_list", name, i, "joints")
                # Later readers, the guard among them, find plain names only.
                plain = expand(step.joints, list(joints), path)
                step.joints.clear()
                step.joints.update(plain)
                self._check_pose(path, plain)

    def _check_pose(self, path: tuple[str | int, ...], pose: Mapping[str, float]) -> None:
        for joint in self.joint:
            low, high = joint.limits
            if joint.name in pose and not low <= pose[joint.name] <= high:
                raise At((*path, joint.name), "is outside the limits of this joint", f"{low} to {high}")
        for pair in self.pair_limit:
            a, b = pair.joints
            if a in pose and b in pose and pair.factors[0] * pose[a] + pair.factors[1] * pose[b] > pair.max:
                raise At(path, f"{a} and {b} together break their pair limit")

    @property
    def round_seconds(self) -> float:
        return 1 / self.rounds_per_second

    def actions(self) -> list[Literal["walk", "pose", "stand", "lie_down", "joints", "gripper"]]:
        """What this robot can be asked for (12.3)."""
        has = {
            "walk": self.motion is not None,
            "pose": self.motion is not None,
            "stand": bool(self.pose_list.stand),
            "lie_down": bool(self.pose_list.lie_down),
            "joints": self.motion is not None and any(j.direct for j in self.joint),
            "gripper": self.motion is not None and any(j.direct and j.gripper for j in self.joint),
        }
        return [action for action in ("walk", "pose", "stand", "lie_down", "joints", "gripper") if has[action]]


def expand(pose: Mapping[str, float], names: list[str], path: tuple[str | int, ...]) -> dict[str, float]:
    """{"*_upper": 0.9} -> one entry for each joint that fits, in the order of the joints."""
    found: dict[str, float] = {}
    for pattern, value in pose.items():
        fitting = [name for name in names if fnmatchcase(name, pattern)]
        if not fitting:
            raise At((*path, pattern), "fits no joint")
        for name in fitting:
            if name in found:
                raise At((*path, pattern), f"names {name} a second time")
            found[name] = value
    return {name: found[name] for name in names if name in found}


def _unique(what: str, names: list[str]) -> None:
    for i, name in enumerate(names):
        if name in names[:i]:
            raise At((what, i, "name"), f"{name} is there twice")


def _known(path: tuple[str | int, ...], names: Any, joints: Mapping[str, Joint]) -> None:
    for name in names:
        if name not in joints:
            raise At(path, f"{name} is not a joint of this robot")


def _rising(path: tuple[str | int, ...], pair: Range) -> None:
    if any(low >= high for low, high in pairwise(pair)):
        raise At(path, "must be the lowest value, then the highest")


def _check_joint(path: tuple[str | int, ...], joint: Joint) -> None:
    _rising((*path, "limits"), joint.limits)
    if joint.temperature and joint.temperature.warn >= joint.temperature.lie_down:
        raise At((*path, "temperature"), "warn must be lower than lie_down")
    low, high = joint.limits
    ends = joint.ends or Ends()
    if ends.low is not None and ends.low > low:
        raise At((*path, "ends", "low"), "is inside its limits", f"at most {low}")
    if ends.high is not None and ends.high < high:
        raise At((*path, "ends", "high"), "is inside its limits", f"at least {high}")
    grip = joint.gripper
    if grip:
        for name, angle in (("closed", grip.closed), ("open", grip.open)):
            if not low <= angle <= high:
                raise At((*path, "gripper", name), "is outside the limits of this joint", f"{low} to {high}")
        if grip.squeeze >= min(joint.keep_within, joint.blocked_at):
            raise At((*path, "gripper", "squeeze"), "must be smaller than keep_within and blocked_at")
