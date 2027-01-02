"""Messages of web.sock, ros.sock, watch.sock, service.sock and motion.sock (section 11.4)."""

from typing import Annotated, Literal

from pydantic import Field

from hexodus.wire.messages.common import (
    ClientNumber,
    Code,
    Id,
    ImuSample,
    JointName,
    Joints,
    Lease,
    Maybe,
    Measured,
    Message,
    Name,
    One,
    Party,
    Reason,
    Request,
    Round,
    Seconds,
    Speaker,
    Vector,
)

# Of the safety program (guard/core/authority.hpp).
FRESH_SECONDS = 0.5  # the oldest round a command may have seen; a wish counts no longer
PERMISSION_SECONDS = 600.0  # how long the assistant may move the robot

Status = Literal["watching", "ready", "moving", "settling", "stopped", "lying_down", "not_known"]
Force = Literal["holding", "limp", "mixed", "not_known"]
Posture = Literal["standing", "lying", "other", "not_known"]
Supply = Literal["on", "off", "not_known"]
Playing = Literal["stand", "lie_down", "rest_limb", "ending"]


# A note of a chime: when it begins, its pitch and its length. The buzzer can do no more (settings/chimes.py).
NoteBegin = Annotated[float, Field(ge=0, le=3)]
Hertz = Annotated[float, Field(ge=100, le=5000)]
NoteSeconds = Annotated[float, Field(ge=0.03, le=0.99)]
LegAngles = Annotated[dict[JointName, float], Field(min_length=3, max_length=3)]


class Pose(Request):
    """Height of the body above the floor in meters, roll and pitch in radians."""

    height: Maybe[float] = None
    roll: Maybe[float] = None
    pitch: Maybe[float] = None


class Until(Request):
    """Where a walk ends by itself. The walking program decides that; a new walk has a new number."""

    number: Id
    unit: Literal["meters", "radians", "steps"]  # a step: every leg has moved once
    amount: Annotated[float, Field(gt=0)]


class Walked(Request):
    """How far the walk with this number is."""

    number: Id
    gone: Annotated[float, Field(ge=0)]  # in the unit of the order
    reached: bool
    done: bool  # it is over, and the feet are at rest
    by: Literal["lidar", "steps"] = "steps"  # measured, or calculated: then a foot that slips is not noticed


class Walking(Request):
    """The walk that goes on, as the gait does it."""

    velocity: Vector  # it walks up to this: the accepted speed, or less where the legs cannot do it


# ---------------------------------------------------------------- to the guard


class Command(Request):
    """With an `id` every command is answered by one result. Without one, only a refusal is answered."""

    v: One
    id: Maybe[Id] = None


class Hello(Command):
    """First message of every connection but that of the web program."""

    t: Literal["hello"]
    name: Maybe[Name] = None
    state: bool = True  # false: only `round`, no `state`


class RosHello(Hello):
    """The same socket is for the ROS bridge and for programs on the robot. Without `kind` it is the bridge."""

    kind: Maybe[Literal["ros", "program"]] = None


class WebHello(Command):
    """The web program says for whom this connection speaks. Without `kind` it is the shared one."""

    t: Literal["hello"]
    kind: Maybe[Speaker] = None
    name: Maybe[Name] = None
    state: bool = True


class Take(Command):
    t: Literal["take"]
    seen: Round
    from_other: bool = False  # page only
    name: Maybe[Name] = None  # a new name for this connection; not for pages and the assistant


class Release(Command):
    t: Literal["release"]
    lease: Lease


class Keep(Command):
    t: Literal["keep"]
    lease: Lease
    seen: Round


class Arm(Command):
    t: Literal["arm"]
    lease: Lease
    seen: Round


class Wish(Command):
    """One wish for the whole robot, valid for half a second."""

    t: Literal["wish"]
    lease: Lease
    seen: Round
    velocity: Maybe[Vector] = None  # m/s forward, m/s left, rad/s left. Left out: zero
    pose: Maybe[Pose] = None
    joints: Maybe[Annotated[dict[JointName, float], Field(max_length=64)]] = None
    within: Annotated[float, Field(ge=0.033, le=0.5)] = 0.1
    until: Maybe[Until] = None  # left out: walk as long as wishes come
    # One leg alone, its three joints, while the others stand. Only as long as every wish names it; then it steps back
    leg: Maybe[LegAngles] = None
    gait: Maybe[JointName] = None  # one of those in GET robot, for this walk; left out: the robot chooses by the speed
    # One joint of `leg` may pass its limits slowly, to find where its own metal ends it. Only joints with such an end
    touch: Maybe[JointName] = None


class Stand(Command):
    t: Literal["stand"]
    lease: Lease
    seen: Round


class LieDown(Command):
    t: Literal["lie_down"]
    seen: Round
    lease: Maybe[Lease] = None  # left out by a page when nobody is in control


class MotorsOff(Command):
    """Page only. Without `code` the result says what will happen and gives the code."""

    t: Literal["motors_off"]
    seen: Round
    joints: Maybe[Annotated[list[JointName], Field(min_length=1, max_length=64)]] = None  # left out: all
    code: Maybe[Annotated[str, Field(pattern=r"^[0-9a-f]{8}$")]] = None


