"""What several programs want, put together into one wish for the whole robot. No ROS, no socket and no clock in here.

Once a round `Driver.step` looks at the new state of the robot and says what to send: a wish, `keep`, or nothing.
All times are on the robot's clock. Used by the ROS bridge.
"""

import asyncio
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, NamedTuple

from hexodus.order import Pose as Place
from hexodus.order import seen_from
from hexodus.path import WITHIN, JointPath

# ponytail: still files of rospider_os, so this module needs it installed. They are the next to move into this package.
from rospider_os import errors
from rospider_os.messages.guard import Keep, Pose, Result, State, Until, Wish

# A cmd_vel counts for so long. Shorter than the 0.45 s for which the guard believes a wish, so that silence
# on cmd_vel stops the robot by a wish without speed, and control stays.
FRESH = 0.4
REPEAT = 0.2  # seconds between wishes that say nothing new, while the robot comes to rest
KEEP_EVERY = 0.1

ARRIVED = 0.003  # radians: a commanded joint is where the path ends
SERVO_DELAY = 0.2  # seconds until a servo has done what it was told
CLOSE_ENOUGH = 0.1  # radians between target and measurement at the end, when the goal names no tolerance # not measured
SETTLE = 2.0  # seconds after the end of a path to get there, when the goal names no time


def sentence(code: str) -> str:
    """code: what it means."""
    known = errors.ERRORS.get(code)
    text = errors.REASONS.get(code) or (known.text if known else "")
    return f"{code}: {text}" if text else code


@dataclass
class View:
    """The joints of one state by name."""

    now: float
    commanded: Mapping[str, float | None]
    measured: Mapping[str, float | None]
    taken: Mapping[str, float | None]
    gripped: bool


@dataclass(frozen=True)
class Outcome:
    """How an action ended. `code` is empty when it reached its goal."""

    code: str = ""
    text: str = ""
    stalled: bool = False


class Tolerance(NamedTuple):
    path: Mapping[str, float]  # joint -> radians it may be off while moving; not named: not looked at
    goal: Mapping[str, float]  # joint -> radians at the end; not named: CLOSE_ENOUGH; infinite: does not matter
    time: float


@dataclass
class Movement:
    """One action that plays a path."""

    path: JointPath
    tolerance: Tolerance
    done: asyncio.Future[Outcome]
    delay: float = 0.0  # seconds before it starts
    grips: bool = False  # a gripper that closes: holding something is a success too
    feedback: Callable[[float, View], None] | None = None
    began: float | None = field(default=None, init=False)
    _arrived: float | None = field(default=None, init=False)

    def end(self, outcome: Outcome) -> None:
        if not self.done.done():
            self.done.set_result(outcome)

    def step(self, view: View) -> dict[str, float]:
        """The targets for this round. Ends the movement when it is over."""
        if self.began is None:
            self.began = view.now + self.delay
        t = view.now - self.began
        if t < 0:
            return {}
        if self.feedback:
            self.feedback(t, view)
        self._watch(view)
        if t >= self.path.seconds:
            self._finish(t, view)
        return self.path.at(t + WITHIN)

    def _watch(self, view: View) -> None:
        assert self.began is not None
        for name, allowed in self.tolerance.path.items():
            angle, taken = view.measured[name], view.taken[name]
            if angle is None or taken is None or taken < self.began:
                continue
            off = abs(angle - self.path.at(taken - self.began)[name])
            if off > allowed:
                self.end(Outcome("path_tolerance", f"{name} is {off:.3f} rad off its path; {allowed:g} is allowed"))

    def _finish(self, t: float, view: View) -> None:
        final = self.path.at(math.inf)
        if self._arrived is None and all(
            abs((view.commanded[name] or 0.0) - angle) < ARRIVED for name, angle in final.items()
        ):
            self._arrived = view.now
        # Success is what was measured after the servos had time to get there, never what was commanded.
        off = dict.fromkeys(final, math.inf)
        for name, target in final.items():
            angle, taken = view.measured[name], view.taken[name]
            if self._arrived is None or angle is None or taken is None:
                continue
            if taken >= self._arrived + SERVO_DELAY:
                off[name] = abs(angle - target)
        allowed = {name: self.tolerance.goal.get(name, CLOSE_ENOUGH) for name in final}
        if self.grips and view.gripped and t > self.path.seconds + SERVO_DELAY:
            self.end(Outcome(stalled=True))
        elif all(off[name] <= allowed[name] for name in final):
            self.end(Outcome())
        elif t > self.path.seconds + self.tolerance.time:
            worst = max(final, key=lambda name: off[name] - allowed[name] if math.isfinite(allowed[name]) else -1.0)
            where = f"{off[worst]:.3f} rad off its target" if math.isfinite(off[worst]) else "not known to be there"
            late = f"{self.tolerance.time:g} s after the end of the path"
            self.end(Outcome("goal_tolerance", f"{worst} is {where} {late}"))


