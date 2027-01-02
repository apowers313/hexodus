"""JSON bodies of the HTTP requests under /api/v1 (section 12.3).

GET state is answered by guard.State; GET update by update.UpdateStatus; every POST update/... by update.UpdateResult.
Requests that have no answer in the table of section 12.3 are answered with 204 and no body.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, Field

from hexodus.wire.messages.common import (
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
from hexodus_robot.messages.network import Failure, KnownWifi, Password, WifiName, WifiNetwork
from hexodus_robot.messages.update import LogPart

Range = tuple[float, float]
_STAMP = r"[0-9]{6}-([0-9]{8}T[0-9]{6}Z|no-date)"
MEDIA_NAME = rf"^(picture-{_STAMP}\.jpg|video-{_STAMP}\.webm|recording-{_STAMP}\.mcap)$"
LONGEST_VIDEO = 1800.0  # seconds: about 230 MB
LEAST_FREE = 2_000_000_000  # bytes on the card: with less nothing is recorded

INTERFACE = "1.0"  # version of the public interface under /api/v1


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
    """GET session: the one answer that needs no sign-in. Then it holds the first three fields only."""

    name: Name  # of the robot
    signed_in: bool
    # Left out: the robot has a password. code: the code on its display sets it up. own_wifi: this is the page of its
    # own Wi-Fi, where being there is the proof. closed: nobody set it up within an hour of its start.
    setup: Maybe[Literal["code", "own_wifi", "closed"]] = None
    computer: Maybe[Name] = None  # name of this browser's computer
    assistant: Maybe[bool] = None  # whether the setup file names a key for it


class SetUp(Request):
    """POST setup, only while the robot has no password. On a network `code` and `password`; the answer signs in.
    On the robot's own Wi-Fi `password` and the Wi-Fi to join; the answer comes before the robot leaves."""

    code: Maybe[Annotated[str, Field(max_length=100)]] = None
    name: Maybe[Name] = None  # of this browser's computer, as for login
    password: Password  # of the robot. Empty: the one that was kept after a Wi-Fi that failed
    network: Maybe[WifiName] = None
    wifi_password: Maybe[Password] = None


class SetupInfo(Message):
    """GET setup, only on the robot's own Wi-Fi: what its page shows."""

    code: str  # of that Wi-Fi, so that the reader can compare it with the display
    page: str  # address of the robot's page once it is in another network
    networks: list[WifiNetwork]
    failed: Maybe[Failure] = None  # the last try, and with which network
    network: str = ""
    password_kept: bool = False


class WifiList(Message):
    """GET wifi: which networks the robot sees, the strongest first."""

    card: bool  # false: its computer has no Wi-Fi
    networks: list[WifiNetwork]
    # true: a Wi-Fi that is joined now is kept once a signed-in page came through it. Until then a start of the robot
    # brings back the earlier one. Left out: it is kept at once
    kept_when_opened: Maybe[bool] = None
    known: Maybe[list[KnownWifi]] = None  # those the robot joins by itself. Left out: none can be taken away


class ForgetWifi(Request):
    """POST wifi/forget."""

    network: WifiName
    confirmed: Maybe[Literal["wifi_in_use", "wifi_last"]] = None  # the refusal whose text the person has accepted


class JoinWifi(Request):
    """POST wifi. Answered when the robot is in it, or not. The network the robot was in before may be gone then."""

    network: WifiName
    password: Password


class NetworkInfo(Message):
    name: Maybe[str] = None  # of the Wi-Fi network
    can_join: Maybe[bool] = None  # true: there is a Wi-Fi card, and the host can join a network with it
    signal: Maybe[int] = None  # dBm, as the Wi-Fi card receives the access point. Left out: no Wi-Fi
    bars: Maybe[Annotated[int, Field(ge=1, le=4)]] = None  # the same in words: 1 weak, 2 fair, 3 good, 4 strong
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


class GpuMeters(Message):
    """The graphics processor. It has no memory of its own: it shares that of the computer."""

    load: Annotated[float, Field(ge=0, le=1)]
    clock: Maybe[tuple[float, float]] = None  # Hz: now, and the most it may have
    asleep: bool  # switched off because nobody uses it. It is not woken to be measured