class ClearStop(Command):
    t: Literal["clear_stop"]
    seen: Round


class AllowAssistant(Command):
    t: Literal["allow_assistant"]
    seen: Round
    client: ClientNumber


class EndPermission(Command):
    t: Literal["end_permission"]


class Stop(Command):
    t: Literal["stop"]
    reason: Reason = ""


class WebStop(Stop):
    by: Maybe[Party] = None  # for a Stop that came as an HTTP request


class Show(Command):
    """The shared connection of the web program only: the second line of the robot's display."""

    t: Literal["show"]
    text: Annotated[str, Field(pattern=r"^[ -~]{0,18}$")]  # empty: clear the line


class TryChime(Command):
    """The shared connection of the web program only: lets somebody at the page hear a chime on the robot."""

    t: Literal["try_chime"]
    notes: Annotated[list[tuple[NoteBegin, Hertz, NoteSeconds]], Field(min_length=1, max_length=32)]


class SetChime(Command):
    """The shared connection of the web program only: the owner chose another chime on the page. It counts until the
    guard ends; what is playing is played to its end."""

    t: Literal["chime"]
    name: Literal["must_lie_down", "something_wrong", "about_to_move", "sleep", "battery_low", "ready"]
    notes: Annotated[list[tuple[NoteBegin, Hertz, NoteSeconds]], Field(max_length=32)]  # empty: silence


class LieDownAfter(Command):
    """The shared connection of the web program only: the owner set this on the page. It counts until the guard ends."""

    t: Literal["lie_down_after"]
    seconds: Annotated[float, Field(ge=10, le=600)]  # that the robot stands with nobody in control


class Lock(Command):
    t: Literal["lock"]


class WayPoint(Request):
    s: Annotated[float, Field(gt=0, le=5)]  # seconds from the start of the ending
    q: Joints


class Plan(Request):
    """The answer of the walking program to `round`. `for` is the round of `q1`: the one answered plus one."""

    t: Literal["plan"]
    v: One
    for_: Annotated[int, Field(alias="for", ge=0, le=2**53 - 1)]
    lease: Lease
    q1: Joints
    q2: Joints
    ending: Annotated[list[WayPoint], Field(min_length=2, max_length=5)]
    velocity_estimate: Vector
    done: bool
    gripped: bool = False
    walked: Maybe[Walked] = None
    walking: Maybe[Walking] = None


# ---------------------------------------------------------------- from the guard


class GuardMessage(Message):
    now: Seconds  # the robot's never-jumping clock at sending


class GuardHello(GuardMessage):
    t: Literal["hello"]
    v: One
    boot: Annotated[str, Field(pattern=r"^[0-9a-f-]{36}$")]
    round: Round
    round_seconds: Annotated[float, Field(gt=0, le=1)]
    release: str
    robot: str
    client: ClientNumber
    joints: Annotated[list[JointName], Field(max_length=64)]  # the order of every joint array
    offsets: Annotated[list[int | None], Field(max_length=64)]  # stored in the servos
    # Lowest and highest angle that each servo has stored: it cuts every target to them. Older recordings lack it.
    stored_limits: Maybe[Annotated[list[tuple[float, float] | None], Field(max_length=64)]] = None


class RoundOnly(GuardMessage):
    """Once a round to every connection that gets no `state`."""

    t: Literal["round"]
    round: Round


class Holder(Party):
    client: ClientNumber
    since: Seconds


class StopRecord(Message):
    round: Round
    now: Seconds
    by: Party
    reason: Reason
    part: Maybe[JointName] = None


class ControlEnd(Message):
    now: Seconds
    who: Party  # had control
    reason: Code
    by: Maybe[Party] = None


class Warn(Message):
    code: Code
    part: Maybe[JointName] = None
    value: Maybe[float] = None


class Permission(Message):
    client: ClientNumber
    until: Seconds


class Battery(Message):
    voltage: Maybe[float] = None
    judged: Maybe[float] = None  # mean of the last 10 s, which the rules use
    # percent, about, worked out from the voltage it would have without load. 0: it had to lie down. Left out: not known
    charge: Maybe[Annotated[int, Field(ge=0, le=100)]] = None
    taken: Maybe[Seconds] = None


class Gamepad(Message):
    """Shown, never obeyed (section 10.1)."""

    taken: Seconds
    axes: Annotated[list[float], Field(max_length=8)]  # -1 to 1
    buttons: Annotated[list[bool], Field(max_length=32)]


class WishInForce(Message):
    velocity: Vector
    pose: Pose
    joints: dict[JointName, float]
    within: float
    until: Maybe[Until] = None
    leg: Maybe[LegAngles] = None
    gait: Maybe[JointName] = None  # left out: the robot chooses
    touch: Maybe[JointName] = None  # this joint of the leg may pass its limits slowly


