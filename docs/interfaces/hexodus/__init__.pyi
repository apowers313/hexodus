"""The whole Python interface, section 12.2 of the architecture. Package hexodus: no ROS, Python 3.12 or newer, needs httpx, websockets, numpy, Pillow.

THREE LEVELS, one lease, one set of limits, one Stop.
  1 WAIT    stand, lie_down, walk, pose, move_joints, follow, gripper: return when done. The package does the timing.
  2 STREAM  drive: one wish for the whole robot. Valid 0.5 s. Call it 5 to 30 times a second. Limb and gripper joints, not legs.
  3 INSIDE  an own gait (package hexodus_robot.motion, on the robot or in the simulator): called once in every round, all joints.
Meters, radians, seconds. x forward, y left, z up. `taken` is seconds on the robot's never-jumping clock.
"""
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Literal, NamedTuple, Self
import numpy as np
from numpy.typing import NDArray

Floats = NDArray[np.float64]
Kind = Literal["color", "gray", "depth"] | str       # any other word: a table the camera program computes, e.g. "features"

class Velocity(NamedTuple):
    forward: float                                   # m/s
    left: float                                      # m/s
    turn: float                                      # rad/s
@dataclass(frozen=True)
class Party:
    kind: str                                        # page, program, ros, assistant, button, guard
    name: str
@dataclass(frozen=True)
class Media:                                         # a picture, video or recording kept on the robot
    name: str
    kind: str                                        # picture, video, recording
    bytes: int
    time: str | None                                 # when it was begun, UTC. None: the robot's clock was not set
    seconds: float | None                            # length of a finished video or recording
@dataclass(frozen=True)
class Replay:                                        # where the recording is that is played in place of a robot
    at: float                                        # seconds since its beginning
    length: float
    paused: bool
    time: str                                        # the time of day that is played, UTC
@dataclass(frozen=True)
class Joint:
    limits: tuple[float, float]                      # those in force: robot file, calibration, owner's file
    speed: float
    group: str                                       # "legs", "limb", "gripper"
    direct: bool                                     # may stand in drive, move_joints, follow
    opening: tuple[float, float] | None              # gripper only: angle when closed, angle when open
@dataclass(frozen=True)
class Gait:                                          # a way to set the feet
    text: str                                        # one sentence for people
    max_speed: Velocity                              # a faster walk with this gait is slowed down to this
@dataclass(frozen=True)
class Description:                                   # GET robot
    name: str
    round_seconds: float
    joints: Mapping[str, Joint]                      # in the order of every joint array
    actions: frozenset[str]                          # walk, pose, stand, lie_down, joints, gripper: what this robot has
    max_speed: Velocity | None                       # a faster walk is slowed down to this. None: it does not walk
    poses: Mapping[str, Mapping[str, float]]         # named limb poses
    pose_limits: Mapping[str, tuple[float, float]]   # height, roll, pitch: lowest, highest
    sensors: Mapping[str, Sequence[str]]             # name -> kinds
    urdf: str
    gaits: Mapping[str, Gait] = ...                  # wave, ripple, tripod: what walk() and drive() take by name
@dataclass(frozen=True)
class Battery:
    voltage: float | None                            # None: not known
    charge: float | None                             # percent, about; 0: it had to lie down. None: not known, or no battery
@dataclass(frozen=True)
class Computer:                                      # the one in the robot. None: not known
    temperature: float | None                        # degrees Celsius
    load: float                                      # 0 to 1
    memory: tuple[float, float]                      # bytes: free, all
    storage: tuple[float, float]
    wifi: str | None                                 # name of the network
    signal: float | None                             # dBm
    bars: int | None                                 # the signal in words: 1 weak, 2 fair, 3 good, 4 strong
@dataclass(frozen=True)
class Joints:                                        # arrays in the order of Description.joints; nan: not known
    commanded: Floats
    measured: Floats
    taken: Floats                                    # when each was measured
    temperature: Floats
    voltage: Floats
@dataclass(frozen=True)
class Imu:                                           # the samples since the state before; complete only at rate=30
    taken: Floats                                    # n
    gyro: Floats                                     # n x 3
    acceleration: Floats                             # n x 3
class Moved(NamedTuple):
    commanded: tuple[float, float, float]            # x, y, turn
    estimated: tuple[float, float, float]
    speed: Velocity                                  # accepted: less than asked for where that was too fast
    by: Literal["lidar", "steps"]                    # measured, or calculated: then feet that slip are not noticed
    held_up: int                                     # how often it braked and began again because the walking program was late; each costs some way
