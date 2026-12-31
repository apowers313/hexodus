"""The course of the self-check: what moves, how far, when it ends, and what is said about each servo.

It asks the guard for everything, as any program does, so limits, heat, tilt, Stop and silence are the guard's as ever.
What it adds: it notices at once when a joint falls behind, and turns back before the guard has to call it blocked; and
it stops when the body tilts or a foot finds no floor, because then somebody has lifted the robot.
"""

import asyncio
import math
from collections import deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

from rospider_os.messages import Refusal, parse
from rospider_os.messages.guard import (
    Arm,
    Command,
    Event,
    GuardHello,
    Keep,
    LieDown,
    Release,
    Result,
    Stand,
    State,
    Stop,
    Take,
    Wish,
)
from rospider_os.motion.geometry import Array, Legs
from rospider_os.robotfile import RobotDescription, RobotFile
from rospider_os.selfcheck.floor import Touch, judge
from rospider_os.transport import Lines, LineTooLong

SECONDS = {"limb": 49, "stand": 6, "leg": 24, "lie_down": 8}  # how long each part takes, in the simulator

PATIENCE = 60.0  # seconds that it holds still, between two movements, until somebody watches again
SILENT = 2.0  # seconds without a word of the guard
PACE = 0.35  # rad/s
WAY = 0.35  # radians a joint of the limb turns to each side from straight up
LEG_WAY = (0.14, 0.12, 0.17)  # radians for hip, upper and lower leg, with the foot in the air
LAG = 0.1  # seconds that a joint is behind its target when all is well (measured on one robot)
STILL = 0.5  # seconds of rest before a joint is read
HELD = 0.10  # radians behind: something holds the joint, or it does not follow. The guard waits longer, at 0.087
SHORT = 0.055  # radians that a joint may rest short of its target. 9 counts (0.038) were seen on a robot that works
OLD = 1.0  # seconds since a joint last said where it is
WEAKER = 0.6  # volts that a servo may see less than the middle one of all, both at their lowest
CORRECTION = 30  # counts: the largest correction that a servo mounted on the right tooth needs
TIPPED = 0.14  # radians that the body may tilt while a foot moves. 0.10 with a leg on the wrong tooth (simulator)
SETTLES = 0.21  # radians from level, always: also while the body comes to rest on five feet
UP = 0.030  # meters a foot is lifted
NEAR = 0.060  # meters nearer to the body for the second look at the floor: a leg that points too high reaches it
FOOT_PACE, SINKING = 0.045, 0.015  # m/s through the air; toward the floor
DEEPEST = 0.038  # meters below where the foot stood
LEANS = 0.012  # radians that a foot tilts the body when it takes over load
PUSHED = 0.004  # meters that a foot stays behind its target when it stands on something


def takes(robot: RobotFile) -> int:
    """Seconds for the whole check, about."""
    return SECONDS["limb"] + SECONDS["stand"] + SECONDS["leg"] * len(robot.leg) + SECONDS["lie_down"]


Judged = Literal["good", "attention", "not_checked"]


@dataclass
class Found:
    """What is known about one servo."""

    result: Judged = "not_checked"
    said: list[str] = field(default_factory=list[str])
    behind: float = 0.0  # radians: the farthest from its target at rest


class Problem(Exception):
    """The check ends here. The text is for people. halt: at once, with a Stop."""

    def __init__(self, text: str, *, halt: bool = False) -> None:
        super().__init__(text)
        self.halt = halt


class _Held(Exception):
    def __init__(self, joint: str) -> None:
        super().__init__(joint)
        self.joint = joint