@dataclass
class Walk:
    """One action that walks to an end of its own. The walking program watches for that end."""

    velocity: tuple[float, float, float]
    unit: Literal["meters", "radians", "steps"]
    amount: float
    done: asyncio.Future[Outcome]
    feedback: Callable[[float], None] | None = None
    gait: str | None = None  # None: the robot chooses
    until: Until | None = field(default=None, init=False)  # its number is that of the round in which it began
    gone: float = field(default=0.0, init=False)
    by: Literal["lidar", "steps"] = field(default="steps", init=False)
    way: Place = field(default=(0.0, 0.0, 0.0), init=False)
    _began: Place = field(default=(0.0, 0.0, 0.0), init=False)

    def end(self, outcome: Outcome) -> None:
        if not self.done.done():
            self.done.set_result(outcome)

    def step(self, state: State) -> None:
        if self.until is None:
            self.until = Until(number=state.round, unit=self.unit, amount=self.amount)
            self._began = state.moved
        self.way = seen_from(self._began, state.moved)
        if state.walked is None or state.walked.number != self.until.number:
            return
        self.gone, self.by = state.walked.gone, state.walked.by
        if self.feedback:
            self.feedback(self.gone)
        if state.walked.done:
            self.end(Outcome() if state.walked.reached else Outcome("walk_ended", sentence("walk_ended")))


class Speed(NamedTuple):
    velocity: tuple[float, float, float]
    at: float  # when it came
    seen: int  # the newest round at that time
    gait: str | None