@dataclass(frozen=True)
class Warn:                                          # something that is wrong now
    code: str                                        # servo_warm, battery_low, ...
    part: str | None                                 # the joint, where it is about one
    value: float | None                              # measured: degrees Celsius, volts
@dataclass(frozen=True)
class ControlEnd:
    taken: float
    who: Party                                       # had control
    reason: str
    by: Party | None
@dataclass(frozen=True)
class Event:
    round: int
    taken: float
    what: str                                        # stopped, stop_cleared, control_ended, plan_refused, ending_played, warning, ...
    reason: str                                      # also the code of a warning, and of the check that a plan failed
    by: Party | None
    part: str | None                                 # the joint it is about
    value: float | None                              # of a warning
@dataclass(frozen=True)
class State:
    round: int                                       # a jump shows skipped states
    taken: float                                     # when the guard sent it
    status: str                                      # watching, ready, moving, settling, stopped, lying_down, not_known
    force: str
    posture: str
    supply: str                                      # of the servos: on, off, not_known
    tilt: tuple[float, float] | None                 # roll, pitch of the body. None: not known
    holder: Party | None
    last_end: ControlEnd | None                      # why the last client in control lost it
    last_stop: Event | None
    warnings: Sequence[Warn]
    cannot: Mapping[str, str]                        # of arm, walk, pose, joints, stand and lie_down those refused now, also to a client in control -> error code
    lie_down_in: float | None                        # seconds until the robot lies down by itself. None: it will not
    velocity: Velocity                               # accepted
    moved: tuple[float, float, float]                # x, y, turn since the guard started: an estimate
    gripped: bool                                    # the gripper holds something
    battery: Battery
    joints: Joints
    imu: Imu

class Lens(NamedTuple):
    fx: float
    fy: float
    cx: float
    cy: float
    distortion: tuple[float, ...]
@dataclass(frozen=True)
class Frame:                                         # everything in it is from one exposure
    number: int
    taken: float                                     # when it reached the robot's computer. The exposure was earlier, by how much is not measured
    frame: str                                       # link in the URDF
    color: NDArray[np.uint8]                         # h x w x 3. Asking for a part that was not requested raises AttributeError
    gray: NDArray[np.uint8]                          # h x w
    depth: NDArray[np.float32]                       # h x w, meters; nan: no value
    lens: Mapping[str, Lens]                         # by kind
    def table(self, kind: str) -> NDArray[np.void]: ...   # named columns
    def save(self, path: str) -> None: ...           # the color picture; as it came when the name ends in .jpg
class Camera:
    def frame(self, *want: Kind, raw: bool = False, timeout: float = 10) -> Frame: ...            # default "color"; taken after the call
    def frames(self, *want: Kind, raw: bool = False, timeout: float = 10) -> Iterator[Frame]: ...  # newest wins
@dataclass(frozen=True)
class Scan:
    number: int
    taken: float                                     # first ray
    seconds: float                                   # first to last ray
    angles: NDArray[np.float32]
    ranges: NDArray[np.float32]                      # nan: no value
    strength: NDArray[np.float32]
    own: NDArray[np.bool_]                           # true: the ray met the robot itself, a leg for example
    floor: NDArray[np.bool_]                         # true: the ray met the floor, because the body leans
    def nearest(self, start: float, end: float) -> float | None: ...   # of what is neither the robot nor the floor. None: not known
class Lidar:
    def scan(self, timeout: float = 2) -> Scan: ...
    def scans(self, timeout: float = 2) -> Iterator[Scan]: ...
@dataclass(frozen=True)
class Item:
    number: int
    taken: float
    info: Mapping[str, object]                       # the answer line of section 11.6
    data: bytes
class Sensor:                                        # a sensor for which this package has no class
    # Through the web server one key has at most 4 sensor connections, and a stream or a call that waits has one each. A fifth raises Refused, code busy
    def read(self, kind: str, form: str = "raw", timeout: float = 2) -> Item: ...
    def stream(self, kind: str, form: str = "raw", timeout: float = 2) -> Iterator[Item]: ...

