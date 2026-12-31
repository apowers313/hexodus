"""JSON bodies of the HTTP requests under /api/v1 (section 12.3).

GET state is answered by guard.State; GET update by update.UpdateStatus; every POST update/... by update.UpdateResult.
Requests that have no answer in the table of section 12.3 are answered with 204 and no body.
"""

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


class ComputerName(Request):
    """POST computer-name: another name for the browser that sends it. Its open `live` connections keep the old one."""

    name: Name


class SessionInfo(Message):
    """GET session: the one answer that needs no sign-in. Then it holds the first two fields only."""

    name: Name  # of the robot
    signed_in: bool
    computer: Maybe[Name] = None  # name of this browser's computer
    program_key: Maybe[bool] = None  # whether one has been made
    assistant: Maybe[bool] = None  # whether the setup file names a key for it


class NetworkInfo(Message):
    name: Maybe[str] = None  # of the Wi-Fi network
    signal: Maybe[int] = None  # dBm
    addresses: list[str]


class ComputerInfo(Message):
    """GET computer: the page asks every few seconds. What this computer cannot tell is left out."""

    now: Seconds
    title: str  # of the board
    up: Seconds  # since its start
    clock_set: bool  # false: the page says "time not set" and shows ages
    temperature: Maybe[float] = None  # degrees Celsius, the hottest place
    load: Annotated[float, Field(ge=0, le=1)]  # share of all cores in use
    memory: tuple[int, int]  # bytes: available, all
    storage: tuple[int, int]  # bytes: free, all
    network: Maybe[NetworkInfo] = None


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
    zero: float  # in force, radians. A new calibration adds it to `measured` to get the uncorrected angle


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


class BatteryLimits(Message):
    """Volts, judged over 10 s (section 10.4). Left out where the supply is not a battery."""

    caution: Maybe[float] = None  # the page's own warning; the guard has no rule for it
    refuse_walk: float
    lie_down: float
    unlock: float


class RobotInfo(Message):
    """GET robot. What the robot does not have is absent."""

    name: Name  # of this robot, for example robot-7f3a
    title: str  # of its model
    release: Version
    own_build: Maybe[bool] = None  # true: files of the release have been replaced by the owner's (section 18)
    interface: str
    board: str
    round_seconds: float
    max_speed: Maybe[Vector] = None
    max_tilt: float  # radians
    lie_down_after: float  # seconds that it stands with nobody in control
    battery: Maybe[BatteryLimits] = None
    joints: list[JointInfo]
    legs: list[LegInfo]
    actions: list[Literal["walk", "pose", "stand", "lie_down", "joints", "gripper"]]
    pose_limits: dict[Literal["height", "roll", "pitch"], Range]
    poses: dict[Code, dict[JointName, float]]
    sensors: list[SensorInfo]
    outline: list[Range]  # corners of the body from above, meters, for the drawing
    texts: dict[Code, str]  # stop_button, supply_switch: where they are, in words
    places: Maybe[dict[Code, Range]] = None  # the same from above, meters: ahead and left of the body's middle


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
    """In uncorrected angles u = measured + zero in force: `zero` is u in the drawn zero pose, `range` is u - `zero`.

    The web program adds the offset that the servo stores.
    """

    range: Range
    zero: float


class TiltCalibration(Request):
    acceleration: Vector  # mean at rest on level ground, m/s2
    turn: Vector  # mean at rest, rad/s


class Calibration(Request):
    """POST calibration. Joints that are left out stay as they are."""

    joints: Annotated[dict[JointName, JointCalibration], Field(max_length=64)] = Field(default_factory=dict)
    tilt: Maybe[TiltCalibration] = None


class SelfCheckServo(Message):
    joint: JointName
    title: str
    servo: Maybe[int] = None  # the number on the servo
    result: Literal["good", "attention", "not_checked"]
    text: str  # what was found, and what to do


class SelfCheck(Message):
    """GET self-check: how the check of the servos goes on, or what the last one found. Empty before the first."""

    running: bool
    doing: str  # what the robot tries now
    left: Annotated[int, Field(ge=0)]  # seconds, about
    takes: Annotated[int, Field(ge=0)]  # seconds, all of it
    time: Maybe[str] = None  # when it ended, RFC 3339; left out when the clock was not set
    ended: Maybe[str] = None  # why it ended before all servos were checked
    notes: list[str]  # what concerns no single servo
    servos: list[SelfCheckServo]


class InstallUpdate(Request):
    """POST update/install."""

    version: Version