class State(GuardMessage):
    t: Literal["state"]
    round: Round
    status: Status
    force: Force
    posture: Posture
    supply: Supply
    tilt: Maybe[tuple[float, float]] = None  # roll, pitch in radians as the guard judges them; left out: not known
    playing: Maybe[Playing] = None  # the stored motion the guard is playing
    holder: Maybe[Holder] = None
    last_end: Maybe[ControlEnd] = None  # why the last holder lost control
    permission: Maybe[Permission] = None
    last_stop: Maybe[StopRecord] = None
    warnings: list[Warn]
    cannot: dict[Code, Code]  # action -> error, for a client that held the lease and had armed
    lie_down_in: Maybe[Seconds] = None  # seconds until the robot lies down by itself
    battery: Battery
    imu: Annotated[list[ImuSample], Field(max_length=64)]
    wish: Maybe[WishInForce] = None
    moved: Vector
    walked: Maybe[Walked] = None  # the last walk with an `until`
    walking: Maybe[Walking] = None  # while it walks. An own gait may leave it out
    gripped: bool
    commanded: Measured
    measured: Measured
    taken: Measured
    temperature: Measured
    voltage: Measured
    health_taken: Measured
    holding: Annotated[list[bool | None], Field(max_length=64)]
    gamepad: Maybe[Gamepad] = None
    counters: dict[Code, int]
    # by joint: readings that the servo did not answer since the guard started
    lost: Maybe[Annotated[list[int], Field(max_length=64)]] = None


class Event(GuardMessage):
    """Never skipped. `what` is a key of errors.EVENTS."""

    t: Literal["event"]
    round: Round
    what: Code
    by: Maybe[Party] = None
    reason: Maybe[Reason] = None
    client: Maybe[ClientNumber] = None  # whom it concerns
    lease: Maybe[Lease] = None  # control_given, only to that connection
    part: Maybe[JointName] = None
    check: Maybe[Code] = None  # plan_refused
    warning: Maybe[Code] = None  # warning, warning_ended
    value: Maybe[float] = None
    until: Maybe[Seconds] = None  # permission_given
    offsets: Maybe[list[int | None]] = None  # with stored_limits, as in hello, once the servos have told them
    stored_limits: Maybe[list[tuple[float, float] | None]] = None


class Result(GuardMessage):
    t: Literal["result"]
    id: Maybe[Id] = None
    ok: bool
    # what was accepted
    lease: Maybe[Lease] = None  # take, clear_stop
    velocity: Maybe[Vector] = None  # wish: after reducing the speed
    code: Maybe[str] = None  # motors_off, first answer
    joints: Maybe[list[JointName]] = None  # motors_off: which let go
    drops: Maybe[bool] = None  # motors_off: the body will drop
    # why it was refused
    error: Maybe[Code] = None
    message: Maybe[str] = None  # a sentence; the web program fills it in from errors.ERRORS
    part: Maybe[str] = None  # joint, height, roll, pitch or a field of the message
    allowed: Maybe[tuple[float, float]] = None
    holder: Maybe[Holder] = None  # held_by_other
    reason: Maybe[Reason] = None  # no_lease, stopped
    by: Maybe[Party] = None


class LastPlan(Message):
    used: Literal["first", "second", "ending", "refused", "none"]
    error: Maybe[Code] = None
    joint: Maybe[JointName] = None


class MotionRound(GuardMessage):
    """`round` on motion.sock: what the walking program needs for the next plan."""

    t: Literal["round"]
    round: Round
    plans: bool  # the guard wants plans. At each change to true motion calls Body.reset()
    lease: Maybe[Lease] = None  # goes back in the plan; there while `plans` is true, also after the lease has ended
    commanded: Measured
    measured: Measured
    taken: Measured
    imu: Annotated[list[ImuSample], Field(max_length=64)]
    wish: Maybe[WishInForce] = None  # complete; there while `plans` is true
    end_by: Maybe[Round] = None  # the ending must be over by this round
    last_plan: LastPlan


# ---------------------------------------------------------------- which message on which socket

RosCommand = Annotated[
    RosHello | Take | Release | Keep | Arm | Wish | Stand | LieDown | Stop,
    Field(discriminator="t"),
]
WebCommand = Annotated[
    WebHello
    | Take
    | Release
    | Keep
    | AllowAssistant
    | EndPermission
    | Arm
    | Wish
    | Stand
    | LieDown
    | MotorsOff
    | ClearStop
    | WebStop
    | Show
    | TryChime
    | SetChime
    | LieDownAfter,
    Field(discriminator="t"),
]
WatchCommand = Annotated[Hello | Stop, Field(discriminator="t")]
ServiceCommand = Annotated[Hello | Lock, Field(discriminator="t")]
MotionCommand = Annotated[Hello | Plan, Field(discriminator="t")]

ClientAnswer = Annotated[GuardHello | RoundOnly | State | Event | Result, Field(discriminator="t")]
ServiceAnswer = Annotated[GuardHello | Result, Field(discriminator="t")]
MotionAnswer = Annotated[GuardHello | MotionRound | Result, Field(discriminator="t")]
