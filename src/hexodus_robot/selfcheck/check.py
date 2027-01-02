"""The course of the self-check: what moves, how far, when it ends, and what is said about each servo.

It asks the guard for everything, as any program does, so limits, heat, tilt, Stop and silence are the guard's as ever.
What it adds: it notices at once when a joint falls behind, and turns back before the guard has to call it blocked; and
it stops when the body tilts or a foot finds no floor, because then somebody has lifted the robot.

Every joint turns through its whole range. The knees and the hips at the corners go on slowly, past their limits, to
where their own metal ends them: three short touches each. What these ends say stands in ranges.py.
"""

import asyncio
import math
from collections import deque
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import numpy as np

from hexodus.wire.connection import Connection
from hexodus.wire.messages import Refusal
from hexodus.wire.messages.guard import (
    Arm,
    Command,
    Event,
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
from hexodus_robot.motion.geometry import Array, Legs
from hexodus_robot.motion.limb import PACE
from hexodus_robot.robotfile import RobotDescription, RobotFile
from hexodus_robot.robotfile.description import PAST_END
from hexodus_robot.selfcheck import ranges
from hexodus_robot.selfcheck.floor import Touch, judge
from hexodus_robot.selfcheck.ranges import DEGREE, Ended, Pair, degrees
from hexodus_robot.settings.found import Change

SECONDS = {"limb": 137, "stand": 7, "leg": 100, "rest": 41, "lie_down": 9}  # how long each part takes, in the simulator

PATIENCE = 60.0  # seconds that it holds still, between two movements, until somebody watches again
INSIDE = 0.02  # radians that a joint stays inside its limits
COOL = 30.0  # seconds without force after every two legs: standing warms the servos, and so they cool as fast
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

# The end of a joint. One servo of this kind was seen to press with all its force 3 to 4 degrees past its target.
SLOW_WAY = 20 * DEGREE  # before the drawn end: one tooth of the horn, the drawing's 3, and room
SLOW = 10 * DEGREE  # rad/s on this last part, and no faster past the limits
MET = 3 * DEGREE  # behind, in two readings running: this is the end. Free joints were 1.7 behind at most (measured)
TOUCHES = 3
# Back from the end at once, and far: the guard takes a leg for held that moves less than 2.5 while its order swings.
OFF = 5 * DEGREE
AGREE = 1 * DEGREE  # the touches of one end

# Radians. With the folded arm and the other legs standing, a leg stays 11 mm off everything and its foot 24 mm off the
# floor on these ways (calculated from robot.urdf, whose boxes are larger than the parts). Upper leg and knee:
UPPER_OUT, UPPER_IN = 1.3, 1.82  # where a knee turns outward and inward
KNEE_UP, KNEE_DOWN, KNEE_ASIDE = 0.3, 1.8, 1.15  # where the upper leg goes up and down, and where the hip turns
LOWEST = -0.35  # of the upper leg: below, the foot would meet the floor
# What else of the limb bends when this joint turns, to the other side, or it would meet body or floor.
BENDS = {"limb_elbow": ("limb_wrist", 0.7), "limb_shoulder": ("limb_elbow", 1.87)}


def takes(robot: RobotFile) -> int:
    """Seconds for the whole check, about."""
    rests = max(0, (len(robot.leg) - 1) // 2)
    standing = SECONDS["stand"] + SECONDS["leg"] * len(robot.leg) + SECONDS["rest"] * rests
    return SECONDS["limb"] + (standing if robot.leg else 0) + SECONDS["lie_down"]


Judged = Literal["good", "attention", "not_checked"]


@dataclass
class Found:
    """What is known about one servo."""

    result: Judged = "not_checked"
    said: list[str] = field(default_factory=list[str])
    behind: float = 0.0  # radians: the farthest from its target at rest
    stops: list[Ended | None] = field(default_factory=lambda: [None, None])  # where it ended its way, low and high
    held: Pair = (None, None)  # where something held it inside its range, for the next check
    text: str = ""  # when nothing is wrong: how far it turns


class Problem(Exception):
    """The check ends here. The text is for people. halt: at once, with a Stop."""

    def __init__(self, text: str, *, halt: bool = False) -> None:
        super().__init__(text)
        self.halt = halt


class _Held(Exception):
    def __init__(self, joint: str, at: float) -> None:
        super().__init__(joint)
        self.joint, self.at = joint, at


class Check:
    """One run. `run()` returns when the robot lies again, or when the guard has stopped it. It never raises Problem.

    watched: False while nobody looks at the page. Then no further movement begins; after PATIENCE the check ends.
    before: what the last check found in `held`, by joint
    only, touches, past: for careful first trials. These joints alone, fewer touches, and no target farther past a drawn
    end than so many radians. Then the feet do not feel for the floor
    """

    def __init__(
        self,
        guard: Connection,
        robot: RobotFile,
        description: RobotDescription,
        watched: Callable[[], bool] = lambda: True,
        *,
        before: Mapping[str, Pair] | None = None,
        zeros: Mapping[str, float] | None = None,
        only: Collection[str] | None = None,
        touches: int = TOUCHES,
        past: float = math.inf,
    ) -> None:
        self._guard, self._robot, self._watched = guard, robot, watched
        self._names = list(guard.hello.joints)
        self._at = {name: i for i, name in enumerate(self._names)}
        self._limits = {name: joint.limits for name, joint in description.joints.items()}
        self._offsets = dict(zip(self._names, guard.hello.offsets, strict=True))
        self._scale = dict(zip(self._names, guard.hello.stored_limits or [None] * len(self._names), strict=True))
        self._before, self._zeros = before or {}, zeros or {}
        self._only, self._wanted_touches, self._past = only, touches, past
        self._pairs = description.pair_limits
        self._legs = Legs(description)
        self._joint = {joint.name: joint for joint in robot.joint}
        self._limb = [joint.name for joint in robot.joint if joint.direct]
        self._state: State | None = None
        self._lease, self._taken = "", 0  # and the round in which we got it
        self._say: Callable[[], Command] | None = None  # what keeps the control: repeated every other round
        self._pose: dict[str, float] = {}  # what is wished for the limb
        self._leg: dict[str, float] = {}  # and for the leg that moves alone
        self._sent: deque[tuple[float, Array]] = deque(maxlen=30)  # the last second of targets
        self._level: tuple[float, float] | None = None
        self._moving: tuple[str, ...] = ()  # joints that must follow
        self._stuck: set[str] = set()  # joints that did not, and are turned no more
        self.volts: dict[str, float] = {}  # the lowest
        self._touches: list[Touch] = []
        self._lifted: dict[str, float] = {}  # where the leg began that turns its joints now
        self._home: Array | None = None  # where the feet stand
        self._touching = ""  # a joint that goes slowly to its end, and the guard knows where that is
        self._slowly = ""  # one that goes as slowly and has no drawn end
        self._met: tuple[float, int] = (-math.inf, 0)  # its last reading, and how many running were behind
        self._own_body = False  # the guard said that the arm would be in the way
        self._closing = False  # on the way to lying down nothing asks for an end any more
        self.end = False  # set it to end the check in order
        self.found = {name: Found() for name in self._names}
        self.changes: dict[str, Change] = {}  # what is to be stored. Empty when the check was ended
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
        except Refusal:
            self.ended = "The safety program stopped answering. The robot settles by itself."
        await asyncio.to_thread(self._judge)  # it computes too long for a program that answers pages meanwhile
        self.doing, self.left, self.trying = "", 0, ()

    async def _course(self) -> None:
        self.doing = "Getting ready"
        await self._round()
        await self._take()
        if self._now.posture == "standing":  # it begins on the floor
            self.doing = "Lying down"
            await self._lie_down()
            await self._take()
        await self._fold()
        self._pose = {name: self._commanded(name) for name in self._limb}
        self._say = self._wish
        if any(self._wanted(name) for name in self._limb):
            await self._part("limb", self._check_limb())
        legs = [i for i, leg in enumerate(self._robot.leg) if any(self._wanted(name) for name in leg.joints)]
        for number, leg in enumerate(legs):
            if number and number % 2 == 0:
                await self._part("rest", self._rest())
            elif not number:
                self.doing = STANDING_UP
                await self._part("stand", self._stand())
            self.doing, self.trying = f"{self._robot.leg[leg].title} leg", tuple(self._robot.leg[leg].joints)
            await self._part("leg", self._check_leg(leg))
            self.trying = ()
        await self._part("lie_down", self._leave(halt=False))

    async def _take(self) -> None:
        """Control, then the motors. Arming may wait for seconds, and whoever is silent for so long loses control."""
        self._lease = (await self._ask(Take, name="Self-check")).lease or ""
        self._taken, self._say = self._now.round, self._keep
        await self._ask(Arm)
        self._sent.clear()  # targets from before were no orders: limp, the arm sank since then or was turned by hand

    def _wanted(self, name: str) -> bool:
        return self._only is None or name in self._only

    async def _rest(self) -> None:
        """Without force on the floor, and up again. Somebody else may take control meanwhile; then the check ends."""
        self.doing = "Letting the servos cool down"
        self._moving = ()
        self._closing = True  # it lies down in any case; whoever asks for an end is heard after that
        await self._lie_down()
        self._closing = False
        await self._wait(COOL)
        await self._seen()  # or the motors would go on while nobody watches
        await self._take()
        self.doing = STANDING_UP
        await self._stand()

    async def _seen(self) -> None:
        """Before each movement: nothing moves while nobody watches. Until then it holds still, as Stop would."""
        if self._closing or self._watched():
            return
        doing, self.doing = self.doing, "Paused until this tab is in front again"
        began, self._moving = self._now.now, ()
        while not self._watched():
            if self._now.now - began > PATIENCE:
                raise Problem("Check servos was not in front for 1 min, so the check ended.")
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
            elif self._now.status == "moving" and self._say and self._home is not None:
                await self._foot_home()  # from high up it takes some seconds
            self._say = self._keep
            while self._now.playing:
                await self._round()
            await self._lie_down()
            if self._lease:
                await self._ask(Release)
        except Problem as problem:
            self.ended = f"{self.ended} {problem}".strip()
        except Refusal:
            self.ended = self.ended or "The safety program stopped answering. The robot settles by itself."

    async def _lie_down(self) -> None:
        self._say = None  # from here on the guard needs nobody, and control ends with it
        await self._ask(LieDown)
        for _ in range(900):
            await self._round()
            if self._now.status == "stopped":
                raise Problem("The robot was stopped while it lay down. Clear the stop, then let it lie down.")
            # Limp it is a moment before the guard has finished, and until then it refuses the next order.
            if self._now.force == "limp" and self._now.posture == "lying" and self._now.status != "lying_down":
                return
        raise Problem("The robot did not come to lie with its motors off.")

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
            if not self._wanted(name) or self._stuck & {name, *BENDS.get(name, ())[:1]}:
                continue  # without the bend it would come too near to the floor or the robot
            self.doing, self.trying = self._joint[name].title, (name,)
            try:
                for side in (0, 1):
                    await self._limb_outward(name, side)
            except _Held as held:  # it did not come back either
                self._blame(held.joint)
                await self._back(upright)
                if abs(self._measured(held.joint) - upright.get(held.joint, 0.0)) > 2 * HELD:
                    break  # leaning like this, the rest of the arm could meet something
        self.doing, self.trying = "Folding the arm", ()
        await self._back(folded)

    async def _limb_outward(self, name: str, side: int) -> None:
        """To one side of its range and back. Raises _Held when a joint does not come back."""
        way = 1 if side else -1
        limits, grip = self._limits[name], self._joint[name].gripper
        if grip:  # never beyond: the gears of a gripper can part
            least, most = sorted((grip.closed, grip.open))
            limits = max(limits[0], least), min(limits[1], most)
        goal = {name: limits[side] - way * INSIDE}
        if (bend := BENDS.get(name)) and bend[0] in self._pose:
            goal[bend[0]] = -way * bend[1]
        upright = {joint: self._pose[joint] for joint in goal}
        try:
            arrived = await self._move(goal)
            await self._wait(STILL)
            if arrived:
                self._rested(name)
            self.found[name].stops[side] = Ended(self._measured(name), "free")
        except _Held as held:
            self._pose |= {joint: self._commanded(joint) for joint in goal}
            self._pose[held.joint] = min(max(held.at, self._limits[held.joint][0]), self._limits[held.joint][1])
            self._was_held(held, side, abs(held.at - upright[held.joint]))
        await self._move(upright)
        self._passed(name)

    def _was_held(self, held: _Held, side: int, way: float) -> None:
        """way: how far it had come before."""
        if way < HELD:
            self._blame(held.joint)
            return
        self.found[held.joint].stops[side] = Ended(held.at, "held")
        if held.joint in self._limb:  # what the legs say is judged at the end, all together
            self._note(
                held.joint,
                f"It was held at {degrees(held.at)} degrees, inside its range. Look whether a cable or something "
                "beside the robot holds it, then check again.",
            )

    def _rested(self, name: str) -> None:
        """It is where it was sent, and has come to rest."""
        found = self.found[name]
        found.behind = max(found.behind, abs(self._measured(name) - self._commanded(name)))
        if found.behind > SHORT:
            self._note(
                name,
                f"It rests {degrees(found.behind)} degrees short of its order, {degrees(self._commanded(name))} "
                "degrees. Something may hold it there, its gears may be worn, or its horn may be loose. Look at the "
                "cable, tighten the screw of the horn, then check again.",
            )

    def _passed(self, name: str) -> None:
        found = self.found[name]
        if found.result == "not_checked" and None not in found.stops:
            found.result = "good"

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

    async def _move(self, pose: Mapping[str, float]) -> bool:
        """The limb, all joints together, slowly. False: it would meet the robot itself, so it stays before."""
        await self._seen()
        start = {name: self._pose[name] for name in pose}
        way = max((abs(pose[name] - start[name]) for name in pose), default=0.0)
        self._moving = tuple(name for name in pose if abs(pose[name] - start[name]) > 1e-3)
        began, self._own_body = self._now.now, False
        while (part := (self._now.now - began) * PACE / max(way, 1e-6)) < 1 and not self._own_body:
            self._pose |= {name: start[name] + (pose[name] - start[name]) * part for name in pose}
            await self._round()
        if not self._own_body:
            self._pose |= pose
            await self._wait(2 * LAG)
        if self._own_body:
            self._pose |= {name: self._commanded(name) for name in pose}
            await self._wait(2 * LAG)
        return not self._own_body

    # ------------------------------------------------------------ the legs, one after the other

    async def _check_leg(self, leg: int) -> None:
        await self._seen()
        assert self._home is not None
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
            if max(abs(self._commanded(name) - at) for name, at in self._leg.items()) > 0.01:
                raise Problem(NOT_ALONE)
            if self._only is None:  # first, because a joint that is held ends what is left of this leg
                await self._feel_floor(leg, home, near, up)
                await self._foot(leg, home + near + up, home + up)
                await self._wait(STILL)
            await self._turn_all(*names)
        except _Held as held:
            self._blame(held.joint)
        await self._foot_home()
        self._level = None
        await self._wait(STILL)

    async def _foot_home(self) -> None:
        """To where it stood. From far away the walking program first leads it over that place."""
        assert self._home is not None
        self._moving, self._leg, self._touching = (), {}, ""
        for _ in range(600):
            await self._round()
            if np.abs(self._legs.feet(self._leg_angles("commanded")) - self._home).max() < 1e-3:
                break

    async def _feel_floor(self, leg: int, home: Array, near: Array, up: Array) -> None:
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

    async def _turn_all(self, hip: str, upper: str, knee: str) -> None:
        """Each joint to both sides, where nothing else is near. Ends with the foot above the place where it stood."""
        self._lifted = lifted = dict(self._leg)
        await self._go({upper: UPPER_OUT})
        await self._go({knee: KNEE_UP})
        if self._wanted(knee):
            await self._leg_outward(knee, 1)
        await self._go({upper: UPPER_IN})
        if self._wanted(knee):
            await self._leg_outward(knee, 0)
        if self._wanted(upper):
            await self._leg_outward(upper, 1)
        await self._go({upper: UPPER_OUT})
        # Down it goes only with the knee far out, and where that is, the two ends of the knee have said.
        low, high = self.found[knee].stops
        shift = ranges.knee_shift(self._joint[knee], (low, high), self._scale.get(knee), (0.0, 0.0))
        if self._wanted(upper) and shift is not None:
            await self._go({knee: KNEE_DOWN + shift})
            await self._leg_outward(upper, 0, LOWEST)
        aside = min(KNEE_ASIDE, self._limits[knee][1] - INSIDE)  # only one joint may be past its limits
        await self._go({knee: aside})
        if self._wanted(hip) and aside > KNEE_ASIDE - 0.3:
            for side in (0, 1):
                await self._leg_outward(hip, side)
        await self._go({knee: lifted[knee]})
        await self._go(lifted)

    async def _go(self, angles: Mapping[str, float]) -> None:
        if not await self._turn(angles):
            raise Problem(NOT_ALONE)

    async def _leg_outward(self, name: str, side: int, lowest: float = -math.inf) -> None:
        """To one side and back. Raises _Held when a joint does not come back, or another one is held."""
        way, middle = 1 if side else -1, self._leg[name]
        end, scale = ranges.drawn(self._joint[name])[side], self._scale.get(name)
        goal = max(self._limits[name][side] - way * INSIDE, lowest)
        if end is not None and scale is not None:
            farthest = [end + way * min(PAST_END, self._past), scale[side]]
            goal = (min if side else max)(farthest) - way * 0.005
        try:
            if end is not None and scale is not None:
                await self._turn({name: end - way * SLOW_WAY})
                stop = await self._find_end(name, goal, way)
            else:  # no end is drawn. On the wrong tooth it meets one all the same, and slowly, or the guard stops it
                await self._turn({name: goal - way * min(SLOW_WAY, abs(goal - middle))})
                self._slowly, self._met = name, (-math.inf, 0)
                if await self._turn({name: goal}, SLOW):
                    await self._wait(STILL)
                    self._rested(name)
                stop = Ended(self._measured(name), "free")
            self.found[name].stops[side] = stop
        except _Held as held:
            if held.joint != name:
                raise
            self._moving, self._leg[name] = (), held.at - way * OFF  # nothing presses while it waits
            await self._arrives([name])
            await self._wait(STILL)
            self._was_held(held, side, max(abs(held.at - middle), abs(middle - self._lifted[name])))
        finally:
            self._slowly = ""
        await self._go({name: middle})
        self._passed(name)

    async def _find_end(self, name: str, goal: float, way: int) -> Ended:
        """Slowly until it falls behind, back at once, and again."""
        ends = list[float]()
        try:
            for _ in range(self._wanted_touches):
                self._touching, self._met = name, (-math.inf, 0)
                try:
                    await self._turn({name: goal}, SLOW)
                    await self._wait(STILL)
                except _Held as held:
                    if held.joint != name:
                        raise
                    ends.append(held.at)
                    self._moving, self._leg[name] = (), held.at - way * OFF
                    await self._arrives([name])
                    await self._wait(STILL)
                else:
                    if ends:
                        return Ended(ends[0], "unsure")
                    return Ended(self._measured(name), "free")
        finally:
            self._touching = ""
        return Ended(float(np.median(ends)), "end" if max(ends) - min(ends) <= AGREE else "unsure")

    async def _turn(self, angles: Mapping[str, float], pace: float = PACE) -> bool:
        """False: the walking program leads the leg no farther, because its foot would come too near to the floor."""
        await self._seen()
        start, began = dict(self._leg), self._now.now
        way = max(abs(angles[name] - start[name]) for name in angles)
        self._moving = tuple(name for name in angles if abs(angles[name] - start[name]) > 1e-3)
        while (part := (self._now.now - began) * pace / max(way, 1e-6)) < 1:
            self._leg |= {name: start[name] + (angles[name] - start[name]) * part for name in angles}
            await self._round()
        self._leg |= angles
        arrived = await self._arrives(angles)
        await self._wait(2 * LAG)
        return arrived

    async def _arrives(self, names: Collection[str]) -> bool:
        """Past its limits a joint comes later than it was wished for. False: it went no farther."""
        last, since = [math.inf], self._now.now
        while max(abs(self._commanded(name) - self._leg[name]) for name in names) > 0.005:
            now = [self._commanded(name) for name in names]
            if max(abs(a - b) for a, b in zip(now, last, strict=False)) > 1e-3:
                last, since = now, self._now.now
            if self._now.now - since > STILL:
                return False
            await self._round()
        return True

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
        assert self._home is not None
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
        for name, at in self._leg.items():
            low, high = self._limits[name]
            if name == self._touching or not (low <= at <= high and low <= self._commanded(name) <= high):
                more["touch"] = name
        return Wish(t="wish", v=1, lease=self._lease, seen=self._now.round, joints=self._pose, **more)

    async def _wait(self, seconds: float) -> None:
        until = self._now.now + seconds
        while self._now.now < until:
            await self._round()

    async def _ask(self, command: type[Command], **fields: Any) -> Result:
        message: dict[str, Any] = {"t": _NAMES[command], "v": 1} | fields
        if command not in (Release, Stop):
            message["seen"] = self._now.round
        if command not in (Take, Stop):
            message["lease"] = self._lease
        answer = await self._guard.order(command.model_validate(message))
        while not answer.done():
            await self._round()
        result = answer.result()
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
        before = self._state
        while not isinstance(message := await self._guard.hear(), State):
            if isinstance(message, Result):
                if message.error == "own_body":
                    self._own_body = True
                elif not message.ok and message.error != "no_lease":
                    raise self._refused(message)
            if isinstance(message, Event):
                if message.offsets:  # read by the guard only after our hello
                    self._offsets = dict(zip(self._names, message.offsets, strict=True))
                if message.stored_limits:
                    self._scale = dict(zip(self._names, message.stored_limits, strict=True))
                if message.what == "control_ended":
                    self._lease = ""
        self._state = now = message
        self.left = max(self._ends, self.left - (now.now - before.now if before else 0))
        self._sent.append((now.now, np.array([math.nan if at is None else at for at in now.commanded])))
        for name, volts in zip(self._names, now.voltage, strict=True):
            if volts is not None:
                self.volts[name] = min(volts, self.volts.get(name, volts))
        self._look()
        if self._say and self._lease and now.round % 2 == 0:
            await self._guard.send(self._say())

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
                if stop.part in self.found:
                    raise Problem(
                        f"{who} because of a servo: {self._joint[str(stop.part)].title}. Look at it, clear the stop, "
                        "then start again."
                    )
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
            behind = abs(at - float(self._target_then([i], LAG + now.now - taken)[0]))
            slow = name in (self._touching, self._slowly)
            if slow and taken != self._met[0]:
                self._met = taken, self._met[1] + 1 if behind > MET else 0
            if behind > HELD or (slow and self._met[1] >= 2):
                raise _Held(name, at)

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
        self._judge_ranges()
        checked = [name for name, found in self.found.items() if found.result != "not_checked"]
        volts = {name: at for name, at in self.volts.items() if name in checked}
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

    def _judge_ranges(self) -> None:
        """Where the joints ended. What is to be stored is there only when nothing ended the check."""
        stops = {name: (found.stops[0], found.stops[1]) for name, found in self.found.items() if any(found.stops)}
        known = ranges.Known(stops, self._limits, self._scale, self._before, self._zeros)
        for name, one in ranges.judge(self._robot, known).items():
            self.found[name].held = one.held
            for text in one.said:
                self._note(name, text)
            if (one.shift or one.limits != (None, None)) and not self.ended:
                self.changes[name] = Change(one.shift, one.limits, self._offsets[name])
        for name, found in self.found.items():
            found.text = self._range_text(name, found)

    def _range_text(self, name: str, found: Found) -> str:
        low, high = found.stops
        if not low or not high:
            return "Answers, follows and stays cool."
        ends = ranges.drawn(self._joint[name])
        text = f"Turns from {degrees(low.at)} to {degrees(high.at)} degrees"
        named = [f"{degrees(end)}" for end in ends if end is not None]
        text += f"; the drawing ends it at {' and '.join(named)}." if named else "."
        if abs(self._zeros.get(name, 0.0) + self.changes.get(name, Change()).shift) > ranges.TOOTH_OFF:
            return (
                f"{text} Its horn sits one tooth off. The robot reckons with that. To have the whole range, mount the "
                "horn anew and check again."
            )
        if None in ends and name not in [leg.joints[1] for leg in self._robot.leg]:
            text += " Whether it sits exactly straight, the robot cannot feel."
        return text

    def _judge_floor(self) -> None:
        seen = {touch.leg for touch in self._touches}
        if len(seen) < len(self._robot.leg) - 1:
            return  # from a few legs alone it would name the wrong servo
        # Without the zero points that the knees' ends have told: they would hide what the floor says of the others.
        none = Change()
        shift = np.array([[self.changes.get(name, none).shift for name in leg.joints] for leg in self._robot.leg])
        found = judge(self._legs, [replace(touch, angles=touch.angles - shift) for touch in self._touches])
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
}
FOLDING = "Folding legs and arm"
STANDING_UP = "Standing up"
NOT_ALONE = "The walking program in use does not move a leg alone, so the legs were not checked."
TOO_LOW = (
    "If nothing is in the way, a horn of this leg may be mounted one tooth too low, so that this leg alone carries the "
    "robot. Compare it with the other legs."
)
_REFUSED = {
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
