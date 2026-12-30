"""What the robot is and what it does now, as plain data. Meters, radians, seconds; x forward, y left, z up.

All of these can be made from stored values, for replay and tests.
"""

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

import numpy as np
from numpy.typing import NDArray

Floats = NDArray[np.float64]
STATUSES = {"watching", "ready", "moving", "settling", "stopped", "lying_down", "not_known"}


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
class Joint:
    limits: tuple[float, float]  # those in force: robot file, calibration, owner's file
    speed: float
    group: str  # "legs", "limb", "gripper"
    direct: bool  # may stand in drive, move_joints, follow
    opening: tuple[float, float] | None  # gripper only: angle when closed, angle when open


@dataclass(frozen=True)
class Description:
    """What this robot is and has."""

    name: str
    round_seconds: float
    joints: Mapping[str, Joint]  # in the order of every joint array
    actions: frozenset[str]  # walk, pose, stand, lie_down, joints, gripper: what this robot has
    poses: Mapping[str, Mapping[str, float]]  # named limb poses
    pose_limits: Mapping[str, tuple[float, float]]  # height, roll, pitch: lowest, highest
    sensors: Mapping[str, Sequence[str]]  # name -> kinds
    urdf: str


@dataclass(frozen=True)
class Battery:
    voltage: float | None  # None: not known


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


@dataclass(frozen=True)
class Event:
    round: int
    taken: float
    what: str  # stopped, stop_cleared, control_ended, plan_refused, ending_played, warning, ...
    reason: str
    by: Party | None


@dataclass(frozen=True, eq=False)
class State:
    round: int  # a jump shows skipped states
    taken: float  # when the guard sent it
    status: str  # watching, ready, moving, settling, stopped, lying_down, not_known
    force: str
    posture: str
    holder: Party | None
    last_stop: Event | None
    warnings: Sequence[str]
    cannot: Mapping[str, str]  # action -> error code; an action that is not here is possible now
    velocity: Velocity  # accepted
    moved: tuple[float, float, float]  # x, y, turn since the guard started: an estimate
    gripped: bool  # the gripper holds something
    battery: Battery
    joints: Joints
    imu: Imu


# ------------------------------------------------- from the robot's JSON. Unknown fields are ignored (section 15.3)


def party(data: Any) -> Party | None:
    return Party(str(data["kind"]), str(data["name"])) if data else None


def _floats(values: Iterable[float | None]) -> Floats:
    return np.array([math.nan if value is None else value for value in values], np.float64)


def event(data: Mapping[str, Any]) -> Event:
    """An event of `live`. A warning and a failed check of a plan stand in `reason`."""
    reason = data.get("reason") or data.get("warning") or data.get("check") or ""
    return Event(data["round"], data["now"], data["what"], reason, party(data.get("by")))


def state(data: Mapping[str, Any]) -> State:
    imu = np.array(data["imu"], np.float64).reshape(-1, 7)
    status, wish = data["status"], data.get("wish")
    return State(
        round=data["round"],
        taken=data["now"],
        status=status if status in STATUSES else "not_known",
        force=data["force"],
        posture=data["posture"],
        holder=party(data.get("holder")),
        last_stop=event({**data["last_stop"], "what": "stopped"}) if data.get("last_stop") else None,
        warnings=tuple(w["code"] for w in data["warnings"]),
        cannot=data["cannot"],
        velocity=Velocity(*(wish["velocity"] if wish else (0.0, 0.0, 0.0))),
        moved=(data["moved"][0], data["moved"][1], data["moved"][2]),
        gripped=data["gripped"],
        battery=Battery(data["battery"].get("voltage")),
        joints=Joints(*(_floats(data[k]) for k in ("commanded", "measured", "taken", "temperature", "voltage"))),
        imu=Imu(imu[:, 0], imu[:, 1:4], imu[:, 4:7]),
    )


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
        poses=robot["poses"],
        pose_limits={part: pair(limits) for part, limits in robot["pose_limits"].items()},
        sensors={s["name"]: tuple(s["kinds"]) for s in robot["sensors"]},
        urdf=urdf,
    )
