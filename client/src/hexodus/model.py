"""What the robot is and what it does now, as plain data. Meters, radians, seconds; x forward, y left, z up.

All of these can be made from stored values, for replay and tests.
"""

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, NamedTuple

import numpy as np
from numpy.typing import NDArray

Floats = NDArray[np.float64]
# The words of a state that this version knows. Of a later robot another one may come.
WORDS = {
    "status": {"watching", "ready", "moving", "settling", "stopped", "lying_down", "not_known"},
    "force": {"holding", "limp", "mixed", "not_known"},
    "posture": {"standing", "lying", "other", "not_known"},
    "supply": {"on", "off", "not_known"},
}


class Velocity(NamedTuple):
    forward: float  # m/s
    left: float  # m/s
    turn: float  # rad/s


@dataclass(frozen=True)
class Party:
    """Who: a kind and the name of a computer or program."""

    kind: str  # page, program, ros, assistant, button, guard
    name: str


@dataclass(frozen=True)
class Media:
    """A picture, video or recording kept on the robot."""

    name: str
    kind: str  # picture, video, recording
    bytes: int
    time: str | None  # when it was begun, UTC. None: the robot's clock was not set
    seconds: float | None  # length of a finished video or recording


@dataclass(frozen=True)
class Replay:
    """Where the recording is that is played in place of a robot."""

    at: float  # seconds since its beginning
    length: float
    paused: bool
    time: str  # the time of day that is played, UTC


@dataclass(frozen=True)
class Joint:
    limits: tuple[float, float]  # those in force: robot file, calibration, owner's file
    speed: float
    group: str  # "legs", "limb", "gripper"
    direct: bool  # may stand in drive, move_joints, follow
    opening: tuple[float, float] | None  # gripper only: angle when closed, angle when open


@dataclass(frozen=True)
class Gait:
    """A way to set the feet."""

    text: str  # one sentence for people
    max_speed: Velocity  # a faster walk with this gait is slowed down to this


@dataclass(frozen=True)
class Description:
    """What this robot is and has."""

    name: str
    round_seconds: float
    joints: Mapping[str, Joint]  # in the order of every joint array
    actions: frozenset[str]  # walk, pose, stand, lie_down, joints, gripper: what this robot has
    max_speed: Velocity | None  # a faster walk is slowed down to this. None: it does not walk
    poses: Mapping[str, Mapping[str, float]]  # named limb poses
    pose_limits: Mapping[str, tuple[float, float]]  # height, roll, pitch: lowest, highest
    sensors: Mapping[str, Sequence[str]]  # name -> kinds
    urdf: str
    gaits: Mapping[str, Gait] = field(default_factory=dict[str, Gait])  # that walk() and drive() take by name


@dataclass(frozen=True)
class Battery:
    voltage: float | None  # None: not known
    charge: float | None  # percent, about; 0: it had to lie down. None: not known, or no battery


@dataclass(frozen=True)
class Computer:
    """The computer in the robot. None: not known."""

    temperature: float | None  # degrees Celsius
    load: float  # 0 to 1
    memory: tuple[float, float]  # bytes: free, all
    storage: tuple[float, float]
    wifi: str | None  # name of the network
    signal: float | None  # dBm
    bars: int | None  # the signal in words: 1 weak, 2 fair, 3 good, 4 strong


@dataclass(frozen=True, eq=False)
class Joints:
    """Arrays in the order of Description.joints; nan: not known."""

    commanded: Floats
    measured: Floats
    taken: Floats  # when each was measured
    temperature: Floats
    voltage: Floats


@dataclass(frozen=True, eq=False)
class Imu:
    """The samples since the state before; complete only at rate=30."""

    taken: Floats  # n
    gyro: Floats  # n x 3
    acceleration: Floats  # n x 3


class Moved(NamedTuple):
    """Seen from where the walk began: x, y, turn."""

    commanded: tuple[float, float, float]
    estimated: tuple[float, float, float]
    speed: Velocity  # accepted: less than asked for where that was too fast
    by: Literal["lidar", "steps"] = "steps"  # what `estimated` comes from. Steps: a foot that slips is not noticed
    held_up: int = 0  # how often it braked and began again because the walking program was late; each costs some way


@dataclass(frozen=True)
class Warn:
    """Something that is wrong now."""

    code: str  # servo_warm, battery_low, ...
    part: str | None  # the joint, where it is about one
    value: float | None  # measured: degrees Celsius, volts


@dataclass(frozen=True)
class ControlEnd:
    taken: float
    who: Party  # had control
    reason: str
    by: Party | None


@dataclass(frozen=True)
class Event:
    round: int
    taken: float
    what: str  # stopped, stop_cleared, control_ended, plan_refused, ending_played, warning, ...
    reason: str  # also the code of a warning, and of the check that a plan failed
    by: Party | None
    part: str | None  # the joint it is about
    value: float | None  # of a warning