class Robot:
    """address: the argument, else HEXODUS_ADDRESS, else the robot of this computer, whether its web server runs or not.
    key: the argument, else HEXODUS_KEY, else the key file. Needed with an address, and for what only the web server has:
    meters, computer, display, and the pictures and videos kept on the robot."""
    description: Description
    camera: Camera                                   # the sensor named "camera"
    lidar: Lidar                                     # the sensor named "scan"
    def __init__(self, address: str | None = None, key: str | None = None) -> None: ...
    def __enter__(self) -> Self: ...
    def __exit__(self, t: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None) -> None: ...
    def close(self) -> None: ...
    def state(self) -> State: ...
    def states(self, rate: float = 10) -> Iterator[State]: ...       # up to 30; newest wins
    def events(self) -> Iterator[Event]: ...                         # from now on; none skipped
    def sensor(self, name: str) -> Sensor: ...
    def meters(self) -> Mapping[str, Any]: ...                       # GET meters: for finding a fault; docs/reference/web.md
    def computer(self) -> Computer: ...                              # not for the assistant's key
    def display(self, text: str, seconds: float = 10) -> None: ...   # up to 18 plain characters on the small display. "" ends it
    def shut_down(self) -> float: ...                                # lies down, then its computer goes off. Who answers after so many seconds did not. On again only at the robot
    def now(self) -> float: ...                                      # the robot's clock; on the robot equal to time.monotonic()
    # Pictures and videos kept on the robot: newest first, deleted on the page only
    def media(self) -> Sequence[Media]: ...
    def take_picture(self) -> Media: ...                             # kept on the robot; for one in your program: camera.frame()
    def record_video(self, seconds: float | None = None) -> str: ... # its name, once it has begun. Goes on without the program: until end_video, 30 minutes at most
    def end_video(self) -> None: ...                                 # returns when the file is finished
    def record_everything(self, seconds: float | None = None) -> str: ...  # pictures, depth, lidar, servos, events in one file; else as record_video
    def end_recording(self) -> None: ...                             # returns when the file is finished
    def replay(self, *, paused: bool | None = None, at: float | None = None) -> Replay: ...  # only for a recording that is played; at: seconds
    def download(self, name: str, path: str) -> None: ...            # JPEG, WebM or MCAP
    def stop(self, reason: str = "") -> None: ...                    # returns when latched, not when at rest; needs no control; from any thread
    # Takes control. Raises HeldByOther; Stopped; Refused, code busy, while the robot settles or lies down, as it does a minute after the last program ended
    def control(self, name: str) -> Control: ...                     # name: 1 to 40 printable characters

class Control:
    """One movement at a time: a second call from another thread raises RobotError with code "busy"."""
    def __enter__(self) -> Self: ...
    def __exit__(self, t: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None) -> None: ...
    def release(self) -> None: ...                                   # settles, gives control back; end of the with block calls it
    def arm(self) -> None: ...
    # 1 WAIT
    def stand(self) -> None: ...                                     # already standing: returns at once
    def lie_down(self) -> None: ...
    # Give one of the four. seconds=0: until at rest. A step: every leg has moved once. ValueError or OutOfLimits: it makes no sense, or takes over 10 minutes
    def walk(self, forward: float = 0, left: float = 0, turn: float = 0, *, seconds: float | None = None,
             meters: float | None = None, radians: float | None = None, steps: int | None = None,
             gait: str | None = None) -> Moved: ...  # gait None: the robot chooses, as fits the speed
    def pose(self, height: float | None = None, roll: float = 0, pitch: float = 0) -> None: ...
    def move_joints(self, joints: Mapping[str, float], *, seconds: float) -> None: ...   # longer if a joint would be too fast
    def follow(self, path: Sequence[tuple[float, Mapping[str, float]]]) -> None: ...      # refused before it starts if too fast
    def gripper(self, opening: float) -> bool: ...                   # 0 closed, 1 open; True: it holds something
    # 2 STREAM
    def drive(self, forward: float = 0, left: float = 0, turn: float = 0, *,
              height: float | None = None, roll: float | None = None, pitch: float | None = None,
              joints: Mapping[str, float] | None = None, within: float = 0.1,
              gait: str | None = None) -> Velocity: ...

class RobotError(Exception):
    code: str                                        # always the code of the web interface
    moved: tuple[float, float, float] | None = None  # of a walk that ended early: x, y, turn from its start, calculated
class HeldByOther(RobotError):
    holder: Party
class Refused(RobotError): ...                       # the robot cannot or may not do this now; code says why
class NotArmed(Refused): ...
class OutOfLimits(Refused):
    joint: str                                       # or height, roll, pitch
    allowed: tuple[float, float]
class ControlLost(RobotError):                       # silent, idle, taken_over, lay_down, new_key, permission_ended, robot_restarted
    reason: str
    by: Party | None
class Stopped(ControlLost): ...                      # latched: a person must clear it
class ConnectionLost(RobotError): ...
class NotSignedIn(RobotError): ...
