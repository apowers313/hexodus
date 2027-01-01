"""The self-check of the servos for the page: starts it, tells how it goes on, and keeps the last result.

What it found out about a zero point or a cable is stored and counts after a restart of the programs, which follows by
itself, since the robot lies with its motors off. `undo` takes all of that back (record 0028).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path

from pydantic import ValidationError

from hexodus.wire import clock
from hexodus.wire.connection import Connection
from hexodus.wire.messages.guard import State, WebHello
from rospider_os import files, settings
from rospider_os.messages import http as bodies
from rospider_os.robotfile import RobotFile
from rospider_os.robotfile.model import Joint
from rospider_os.selfcheck import Check, Found, takes
from rospider_os.selfcheck.ranges import Pair, degrees, drawn
from rospider_os.settings import FileRefused, Joined
from rospider_os.settings import found as stored
from rospider_os.web.computer import wall_time
from rospider_os.web.guard import ROUND, Shared
from rospider_os.web.refused import Refused

NAME = "Self-check"
UNSEEN = 5.0  # seconds without a question of a page: nobody watches the robot, so no further movement begins

log = logging.getLogger(__name__)


class SelfCheck:
    def __init__(
        self,
        guard: Path,
        shared: Shared,
        joined: Joined,
        robot: RobotFile,
        path: Path,
        restart: Callable[[], Awaitable[object]],
    ) -> None:
        """restart: starts the robot's programs anew, this one among them. Raises Refused."""
        self._guard, self._shared, self._joined, self._robot, self._path = guard, shared, joined, robot, path
        self._restart = restart
        self._exchanged: set[str] = set()  # joints with another servo that were looked after
        self._check: Check | None = None
        self._starting = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._asked = 0.0
        nothing = bodies.SelfCheck(running=False, doing="", left=0, takes=takes(robot), notes=[], servos=[])
        self._last = nothing.model_copy(update={"servos": [_servo(joint, Found()) for joint in robot.joint]})
        try:
            self._last = bodies.SelfCheck.model_validate_json(path.read_bytes())
        except FileNotFoundError:
            pass
        except (OSError, ValidationError):
            log.warning("%s cannot be read. The last self-check is forgotten", path)

    def seen(self) -> bodies.SelfCheck:
        """How it goes on. A page that asks watches."""
        self._asked = clock.now()
        report = self._report(self._check, running=True) if self._check else self._last
        return report.model_copy(update={"can_undo": stored.can_undo()})

    async def start(self) -> None:
        """Raises Refused when the robot is not ready for it."""
        async with self._starting:  # or two pages could begin one each
            await self._start()

    async def _start(self) -> None:
        if self._check:
            raise Refused("busy", "The self-check runs already.")
        for _ in range(10):  # a page that has just given control back is still named for a round or two
            if self._shared.state.holder:
                await asyncio.sleep(ROUND)
        state = self._shared.state
        if state.holder:
            text = "Somebody is in control of the robot. Release it first, then start the self-check."
            raise Refused("held_by_other", text, holder=state.holder)
        if state.status == "stopped":
            raise Refused("stopped", "The robot is stopped. Clear the stop first.")
        if state.status == "settling":
            raise Refused("busy", "The robot is still coming to rest. Try again in a moment.")
        if state.posture == "not_known":  # from anywhere else it lies down and folds legs and arm by itself
            raise Refused("wrong_posture", "Nobody knows how the robot stands: a servo does not answer.")
        guard = await Connection.open(self._guard, WebHello(t="hello", v=1, kind="program", name=NAME))
        self._asked = clock.now()
        description = settings.description(self._joined)
        self._check = Check(
            guard,
            self._robot,
            description,
            lambda: clock.now() - self._asked < UNSEEN,
            before={one.joint: (one.held.low, one.held.high) for one in self._last.servos if one.held},
            zeros={name: joint.zero for name, joint in self._joined.joint.items()},
        )
        self._task = asyncio.create_task(self._run(self._check, guard.close))

    def end(self) -> None:
        if self._check:
            self._check.end = True

    async def _run(self, check: Check, close: Callable[[], Awaitable[None]]) -> None:
        log.info("The self-check begins")
        try:
            await check.run()
        except Exception:
            log.exception("The self-check failed by a mistake of its own")
            check.ended = "The self-check failed by a mistake of its own. Download the logs."
        finally:
            await close()  # without a connection there is no control: the robot settles and lies down
            self._last = self._report(check, running=False)
            changed = bool(check.changes) and await asyncio.to_thread(self._keep, check)
            await self._write()
            self._check = None  # last, so that a page that hears of the end can count on what is stored
        log.info("The self-check is over. %s", check.ended or "All servos were tried")
        for servo in self._last.servos:
            if servo.result == "attention":
                log.warning("Self-check, %s: %s", servo.title, servo.text)
        if changed:
            await self._use()

    def _keep(self, check: Check) -> bool:
        """Stores what the check found, and says so beside each servo. False: nothing was stored."""
        servos, titles = {one.joint: one for one in self._last.servos}, list[str]()
        try:
            left = stored.keep(self._robot, check.changes)
        except (OSError, FileRefused) as error:
            log.warning("What the self-check found cannot be stored: %s", error)
            left = dict.fromkeys(check.changes, str(error))
        for name, change in check.changes.items():
            one = servos[name]
            if name in left:
                text = f"{one.text} This could not be set by itself: {left[name]}."
                servos[name] = one.model_copy(update={"result": "attention", "text": text})
                continue
            limits = [degrees(at) for at in change.limits if at is not None]
            done = f"{degrees(change.shift)} degrees" if change.shift else f"no farther than {limits[0]} degrees"
            titles.append(f"{one.title}, {done}")
            servos[name] = one.model_copy(update={"set": done, "text": f"{one.text} Set by itself: {done}."})
            log.warning("The self-check stored: %s, %s", one.title, done)
        notes = [*self._last.notes, *([f"Set by itself: {'; '.join(titles)}."] if titles else [])]
        self._last = self._last.model_copy(update={"servos": list(servos.values()), "notes": notes})
        return bool(titles)

    async def _write(self) -> None:
        try:
            await asyncio.to_thread(files.write, self._path, self._last.model_dump_json(indent=1, exclude_none=True))
        except OSError as error:
            log.warning("The result of the self-check cannot be stored: %s", error)

    async def _use(self) -> None:
        """What was stored counts from the next start."""
        for _ in range(10):  # the guard has just lost the one who was in control
            if self._shared.status == "watching":
                break
            await asyncio.sleep(ROUND)
        try:
            await self._restart()
        except Refused as refused:
            log.warning("The programs could not be restarted: %s", refused)
            notes = [*self._last.notes, "Restart the programs, then it counts."]
            self._last = self._last.model_copy(update={"notes": notes})
            await self._write()

    async def undo(self) -> None:
        """The joints as before the robot first set one by itself. Raises Refused."""
        if self._check:
            raise Refused("busy", "The self-check runs. End it first.")
        if self._shared.state.force != "limp":
            raise Refused("motors_on")
        if not stored.can_undo():
            raise Refused("not_supported", "Nothing was set by itself.")
        try:
            await asyncio.to_thread(stored.undo)
        except FileRefused as refused:
            raise Refused("settings_refused", f"It could not be undone. {refused.mistakes[0]}") from None
        except OSError:
            text = "The robot could not store this. Its card may be full or damaged."
            raise Refused("no_space", text) from None
        log.warning("What the self-check had stored is undone")
        servos = [
            one.model_copy(
                update={"set": None, "held": None, "text": one.text.removesuffix(f" Set by itself: {one.set}.")}
            )
            for one in self._last.servos
        ]
        undone = "What the robot had set by itself is undone."
        self._last = self._last.model_copy(update={"servos": servos, "notes": [undone]})
        await self._write()
        await self._use()

    def see(self, state: State) -> None:
        """Another servo sits where one was measured: what is stored of it says nothing any more, and a zero point that
        is one tooth off would turn the joint wrongly. Only while nothing holds; until then the old value stays."""
        other = {w.part for w in state.warnings if w.code == "servo_exchanged" and w.part} - self._exchanged
        if other and state.force == "limp" and not state.holder and not self._check:
            self._exchanged |= other
            self._task = asyncio.create_task(self._forget(other))

    async def _forget(self, joints: set[str]) -> None:
        try:
            if not await asyncio.to_thread(stored.forget, joints):
                return
        except (OSError, FileRefused) as error:
            log.warning("What was measured of an exchanged servo stays stored: %s", error)
            return
        said, servos = "It was exchanged since then. Check the servos again.", list[bodies.SelfCheckServo]()
        for one in self._last.servos:
            if one.joint in joints:
                one = bodies.SelfCheckServo(
                    joint=one.joint, title=one.title, servo=one.servo, result="not_checked", text=said
                )
                log.warning("%s has another servo: what was measured of the old one is deleted", one.title)
            servos.append(one)
        self._last = self._last.model_copy(update={"servos": servos})
        await self._write()
        await self._use()

    def _report(self, check: Check, *, running: bool) -> bodies.SelfCheck:
        return bodies.SelfCheck(
            running=running,
            doing=check.doing,
            left=round(check.left),
            takes=takes(self._robot),
            time=None if running else wall_time(),
            ended=check.ended or None,
            notes=check.notes,
            servos=[
                _servo(joint, check.found[joint.name], now=joint.name in check.trying) for joint in self._robot.joint
            ],
        )


def _servo(joint: Joint, found: Found, *, now: bool = False) -> bodies.SelfCheckServo:
    """now: it is tried at this moment. What was found wrong is told at once all the same."""
    result = "in_progress" if now and found.result != "attention" else found.result
    text = {
        "good": found.text,
        "attention": " ".join(found.said),
        "in_progress": "Is being checked.",
        "not_checked": "Not checked.",
    }[result]
    low, high = found.stops
    return bodies.SelfCheckServo(
        joint=joint.name,
        title=joint.title,
        servo=joint.number,
        result=result,
        text=text,
        reached=_sides((low and low.at, high and high.at)),
        ends=_sides((low.at if low and low.why == "end" else None, high.at if high and high.why == "end" else None)),
        drawn=_sides(drawn(joint)),
        held=_sides(found.held),
    )


def _sides(pair: Pair) -> bodies.Sides | None:
    low, high = (None if at is None else round(at, 4) for at in pair)
    return None if low is None and high is None else bodies.Sides(low=low, high=high)