@dataclass(frozen=True, eq=False)
class State:
    round: int  # a jump shows skipped states
    taken: float  # when the guard sent it
    status: str  # watching, ready, moving, settling, stopped, lying_down, not_known
    force: str
    posture: str
    supply: str  # of the servos: on, off, not_known
    tilt: tuple[float, float] | None  # roll, pitch of the body. None: not known
    holder: Party | None
    last_end: ControlEnd | None  # why the last client in control lost it
    last_stop: Event | None
    warnings: Sequence[Warn]
    # Of arm, walk, pose, joints, stand and lie_down those refused now, also to a client in control -> error code
    cannot: Mapping[str, str]
    lie_down_in: float | None  # seconds until the robot lies down by itself. None: it will not
    velocity: Velocity  # accepted
    moved: tuple[float, float, float]  # x, y, turn since the guard started: an estimate
    gripped: bool  # the gripper holds something
    battery: Battery
    joints: Joints
    imu: Imu


# ------------------------------------------------- from the robot's JSON. Unknown fields are ignored (section 15.3)


def party(data: Any) -> Party | None:
    return _party(data) if data else None


def _party(data: Mapping[str, Any]) -> Party:
    return Party(str(data["kind"]), str(data["name"]))


NOT_FOR_PROGRAMS = {"clear_stop", "motors_off", "lock"}  # no program may ask for these at any time


def _floats(values: Iterable[float | None]) -> Floats:
    return np.array([math.nan if value is None else value for value in values], np.float64)


def event(data: Mapping[str, Any]) -> Event:
    """An event of `live`."""
    reason = data.get("reason") or data.get("warning") or data.get("check") or ""
    by, part, value = party(data.get("by")), data.get("part"), data.get("value")
    return Event(data["round"], data["now"], data["what"], reason, by, part, value)


def state(data: Mapping[str, Any]) -> State:
    imu = np.array(data["imu"], np.float64).reshape(-1, 7)
    words = {part: data[part] if data[part] in known else "not_known" for part, known in WORDS.items()}
    wish, tilt, end = data.get("wish"), data.get("tilt"), data.get("last_end")
    return State(
        round=data["round"],
        taken=data["now"],
        **words,
        tilt=(tilt[0], tilt[1]) if tilt else None,
        holder=party(data.get("holder")),
        last_end=ControlEnd(end["now"], _party(end["who"]), end["reason"], party(end.get("by"))) if end else None,
        last_stop=event({**data["last_stop"], "what": "stopped"}) if data.get("last_stop") else None,
        warnings=tuple(Warn(w["code"], w.get("part"), w.get("value")) for w in data["warnings"]),
        cannot={action: code for action, code in data["cannot"].items() if action not in NOT_FOR_PROGRAMS},
        lie_down_in=data.get("lie_down_in"),
        velocity=Velocity(*(wish["velocity"] if wish else (0.0, 0.0, 0.0))),
        moved=(data["moved"][0], data["moved"][1], data["moved"][2]),
        gripped=data["gripped"],
        battery=Battery(data["battery"].get("voltage"), data["battery"].get("charge")),
        joints=Joints(*(_floats(data[k]) for k in ("commanded", "measured", "taken", "temperature", "voltage"))),
        imu=Imu(imu[:, 0], imu[:, 1:4], imu[:, 4:7]),
    )


class Pace:
    """Which states a reader gets that asked for `rate` a second. The newest wins: a slow reader skips some."""

    def __init__(self, rate: float, round_seconds: float) -> None:
        self._period, self._early = 1 / rate, round_seconds / 2
        self._last, self._due = -1, -math.inf

    def is_due(self, state: Mapping[str, Any]) -> bool:
        return state["round"] != self._last and state["now"] >= self._due - self._early

    def taken(self, state: Mapping[str, Any]) -> None:
        self._last, now = state["round"], state["now"]
        self._due = self._due + self._period if self._due + self._period > now else now + self._period


def computer(data: Mapping[str, Any]) -> Computer:
    network = data.get("network", {})
    used = (data["memory"][0], data["memory"][1]), (data["storage"][0], data["storage"][1])
    return Computer(
        data.get("temperature"), data["load"], *used, network.get("name"), network.get("signal"), network.get("bars")
    )


def media(m: Mapping[str, Any]) -> Media:
    return Media(m["name"], m["kind"], m["bytes"], m.get("time"), m.get("seconds"))


def description(robot: Mapping[str, Any], urdf: str, order: Sequence[str]) -> Description:
    """From GET robot; `order` is that of the arrays, from `hello`."""

    def pair(values: Any) -> tuple[float, float]:
        return (values[0], values[1])

    joints = {
        j["name"]: Joint(
            limits=pair(j["limits"]),
            speed=j["speed"],
            group=j["group"],
            direct=j["direct"],
            opening=pair(j["opening"]) if j.get("opening") else None,
        )
        for j in robot["joints"]
    }
    return Description(
        name=robot["name"],
        round_seconds=robot["round_seconds"],
        joints={name: joints[name] for name in order},
        actions=frozenset(robot["actions"]),
        max_speed=Velocity(*robot["max_speed"]) if robot.get("max_speed") else None,
        poses=robot["poses"],
        pose_limits={part: pair(limits) for part, limits in robot["pose_limits"].items()},
        sensors={s["name"]: tuple(s["kinds"]) for s in robot["sensors"]},
        urdf=urdf,
        gaits={g["name"]: Gait(g["text"], Velocity(*g["max_speed"])) for g in robot.get("gaits", [])},
    )