class NetworkMeters(Message):
    received: float  # bytes a second
    sent: float
    errors: int  # broken or lost packets since the start of the computer
    again: int  # how often the connection was lost and made again since then


class SensorMeters(Message):
    """Rate and age are left out while nobody reads the sensor over this interface."""

    rate: Maybe[float] = None  # items a second
    age: Maybe[float] = None  # seconds since the newest one was taken
    # how often it went missing and came back while somebody read it, since the web program started. Left out: nothing
    # has come from it yet
    reconnects: Maybe[int] = None


class ProgramMeters(Message):
    load: float  # 1: one core is busy
    memory: int  # bytes that it holds itself, without files that it has read
    memory_limit: Maybe[int] = None  # with more it is ended
    runs: Seconds  # since its start
    restarts: Maybe[int] = None  # seen since the web program started; it looks once a minute


class Meters(Message):
    """GET meters: for finding a fault. Read only when somebody asks. What this computer cannot tell is left out."""

    now: Seconds
    up: Seconds  # since the start of the computer
    load: Annotated[float, Field(ge=0, le=1)]  # share of all cores in use
    cores: list[float]  # the same for each
    clock: Maybe[tuple[float, float]] = None  # Hz of the processor: now, and the most it may have at this moment
    slowed: Maybe[bool] = None  # it may have less than before: too hot, or the supply is weak
    memory: tuple[int, int]  # bytes: available, all
    temperature: Maybe[float] = None  # degrees Celsius, the hottest place
    temperatures: dict[str, float]  # by place
    slows_at: Maybe[float] = None  # degrees Celsius
    off_at: Maybe[float] = None  # there the computer switches itself off
    gpu: Maybe[GpuMeters] = None
    input_voltage: Maybe[float] = None  # volts that reach the computer, not the servos
    input_power: Maybe[float] = None  # watts that the computer takes
    storage: Maybe[tuple[int, int]] = None  # bytes: free, all
    written: Maybe[int] = None  # bytes written to the card since the start of the computer
    writing: Maybe[float] = None  # bytes a second
    network: dict[str, NetworkMeters]  # by interface
    usb_again: Maybe[int] = None  # how often a USB device appeared anew since the start of the computer
    programs: dict[str, ProgramMeters]  # ours. Empty where systemd does not run them
    battery_lowest: Maybe[float] = None  # volts, of the last minute
    sensors: dict[str, SensorMeters] = Field(default_factory=dict)  # imu: the motion sensor
    counters: dict[Code, int] = Field(default_factory=dict)  # those of GET state
    lost: dict[JointName, int] = Field(default_factory=dict)  # answers that a servo did not give, as in GET state


class DisplayText(Request):
    """POST display: the second line of the robot's small display, in place of its name and address."""

    text: Annotated[str, Field(pattern=r"^[ -~]{0,18}$")]  # empty: ends the text before
    seconds: Annotated[float, Field(gt=0, le=3600)] = 10  # then name and address return


class ApplicationKey(Message):
    """With a key a program signs in. The robot keeps only what it needs to check it, and cannot show it again."""

    id: str  # for the two requests below; it opens nothing
    name: Name
    created: Maybe[str] = None  # RFC 3339. Left out when it is not known, as for the key of an older release
    used: Maybe[str] = None  # the last time. Left out: never, or the clock was not set


class ApplicationKeys(Message):
    """GET application-keys, the oldest first."""

    keys: list[ApplicationKey]


class NewApplicationKey(Request):
    """POST application-keys."""

    name: Name


class ApplicationKeyMade(Message):
    """Answer of POST application-keys and POST application-keys/{id}: shown once."""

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


class LegInfo(Message):
    name: str
    title: str
    joints: list[JointName]
    hip_at: Vector


class GaitInfo(Message):
    """A way to set the feet that a walk may ask for by name. Without a name the robot chooses by the speed."""

    name: Code
    title: str
    text: str
    max_speed: Vector  # a faster walk with this gait is slowed down to this


class SensorInfo(Message):
    name: Code
    title: str
    kinds: list[Code]
    frame: str
    rate: float  # items a second
    blind: Maybe[list[Range]] = None  # directions it cannot see, radians