class Check:
    """One run. `run()` returns when the robot lies again, or when the guard has stopped it. It never raises Problem.

    watched: False while nobody looks at the page. Then no further movement begins; after PATIENCE the check ends.
    """

    def __init__(
        self,
        lines: Lines,
        hello: GuardHello,
        robot: RobotFile,
        description: RobotDescription,
        watched: Callable[[], bool] = lambda: True,
    ) -> None:
        self._lines, self._robot, self._watched = lines, robot, watched
        self._names = list(hello.joints)
        self._at = {name: i for i, name in enumerate(self._names)}
        self._limits = {name: joint.limits for name, joint in description.joints.items()}
        self._offsets = dict(zip(self._names, hello.offsets, strict=True))
        self._pairs = description.pair_limits
        self._legs = Legs(description)
        self._joint = {joint.name: joint for joint in robot.joint}
        self._limb = [joint.name for joint in robot.joint if joint.direct]
        self._state: State | None = None
        self._lease, self._taken = "", 0  # and the round in which we got it
        self._ids = 0
        self._results: dict[int, Result] = {}
        self._say: Callable[[], Command] | None = None  # what keeps the control: repeated every other round
        self._pose: dict[str, float] = {}  # what is wished for the limb
        self._leg: dict[str, float] = {}  # and for the leg that moves alone
        self._sent: deque[tuple[float, Array]] = deque(maxlen=30)  # the last second of targets
        self._level: tuple[float, float] | None = None
        self._moving: tuple[str, ...] = ()  # joints that must follow
        self._stuck: set[str] = set()  # joints that did not, and are turned no more
        self._volts: dict[str, float] = {}  # the lowest
        self._touches: list[Touch] = []
        self._closing = False  # on the way to lying down nothing asks for an end any more
        self.end = False  # set it to end the check in order
        self.found = {name: Found() for name in self._names}
        self.notes: list[str] = []
        self.doing, self.ended = "", ""
        self.trying: tuple[str, ...] = ()  # the servos it tries now
        self.left: float = takes(robot)
        self._ends = self.left  # what is left when the present part is over

    # ------------------------------------------------------------ the course

    async def run(self) -> None:
        try:
            await self._course()
        except Problem as problem:
            self.ended = str(problem)
            await self._leave(problem.halt)
        except (ConnectionError, TimeoutError, LineTooLong):
            self.ended = "The safety program stopped answering. The robot settles by itself."
        await asyncio.to_thread(self._judge)  # it computes too long for a program that answers pages meanwhile
        self.doing, self.left, self.trying = "", 0, ()

    async def _course(self) -> None:
        self.doing = "Getting ready"
        await self._round()
        lease = (await self._ask(Take, name="Self-check")).lease
        self._lease, self._taken = lease or "", self._now.round
        await self._ask(Arm)
        self._sent.clear()  # targets from before were no orders: limp, the arm sank since then or was turned by hand
        await self._fold()
        self._pose = {name: self._commanded(name) for name in self._limb}
        self._say = self._wish
        await self._part("limb", self._check_limb())
        if not self._robot.leg:
            await self._leave(halt=False)
            return
        self.doing = STANDING_UP
        await self._part("stand", self._stand())
        for number, leg in enumerate(self._robot.leg):
            self.doing, self.trying = f"{leg.title} leg", tuple(leg.joints)
            await self._part("leg", self._check_leg(number))
            self.trying = ()
        await self._part("lie_down", self._leave(halt=False))

    async def _seen(self) -> None:
        """Before each movement: nothing moves while nobody watches. Until then it holds still, as Stop would."""
        if self._closing or self._watched():
            return
        doing, self.doing = self.doing, "Paused until this page is in front again"
        began, self._moving = self._now.now, ()
        while not self._watched():
            if self._now.now - began > PATIENCE:
                raise Problem("Nobody had the Check servos page in front for a minute, so the check ended.")
            await self._round()
        self.doing = doing

    async def _part(self, name: str, work: Awaitable[None]) -> None:
        self._ends = self.left - SECONDS[name]
        await work
        self.left = self._ends

    async def _leave(self, halt: bool) -> None:
        """Down on the floor, the limb folded, everything limp. After a stop of the guard's that is its own affair."""
        self._closing = True
        try:
            if halt:
                await self._ask(Stop, reason=self.ended[:200])
                return
            if not self._lease:
                return
            self.doing = "Lying down"
            self._moving, self._leg = (), {}
            if self._now.playing and self._now.status == "moving":  # an empty wish ends the standing up where it is
                await self._ask(Wish)
            elif self._now.status == "moving":
                await self._wait(1.5)
            self._say = None
            while self._now.playing:
                await self._round()
            await self._ask(LieDown)
            for _ in range(900):
                await self._round()
                if self._now.status == "stopped":
                    raise Problem("The robot was stopped while it lay down. Clear the stop, then let it lie down.")
                # Limp it is a moment before the guard has finished, and until then it refuses the next order.
                if self._now.force == "limp" and self._now.posture == "lying" and self._now.status != "lying_down":
                    break
            else:
                raise Problem("The robot did not come to lie with its motors off.")
            if self._lease:
                await self._ask(Release)
        except Problem as problem:
            self.ended = f"{self.ended} {problem}".strip()
        except (ConnectionError, TimeoutError, LineTooLong):
            self.ended = self.ended or "The safety program stopped answering. The robot settles by itself."

    async def _fold(self) -> None:
        """Limp limbs may lie anywhere. Standing up begins with folding them, and it ends there for now."""
        inside = all(low <= self._commanded(name) <= high for name, (low, high) in self._limits.items())
        folded = self._robot.limb_pose.get("carry", {})
        near = all(abs(self._commanded(name) - at) <= self._robot.body.posture_within for name, at in folded.items())
        if self._now.posture == "lying" and inside and near:
            return
        self.doing = FOLDING
        self._say = self._keep
        await self._ask(Stand)
        for _ in range(900):
            await self._round()
            if self._now.playing == "stand":
                break
        else:
            raise Problem("The robot did not fold its legs and arm.")
        await self._ask(Wish)
        await self._wait(STILL)

    def _keep(self) -> Command:
        return Keep(t="keep", v=1, lease=self._lease, seen=self._now.round)

    async def _stand(self) -> None:
        await self._seen()
        self._moving = ()  # the guard moves now, and watches by itself
        self._say = self._keep
        await self._ask(Stand)
        for _ in range(900):
            await self._round()
            if self._now.posture == "standing" and self._now.status == "ready":
                break
        else:
            raise Problem("The robot did not come to stand.")
        self._pose = {name: self._commanded(name) for name in self._limb}
        self._say = self._wish
        await self._wait(STILL)
        self._home = self._legs.feet(self._leg_angles("commanded"))

    # ------------------------------------------------------------ the limb, while the robot lies

    async def _check_limb(self) -> None:
        """Upright first: there nothing is near, and the servos carry little. Then each joint to both sides."""
        start, poses = dict(self._pose), self._robot.limb_pose
        upright = {k: v for k, v in poses.get("straight_up", {}).items() if k in self._at}
        # Not where it was: limp, somebody may have laid it against a leg or the lidar, and from there it cannot fold.
        folded = {k: v for k, v in poses.get("carry", start).items() if k in self._at}
        self.doing = "Raising the arm"
        try:
            await self._move(upright)
        except _Held as held:
            self._blame(held.joint)
            await self._back(start)
            return
        for name in self._limb:
            self.doing, self.trying = self._joint[name].title, (name,)
            grip, middle = self._joint[name].gripper, self._pose[name]
            if grip:  # between closed and open, never up to its ends: beyond, the gears of a gripper can part
                span = grip.open - grip.closed
                goals = [grip.closed + 0.8 * span, grip.closed + 0.2 * span, middle]
            else:
                goals = [middle + WAY, middle - WAY, middle]
            try:
                await self._try(name, goals, lambda at, name=name: self._move({name: at}))
            except _Held as held:
                self._blame(held.joint)
                await self._back({name: middle})
        self.doing, self.trying = "Folding the arm", ()
        await self._back(folded)

    async def _back(self, pose: Mapping[str, float]) -> None:
        """A joint that is stuck is left where it is; the others go back."""
        stuck = [name for name in pose if name in self._stuck]
        for name in stuck:
            if name in self._limb:
                self._pose[name] = min(max(self._measured(name), self._limits[name][0]), self._limits[name][1])
        try:
            await self._move({name: at for name, at in pose.items() if name not in stuck})
        except _Held as held:
            self._blame(held.joint)
            raise Problem("The arm did not come back. Look whether something holds it.") from None

    async def _try(self, name: str, goals: Sequence[float], move: Callable[[float], Awaitable[None]]) -> None:
        found = self.found[name]
        for goal in goals:
            low, high = self._limits[name]
            goal = min(max(goal, low + 0.02), high - 0.02)
            await move(goal)
            await self._wait(STILL)
            found.behind = max(found.behind, abs(self._measured(name) - self._commanded(name)))
        if found.behind > SHORT:
            self._note(
                name,
                f"It rests {math.degrees(found.behind):.0f} degrees short of its order. Its gears may be worn, or "
                "its horn may be loose. Tighten the screw of the horn, then check again.",
            )
        if found.result == "not_checked":
            found.result = "good"

    async def _move(self, pose: Mapping[str, float]) -> None:
        """The limb, all joints together, slowly."""
        await self._seen()
        start = {name: self._pose[name] for name in pose}
        way = max((abs(pose[name] - start[name]) for name in pose), default=0.0)
        self._moving = tuple(name for name in pose if abs(pose[name] - start[name]) > 1e-3)
        began = self._now.now
        while (part := (self._now.now - began) * PACE / max(way, 1e-6)) < 1:
            self._pose |= {name: start[name] + (pose[name] - start[name]) * part for name in pose}
            await self._round()
        self._pose |= pose
        await self._wait(2 * LAG)

    # ------------------------------------------------------------ the legs, one after the other

    async def _check_leg(self, leg: int) -> None:
        await self._seen()
        names = self._robot.leg[leg].joints
        home = self._home[leg]
        near = self._legs.hip[leg, :2] - home[:2]
        near = np.array([*(near / np.hypot(*near)), 0.0]) * NEAR
        up = np.array([0.0, 0.0, UP])
        self._level = None  # the body may settle on the other five
        try:
            await self._foot(leg, home, home + up)
            await self._wait(STILL)
            self._level = self._now.tilt
            lifted = dict(self._leg)
            if max(abs(self._commanded(name) - at) for name, at in lifted.items()) > 0.01:
                raise Problem("The walking program in use does not move a leg alone, so the legs were not checked.")
            for name, way in zip(names, LEG_WAY, strict=True):
                middle = lifted[name]

                async def move(at: float, name: str = name) -> None:
                    await self._turn({name: at})

                await self._try(name, [middle + way, middle - way, middle], move)
            if not await self._touch(leg, home, home + up):
                title = self._robot.leg[leg].title
                raise Problem(
                    f"The foot of the {title.lower()} leg found no floor. Was the robot lifted? If not, look whether "
                    "that leg stands like the others, and whether the floor is flat.",
                    halt=True,
                )
            await self._foot(leg, home + up, home + near + up)
            # A leg on the wrong tooth lets the body lean, so here the floor may be out of reach. That is no fault.
            await self._touch(leg, home + near, home + near + up, near=True)
        except _Held as held:
            self._blame(held.joint)
        self._moving, self._leg = (), {}  # the foot goes back to where it stood
        for _ in range(90):
            await self._round()
            if np.abs(self._legs.feet(self._leg_angles("commanded")) - self._home).max() < 1e-3:
                break
        self._level = None
        await self._wait(STILL)

    async def _turn(self, angles: Mapping[str, float]) -> None:
        await self._seen()
        start, began = dict(self._leg), self._now.now
        way = max(abs(angles[name] - start[name]) for name in angles)
        self._moving = tuple(angles)
        while (part := (self._now.now - began) * PACE / max(way, 1e-6)) < 1:
            self._leg |= {name: start[name] + (angles[name] - start[name]) * part for name in angles}
            await self._round()
        self._leg |= angles
        await self._wait(2 * LAG)

    async def _foot(self, leg: int, start: Array, end: Array) -> None:
        """A straight line through the air."""
        self._moving, began = tuple(self._robot.leg[leg].joints), self._now.now
        seconds = float(np.linalg.norm(end - start)) / FOOT_PACE
        while (part := (self._now.now - began) / seconds) < 1:
            self._put(leg, start + (end - start) * part)
            await self._round()
        self._put(leg, end)
        await self._wait(2 * LAG)

    async def _touch(self, leg: int, floor: Array, above: Array, near: bool = False) -> bool:
        """Lets the foot down until it meets the floor: then it stays behind its target, or begins to tilt the body.

        False: there is no floor within reach.
        """
        await self._seen()
        self._moving = ()  # here a joint shall fall behind, by a few millimeters
        began, free, stands = self._now.now, list[tuple[float, float, float]](), 0
        while stands < 3:
            sunk = (self._now.now - began) * SINKING
            if sunk > UP + DEEPEST or not self._reach(leg, above - [0.0, 0.0, sunk]):
                break
            await self._round()
            wanted = self._leg_angles("measured")
            wanted[leg] = self._target_then([self._at[name] for name in self._robot.leg[leg].joints], LAG)
            behind = float((self._legs.feet(self._leg_angles("measured")) - self._legs.feet(wanted))[leg, 2])
            seen = (behind, *(self._now.tilt or (0.0, 0.0)))
            if self._now.now - began < 0.4:  # as it is in the air
                free.append(seen)
                continue
            more = np.array(seen) - np.median(free, axis=0)
            stands = stands + 1 if more[0] > PUSHED or np.abs(more[1:]).max() > LEANS else 0
        await self._wait(2 * LAG)
        if stands == 3:
            self._touches.append(Touch(leg, self._leg_angles("measured"), near))
        now = self._legs.feet(self._leg_angles("commanded"))[leg]
        await self._foot(leg, now, above)
        return stands == 3

    def _put(self, leg: int, foot: Array) -> None:
        if not self._reach(leg, foot):
            raise Problem("A leg cannot reach the place where it is checked. This check does not fit this robot.")

    def _reach(self, leg: int, foot: Array) -> bool:
        """Wishes the foot there. False, and nothing changes, when the leg is too short for it."""
        feet = self._home.copy()
        feet[leg] = foot
        angles = self._legs.angles(feet)[leg]
        if np.isnan(angles).any():
            return False
        wished = dict(zip(self._robot.leg[leg].joints, angles.tolist(), strict=True))
        self._leg = {name: min(max(at, self._limits[name][0]), self._limits[name][1]) for name, at in wished.items()}
        return True

    # ------------------------------------------------------------ the guard

    @property
    def _now(self) -> State:
        assert self._state
        return self._state

    def _wish(self) -> Command:
        more: dict[str, Any] = {"leg": self._leg} if self._leg else {}
        return Wish(t="wish", v=1, lease=self._lease, seen=self._now.round, joints=self._pose, **more)

    async def _wait(self, seconds: float) -> None:
        until = self._now.now + seconds
        while self._now.now < until:
            await self._round()

    async def _ask(self, command: type[Command], **fields: Any) -> Result:
        self._ids += 1
        number = self._ids
        message: dict[str, Any] = {"t": _NAMES[command], "v": 1, "id": number} | fields
        if command not in (Release, Stop):
            message["seen"] = self._now.round
        if command not in (Take, Stop):
            message["lease"] = self._lease
        await self._lines.send(command.model_validate(message).to_line())
        while number not in self._results:
            await self._round()
        result = self._results.pop(number)
        if not result.ok:
            raise self._refused(result)
        return result

    def _refused(self, result: Result) -> Problem:
        part, error = str(result.part), result.error or ""
        if part in self.found:
            self._note(part, _WHY.get(error, "The robot could not use this servo."))
        return Problem(result.message or _REFUSED.get(error, f"The robot refused: {result.error}."))

    async def _round(self) -> None:
        """Until the next state of the guard, which comes 30 times a second."""
        fresh, before = False, self._state
        while not fresh:
            async with asyncio.timeout(SILENT):
                line = await self._lines.read()
            if line is None:
                raise ConnectionError
            try:
                message = parse("web.sock.out", line)
            except Refusal:
                continue
            if isinstance(message, State):
                self._state, fresh = message, True
            elif isinstance(message, Result):
                if message.id is not None:
                    self._results[message.id] = message
                elif not message.ok and message.error != "no_lease":
                    raise self._refused(message)
            elif isinstance(message, Event):
                if message.offsets:  # read by the guard only after our hello
                    self._offsets = dict(zip(self._names, message.offsets, strict=True))
                if message.what == "control_ended":
                    self._lease = ""
        now = self._now
        self.left = max(self._ends, self.left - (now.now - before.now if before else 0))
        self._sent.append((now.now, np.array([math.nan if at is None else at for at in now.commanded])))
        for name, volts in zip(self._names, now.voltage, strict=True):
            if volts is not None:
                self._volts[name] = min(volts, self._volts.get(name, volts))
        self._look()
        if self._say and self._lease and now.round % 2 == 0:
            await self._lines.send(self._say().to_line())

    def _look(self) -> None:
        """Every round: is all as it should be?"""
        now = self._now
        if self._say and not self._lease:
            self._say = None
            stop = now.last_stop
            if stop and stop.round >= self._taken:
                if stop.part in self.found:
                    self._note(str(stop.part), _WHY.get(stop.reason, "The robot stopped because of this servo."))
                    if (
                        self.doing in (FOLDING, STANDING_UP)
                        and stop.reason == "joint_blocked"
                        and stop.part not in self._limb
                    ):
                        self._note(str(stop.part), TOO_LOW)
                who = "The robot stopped by itself" if stop.by.kind == "guard" else "Somebody stopped the robot"
                raise Problem(f"{who}. Clear the stop, then start again.")
            for warning in now.warnings:
                if warning.part in self.found and warning.code in _WHY:
                    self._note(str(warning.part), _WHY[warning.code])
            raise Problem("The self-check lost control of the robot.")
        if self._closing:
            return
        for name, heat in self._temperatures().items():
            limits = self._joint[name].temperature
            if limits and heat >= limits.warn:
                self._note(name, f"It is hot ({heat:.0f} C). Let it cool down for 15 minutes, then check again.")
                raise Problem(f"A servo is too hot to go on: {self._joint[name].title}.")
        if self.end:
            raise Problem("You ended the check.")
        if now.tilt and self._lease:
            was = self._level or (0.0, 0.0)
            if max(abs(now.tilt[0] - was[0]), abs(now.tilt[1] - was[1])) > (TIPPED if self._level else SETTLES):
                raise Problem("The robot tilted. Was it lifted or pushed? Put it on flat ground.", halt=True)
        for name in self._moving:
            i = self._at[name]
            at, taken = now.measured[i], now.taken[i]
            if at is None or taken is None or now.now - taken > OLD:
                self._note(name, _WHY["joint_silent"])
                raise Problem(f"A servo does not answer: {self._joint[name].title}.")
            if abs(at - float(self._target_then([i], LAG + now.now - taken)[0])) > HELD:
                raise _Held(name)

    def _target_then(self, joints: Sequence[int], ago: float) -> Array:
        """The targets that these joints had so many seconds ago."""
        then = self._now.now - ago
        times = [t for t, _ in self._sent]
        rows: Array = np.array([row[list(joints)] for _, row in self._sent])
        columns: list[Array] = list(rows.T)
        return np.array([np.interp(then, times, column) for column in columns])

    # ------------------------------------------------------------ what the servos say

    def _commanded(self, name: str) -> float:
        at = self._now.commanded[self._at[name]]
        return self._measured(name) if at is None else at

    def _measured(self, name: str) -> float:
        at = self._now.measured[self._at[name]]
        if at is None:
            self._note(name, _WHY["joint_silent"])
            raise Problem(f"A servo does not answer: {self._joint[name].title}.")
        return at

    def _leg_angles(self, which: Literal["commanded", "measured"]) -> Array:
        read = self._commanded if which == "commanded" else self._measured
        return np.array([[read(name) for name in leg.joints] for leg in self._robot.leg])

    def _temperatures(self) -> dict[str, float]:
        return {name: at for name, at in zip(self._names, self._now.temperature, strict=True) if at is not None}

    # ------------------------------------------------------------ the judgment

    def _note(self, name: str, text: str) -> None:
        found = self.found[name]
        found.result = "attention"
        if text not in found.said:
            found.said.append(text)

    def _blame(self, name: str) -> None:
        self._stuck.add(name)
        self._note(
            name,
            "It did not follow its order, so it was not turned further. Turn off the motors and look whether something "
            "is in its way. If it turns freely by hand, check its cable and the screw of its horn.",
        )

    def _look_at_offsets(self) -> None:
        for name, counts in self._offsets.items():
            if counts is not None and abs(counts) > CORRECTION:
                self._note(
                    name,
                    f"It holds a correction of {counts} steps, more than the {CORRECTION} that a servo needs when its "
                    "horn sits on the right tooth. Take the horn off, turn it by one tooth, and check again.",
                )

    def _judge(self) -> None:
        """What the stored corrections and a comparison show."""
        self._look_at_offsets()
        checked = [name for name, found in self.found.items() if found.result != "not_checked"]
        volts = {name: at for name, at in self._volts.items() if name in checked}
        if len(volts) > 2:
            middle = float(np.median(list(volts.values())))
            for name, low in volts.items():
                if low < middle - WEAKER:
                    self._note(
                        name,
                        f"Its voltage fell to {low:.1f} V while the others had {middle:.1f} V. Check the plugs of its "
                        "cable and of the servo before it.",
                    )
        self._judge_floor()

    def _judge_floor(self) -> None:
        seen = {touch.leg for touch in self._touches}
        if len(seen) < len(self._robot.leg) - 1:
            return  # from a few legs alone it would name the wrong servo
        found = judge(self._legs, self._touches)
        if found.leg in seen:
            stands, turn = ("higher", "down") if found.teeth > 0 else ("lower", "up")
            self._note(
                self._robot.leg[found.leg].joints[found.joint],
                f"Its horn seems to be mounted one tooth off: the leg points about 14 degrees {stands} than "
                f"the servo says. Take the horn off, mount it one tooth farther {turn}, check again. Nothing was "
                "corrected."
                if found.teeth
                else "Its horn seems to be on the wrong tooth, but the floor does not say which way. Compare this leg "
                "with the others while the robot stands, mount the horn anew, and check again. Nothing was corrected.",
            )
        elif found.away >= NOT_FLAT:
            self.notes.append(
                "The feet do not agree about where the floor is, and no single servo explains it. Is the floor flat? "
                "If so, more than one leg may be mounted wrong, or something is bent."
            )