class Driver:
    """One client, whose wishes may come from several programs. joints: the names, in the robot's order."""

    def __init__(self, joints: Iterable[str], log: Callable[[str], None]) -> None:
        self._names, self._log = list(joints), log
        self.client: int | None = None  # our number at the guard
        self.lease: str | None = None
        self.state: State | None = None
        self.standing_up = False  # asked for and not answered yet: a wish would end it
        self.movements: dict[str, Movement] = {}  # controller -> what it plays
        self._speed: Speed | None = None
        self._walk: Walk | None = None  # in place of a cmd_vel
        self._pose: Pose | None = None
        self._sent: dict[int, Wish] = {}  # wishes without an answer
        self._last: Wish | None = None
        self._wished = self._kept = -math.inf

    # ------------------------------------------------------------ what programs ask

    def halt(self) -> None:
        """Forgets the last cmd_vel."""
        self._speed = None

    def drive(self, velocity: tuple[float, float, float], at: float, gait: str | None = None) -> None:
        if self.state:
            self._stop_walk(Outcome("replaced", "A cmd_vel took its place"))
            self._speed = Speed(velocity, at, self.state.round, gait)

    def walk(self, walk: Walk) -> None:
        """Takes the place of the last cmd_vel and of a walk before."""
        self._stop_walk(Outcome("replaced", "A newer goal took its place"))
        self._speed, self._walk = None, walk

    def pose(self, pose: Pose) -> None:
        self._pose = pose

    def refusal(self, action: str) -> str:
        """Why nothing can move now: a code, or empty. `action` is a key of the state's `cannot`."""
        if self.state is None:
            return "guard_silent"
        if self.lease is None:
            return "stopped" if self.state.status == "stopped" else "no_lease"
        if code := self.state.cannot.get(action):
            return code
        if self.state.playing or self.standing_up:
            return "busy"
        return "" if self.state.status in ("ready", "moving") else "not_armed"

    def commanded(self) -> dict[str, float]:
        """Where the joints were last told to be, as far as that is known."""
        values = self.state.commanded if self.state else []
        return {name: value for name, value in zip(self._names, values, strict=False) if value is not None}

    def play(self, controller: str, movement: Movement) -> None:
        """Takes the place of what this controller plays now."""
        self.stop_playing(controller, Outcome("replaced", "A newer goal took its place"))
        self.movements[controller] = movement

    def stop_playing(self, controller: str, outcome: Outcome) -> None:
        """The joints stay at the last target that was sent for them."""
        if movement := self.movements.pop(controller, None):
            movement.end(outcome)

    def _stop_walk(self, outcome: Outcome) -> None:
        if self._walk:
            self._walk.end(outcome)
        self._walk = None

    def _stop_all(self, outcome: Outcome) -> None:
        self._stop_walk(outcome)
        for controller in list(self.movements):
            self.stop_playing(controller, outcome)

    # ------------------------------------------------------------ what the guard says

    def lost(self, code: str) -> None:
        """Control is gone. Nothing of what was asked before may move the robot later."""
        self.lease = self._speed = self._pose = self._last = None
        self._sent.clear()
        self._stop_all(Outcome(code, sentence(code)))

    def disconnected(self) -> None:
        self.state = self.client = None
        self.standing_up = False
        self.lost("guard_silent")

    def answered(self, result: Result) -> bool:
        """False: this was not about a wish of ours."""
        wish = self._sent.pop(result.id, None) if result.id is not None else None
        if wish is None:
            return False
        if result.ok:
            if wish.pose is not None and wish.pose == self._pose:
                self._pose = None  # the robot keeps it from now on
            return True
        code, part = result.error or "", result.part or ""
        if code in ("no_lease", "stopped", "too_old"):
            return True  # the next state says the rest; one late wish is no reason to give up
        text = sentence(code) + (f" ({part}: {result.allowed} is allowed)" if part and result.allowed else "")
        self._log(f"The robot refused a wish. {text}")
        owners = [c for c, m in self.movements.items() if part in m.path.at(0)]
        if part in ("height", "roll", "pitch"):
            self._pose = None
        elif owners:
            for controller in owners:
                self.stop_playing(controller, Outcome(code, text))
        else:
            self._speed = self._pose = None
            self._stop_all(Outcome(code, text))
        return True

    def step(self, state: State, number: int) -> Wish | Keep | None:
        """What to send after this state. `number` is the id of a wish."""
        passed = state.now - self.state.now if self.state else 0.0
        self.state = state
        if self.standing_up:
            self._last = None  # what the robot folds from now on is for that
        if self.lease is None:
            self._speed = self._pose = None  # what was asked without control is not done later
            return None
        if state.holder is None or state.holder.client != self.client:
            self.lost(state.last_end.reason if state.last_end else "no_lease")
            return None
        folds = state.playing == "rest_limb" and state.status == "moving" and self._last is not None
        if state.playing and not folds:  # a stored motion. What was asked for before is out of date when it ends
            self._speed = self._pose = None
            self._stop_all(Outcome("busy", sentence("busy")))
        if folds:
            wish = self._again(state, number, passed)
        else:
            wish = None if state.playing or self.standing_up else self._wish(state, number)
        if wish:
            self._sent[number], self._last, self._wished = wish, wish, state.now
            if len(self._sent) > 100:  # the guard answers every one; without answers we do not grow
                self._sent.pop(next(iter(self._sent)))
            return wish
        if state.now - max(self._wished, self._kept) >= KEEP_EVERY:
            self._kept = state.now
            return Keep(t="keep", v=1, lease=self.lease, seen=state.round)
        return None

    def _again(self, state: State, number: int, passed: float) -> Wish:
        """The robot first puts something back into its place. Then the last wish follows, and paths go on."""
        assert self._last
        movements = [movement for movement in self.movements.values() if not movement.done.done()]
        for movement in movements:
            if movement.began is not None:
                movement.began += passed
        speed = self._speed if self._speed and state.now - self._speed.at <= FRESH else None
        walks = self._walk is not None and not self._walk.done.done()
        seen = speed.seen if speed else state.round
        if movements or speed or walks or self._last.pose:
            return self._last.model_copy(update={"id": number, "seen": seen})
        # nobody wants it any more
        return Wish(t="wish", v=1, id=number, seen=seen, lease=self._last.lease, within=WITHIN)

    def _wish(self, state: State, number: int) -> Wish | None:
        assert self.lease
        if state.status not in ("ready", "moving"):
            if self._speed or self._pose:
                self._log(f"cmd_vel and cmd_pose do nothing now. {sentence('not_armed')}")
            self._speed = self._pose = None
            self._stop_all(Outcome("not_armed", sentence("not_armed")))
            return None
        speed = self._allowed("walk", self._speed, state)
        if speed and state.now - speed.at > FRESH:
            speed = None
        self._speed = speed
        walk = self._walking(state)
        pose = self._pose = self._allowed("pose", self._pose, state)
        targets = self._targets(state)
        wish = Wish(
            t="wish",
            v=1,
            id=number,
            lease=self.lease,
            # An old cmd_vel stays old for the guard too: its round goes with it.
            seen=speed.seen if speed else state.round,
            velocity=walk.velocity if walk else speed.velocity if speed else None,
            until=walk.until if walk else None,
            gait=walk.gait if walk else speed.gait if speed else None,
            pose=pose,
            joints=targets or None,
            within=WITHIN,
        )
        if targets or pose or walk or (speed and any(speed.velocity)):
            return wish
        # Nothing to do. While the robot still moves, control needs wishes; at rest `keep` is enough.
        said = self._last is not None and not (self._last.joints or self._last.pose or any(self._last.velocity or ()))
        if state.status == "moving" and not (said and state.now - self._wished < REPEAT):
            return wish
        return None

    def _allowed[T](self, action: str, asked: T | None, state: State) -> T | None:
        if asked is not None and action in state.cannot:
            self._log(f"cmd_{'vel' if action == 'walk' else 'pose'} does nothing now. {sentence(state.cannot[action])}")
            return None
        return asked

    def _walking(self, state: State) -> Walk | None:
        if self._walk and (code := state.cannot.get("walk")):
            self._stop_walk(Outcome(code, sentence(code)))
        if self._walk and not self._walk.done.done():  # it may have been canceled
            self._walk.step(state)
        if self._walk and self._walk.done.done():
            self._walk = None
        return self._walk

    def _targets(self, state: State) -> dict[str, float]:
        if self.movements and (code := state.cannot.get("joints")):
            for controller in list(self.movements):
                self.stop_playing(controller, Outcome(code, sentence(code)))
        view = self.view(state)
        targets: dict[str, float] = {}
        for controller, movement in list(self.movements.items()):
            if not movement.done.done():  # it may have been canceled
                targets |= movement.step(view)
            if movement.done.done():
                self.movements.pop(controller)
        return targets

    def view(self, state: State) -> View:
        def by_name(values: Sequence[float | None]) -> dict[str, float | None]:
            return dict(zip(self._names, values, strict=True))

        return View(state.now, by_name(state.commanded), by_name(state.measured), by_name(state.taken), state.gripped)