class BatteryLimits(Message):
    """Volts, judged over 10 s (section 10.4). Left out where the supply is not a battery."""

    warning: Maybe[int] = None  # percent of charge below which the guard warns; left out: the charge is not worked out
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
    gaits: list[GaitInfo]
    max_tilt: float  # radians
    lie_down_after: float  # seconds that it stands with nobody in control; what counts now
    battery: Maybe[BatteryLimits] = None
    joints: list[JointInfo]
    legs: list[LegInfo]
    actions: list[Literal["walk", "pose", "stand", "lie_down", "joints", "gripper"]]
    pose_limits: dict[Literal["height", "roll", "pitch"], Range]
    poses: dict[Code, dict[JointName, float]]
    pose_titles: dict[Code, str]  # for people, where the name in words does not serve
    sensors: list[SensorInfo]
    outline: list[Range]  # corners of the body from above, meters, for the drawing
    texts: dict[Code, str]  # stop_button, supply_switch: where they are, in words
    places: Maybe[dict[Code, Range]] = None  # the same from above, meters: ahead and left of the body's middle
    replay: Maybe[str] = None  # this is no robot but a recording that is played: the name of its file


MediaName = Annotated[str, Field(pattern=MEDIA_NAME)]


class MediaFile(Message):
    """A picture, video or recording on the robot. `time` is left out when the clock was not set."""

    name: MediaName
    kind: Literal["picture", "video", "recording"]
    bytes: int
    time: Maybe[str] = None  # RFC 3339, when it was begun
    seconds: Maybe[Seconds] = None  # length of a finished video or recording


class MediaList(Message):
    """GET media, newest first."""

    files: list[MediaFile]
    room: int  # bytes that pictures, videos and recordings may still take


class NewVideo(Request):
    """POST video. Without `seconds` it goes on until POST video/end, and for half an hour at most."""

    seconds: Maybe[Annotated[float, Field(ge=1, le=LONGEST_VIDEO)]] = None


class VideoNow(Message):
    name: MediaName
    seconds: Seconds  # since it was begun
    longest: Seconds  # it ends by itself then
    waiting: bool  # the camera sends nothing now; the video goes on when it does


class VideoEnd(Message):
    name: MediaName
    why: Literal["asked", "time", "no_space", "failed"]


class VideoState(Message):
    """GET video, and the answer of POST video and POST video/end."""

    video: Maybe[VideoNow] = None  # left out: none is being recorded
    last: Maybe[VideoEnd] = None  # since the start of the recorder


class NewRecording(NewVideo):
    """POST recording. Without `seconds` it goes on until POST recording/end, and for half an hour at most."""


class RecordingNow(Message):
    name: MediaName
    seconds: Seconds  # since it was begun
    longest: Seconds  # it ends by itself then
    bytes: int  # on the card so far
    pictures: int  # of the camera, kept so far
    missed: int  # pictures of the camera that are not in it: the card or the processor was too slow
    waiting: bool  # the camera sends nothing now; all else goes on, and pictures do when it does


class RecordingState(Message):
    """GET recording, and the answer of POST recording and POST recording/end."""

    recording: Maybe[RecordingNow] = None  # left out: none is being made
    last: Maybe[VideoEnd] = None  # since the start of the recorder


class ReplayState(Message):
    """GET replay, and the answer of POST replay: where the recording is that is played."""

    at: Seconds  # since its beginning
    length: Seconds
    paused: bool
    time: str  # RFC 3339: the time of day that is played


class SetReplay(Request):
    """POST replay. What is left out stays."""

    paused: Maybe[bool] = None
    at: Maybe[Seconds] = None  # goes to this place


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
    battery_warning: int  # percent; what counts from the next start of the programs
    ignored: list[Mistake]  # chimes and entries of the calibration that cannot be used. The robot moves


class ChimeText(Request):
    """POST chimes/check and chimes/play: notes as "C7:0.21 -:0.03 C6:0.42", short enough for `situation`."""

    chime: Annotated[str, Field(max_length=1000)]
    situation: Maybe[Code] = None