_NAMES: dict[type[Command], str] = {
    Take: "take", Arm: "arm", Wish: "wish", Stand: "stand", LieDown: "lie_down", Release: "release", Stop: "stop",
}  # fmt: skip
NOT_FLAT = 0.016  # meters, root of the sum of squares over all touches
_WHY = {  # a stop, a warning or a refusal of the guard that names a servo
    "joint_blocked": "Something held it back, or it has no force. Look whether it is free, then check its cable.",
    "joint_silent": "It does not answer. Check the plugs of its cable and of the servo before it.",
    "part_missing": "It does not answer. Check the plugs of its cable and of the servo before it.",
    "locked_hot": "It is too hot. Let it cool down for 15 minutes, then check again.",
    "outside_limits": "It says that it is beyond its range while the robot lies. Let it stand up and lie down, then "
    "check again. If it says so again, its horn may be mounted one tooth off: compare this leg with the others.",
}
FOLDING = "Folding legs and arm"
STANDING_UP = "Standing up"
TOO_LOW = (
    "If nothing is in the way, a horn of this leg may be mounted one tooth too low, so that this leg alone carries the "
    "robot. Compare it with the other legs."
)
_REFUSED = {
    "outside_limits": "A joint is beyond its range, so the robot refuses to move.",
    "own_body": "The arm is in the way.",
    "held_by_other": "Somebody else is in control of the robot. They must release it first.",
    "stopped": "The robot is stopped. Clear the stop first.",
    "part_missing": "A part of the robot does not answer.",
    "supply_off": "The servos have no power. Switch it on.",
    "locked_battery": "The battery is empty. Charge it first.",
    "locked_hot": "A servo is too hot.",
    "wrong_posture": "The robot is not in the right posture. Let it lie down first.",
    "motion_missing": "The walking program does not run. Restart the robot.",
}
