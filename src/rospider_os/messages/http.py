"""JSON bodies of the HTTP requests under /api/v1 (section 12.3). Answers without a model here have no body."""

from typing import Annotated, Literal

from pydantic import Field

from rospider_os.messages.common import (
    Code,
    JointName,
    Maybe,
    Message,
    Name,
    Party,
    Reason,
    Request,
    Seconds,
    Vector,
    Version,
)

Range = tuple[float, float]


class Login(Request):
    """POST login. `name` is what the others see: as delivered the kind of computer."""

    password: Annotated[str, Field(max_length=1024)]
    name: Name


class NewPassword(Request):
    """POST password."""

    current: Annotated[str, Field(max_length=1024)]
    new: Annotated[str, Field(min_length=15, max_length=1024)]


class ProgramKey(Message):
    """Answer of POST program-key: shown once."""

    key: str


class StopRequest(Request):
    """POST stop; the body may be left out."""

    reason: Reason = ""


class ErrorDetail(Message):
    code: Code
    message: str
    part: Maybe[str] = None
    allowed: Maybe[Range] = None
    holder: Maybe[Party] = None
    reason: Maybe[Reason] = None
    by: Maybe[Party] = None


class ErrorBody(Message):
    """Body of every refused request."""

    error: ErrorDetail


class JointInfo(Message):
    name: JointName
    title: str
    servo: Maybe[int] = None  # the number on the servo
    limits: Range  # in force: robot file, calibration, owner's file
    speed: float
    group: str
    direct: bool
    opening: Maybe[Range] = None  # gripper: angle when closed, angle when open
    temperature: Maybe[Range] = None  # warn, lie down
    words: Maybe[tuple[str, str]] = None  # toward smaller and toward larger angles
    calibrated: bool


class LegInfo(Message):
    name: str
    title: str
    joints: list[JointName]
    hip_at: Vector


class SensorInfo(Message):
    name: Code
    title: str
    kinds: list[Code]
    frame: str
    rate: float  # items a second
    blind: Maybe[list[Range]] = None  # directions it cannot see, radians


class RobotInfo(Message):
    """GET robot. What the robot does not have is absent."""

    name: Name  # of this robot, for example robot-7f3a
    title: str  # of its model
    release: Version
    interface: str
    board: str
    round_seconds: float
    max_speed: Maybe[Vector] = None
    joints: list[JointInfo]
    legs: list[LegInfo]
    actions: list[Literal["walk", "pose", "stand", "lie_down", "joints", "gripper"]]
    pose_limits: dict[Literal["height", "roll", "pitch"], Range]
    poses: dict[Code, dict[JointName, float]]
    sensors: list[SensorInfo]
    outline: list[Range]  # corners of the body from above, meters, for the drawing
    texts: dict[Code, str]  # stop_button, clear_button, supply_switch: where they are, in words


class StopEntry(Message):
    """One line of GET stops, newest first."""

    boot: str
    now: Seconds
    time: Maybe[str] = None  # RFC 3339; left out when the clock was not set
    by: Party
    reason: Reason
    part: Maybe[JointName] = None


class Stops(Message):
    stops: list[StopEntry]


class SettingRow(Message):
    """One setting in GET settings. `value` is JSON text of any shape, so it is a string here."""

    path: str
    value: str
    origin: str  # "default", or the file that set it
    unit: Maybe[str] = None
    text: str
    range: Maybe[str] = None
    default: Maybe[str] = None


class Mistake(Message):
    file: str
    line: Maybe[int] = None
    path: Maybe[str] = None
    reason: str
    allowed: Maybe[str] = None


class SettingsReport(Message):
    """GET settings. With mistakes, `values` are the last good ones."""

    values: list[SettingRow]
    mistakes: list[Mistake]


class CheckItem(Message):
    name: Code
    title: str
    ok: Maybe[bool] = None  # left out: could not be checked
    text: str
    fix: Maybe[str] = None


class CheckReport(Message):
    """GET check."""

    now: Seconds
    time: Maybe[str] = None
    items: list[CheckItem]


class JointCalibration(Request):
    range: Range
    zero: float = 0.0  # radians: what the joint measures in the drawn zero pose
    offset: Maybe[int] = None  # stored in the servo at that time


class TiltCalibration(Request):
    acceleration: Vector  # mean at rest on level ground, m/s2
    turn: Vector  # mean at rest, rad/s


class Calibration(Request):
    """POST calibration. Joints that are left out stay as they are."""

    joints: Annotated[dict[JointName, JointCalibration], Field(max_length=64)] = Field(default_factory=dict)
    tilt: Maybe[TiltCalibration] = None


class InstallUpdate(Request):
    """POST update/install."""

    version: Version