class SetChime(Request):
    """POST chimes: what is heard from now on. "off": nothing."""

    situation: Code
    chime: Annotated[str, Field(max_length=1000)]


class Chime(Message):
    """`notes`: when each begins, hertz, seconds. A wrong one has no notes, and says what is wrong."""

    chime: str
    notes: list[tuple[float, float, float]]
    seconds: float
    problem: Maybe[str] = None


class ChimeRow(Message):
    """One situation in which the robot is heard."""

    name: Code
    title: str
    longest: float  # seconds
    chime: Chime  # what is heard now
    original: str
    problem: Maybe[str] = None  # with what stands in the settings file or was set on the page


class LibraryChime(Message):
    title: str
    chime: Chime


class Chimes(Message):
    """GET chimes."""

    sounds: bool  # false: the owner's settings silence all
    situations: list[ChimeRow]
    library: list[LibraryChime]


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


def _is_time(text: str) -> str:
    datetime.fromisoformat(text)  # raises ValueError for the 31st of February
    return text


LogTime = Annotated[str, Field(pattern=r"^[0-9]{4}(-[0-9]{2}){2}T[0-9]{2}(:[0-9]{2}){2}\.[0-9]{6}Z$")]


class AskLogLines(Request):
    """What may stand behind the address of GET logs/lines."""

    lines: Annotated[int, Field(strict=False, ge=1, le=500)] = 200
    before: Maybe[Annotated[LogTime, AfterValidator(_is_time)]] = None  # as an answer gave it
    part: Maybe[LogPart] = None


class LogLine(Message):
    time: LogTime
    part: LogPart
    text: str  # of a longer one the first 1000 letters
    result: Maybe[Literal["ok", "wrong", "not_checked"]] = None  # of a line of the system check


class LogLines(Message):
    """GET logs/lines, newest first."""

    lines: list[LogLine]
    before: Maybe[LogTime] = None  # asks for older ones; left out: there are none. It may come with no line at all


class SetBatteryWarning(Request):
    """POST settings/battery-warning."""

    percent: Annotated[int, Field(ge=5, le=50)]


class SetLieDownAfter(Request):
    """POST settings/lie-down-after."""

    seconds: Annotated[float, Field(ge=10, le=600)]


class TiltCalibration(Request):
    acceleration: Vector  # mean at rest on level ground, m/s2
    turn: Vector  # mean at rest, rad/s


class Calibration(Request):
    """POST calibration."""

    tilt: TiltCalibration


class Sides(Message):
    """Angles on the lower and the upper side of a joint, radians. One may be missing."""

    low: Maybe[float] = None
    high: Maybe[float] = None


class SelfCheckServo(Message):
    joint: JointName
    title: str
    servo: Maybe[int] = None  # the number on the servo
    result: Literal["not_checked", "in_progress", "good", "attention"]
    text: str  # what was found, and what to do
    reached: Maybe[Sides] = None  # how far it turned
    ends: Maybe[Sides] = None  # where its own metal ended it
    drawn: Maybe[Sides] = None  # where it should, by the drawing
    held: Maybe[Sides] = None  # where something else held it inside its range
    set: Maybe[str] = None  # what the robot set by itself


class SelfCheck(Message):
    """GET self-check: how the check of the servos goes on, or what the last one found. All servos are always listed."""

    running: bool
    doing: str  # what the robot tries now
    left: Annotated[int, Field(ge=0)]  # seconds, about
    takes: Annotated[int, Field(ge=0)]  # seconds, all of it
    time: Maybe[str] = None  # when it ended, RFC 3339; left out when the clock was not set
    ended: Maybe[str] = None  # why it ended before all servos were checked
    notes: list[str]  # what concerns no single servo
    can_undo: bool = False  # the robot has set something by itself, and POST self-check/undo takes it back
    servos: list[SelfCheckServo]


class ShutDown(Message):
    """The computer shuts down now. Only somebody at the robot can turn it on again."""

    within: Annotated[
        float, Field(gt=0)
    ]  # seconds. Who still answers after that did not shut down; who is silent may still be at work


class InstallUpdate(Request):
    """POST update/install."""

    version: Version
