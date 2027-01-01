"""The self-check of the servos for the page: starts it, tells how it goes on, and keeps the last result."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path

from pydantic import ValidationError

from hexodus.wire import clock
from hexodus.wire.connection import Connection
from hexodus.wire.messages.guard import WebHello
from rospider_os import files, settings
from rospider_os.messages import http as bodies
from rospider_os.robotfile import RobotFile
from rospider_os.robotfile.model import Joint
from rospider_os.selfcheck import Check, Found, takes
from rospider_os.settings import Joined
from rospider_os.web.computer import wall_time
from rospider_os.web.guard import ROUND, Shared
from rospider_os.web.refused import Refused

NAME = "Self-check"
UNSEEN = 5.0  # seconds without a question of a page: nobody watches the robot, so no further movement begins

log = logging.getLogger(__name__)


class SelfCheck:
    def __init__(self, guard: Path, shared: Shared, joined: Joined, robot: RobotFile, path: Path) -> None:
        self._guard, self._shared, self._joined, self._robot, self._path = guard, shared, joined, robot, path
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
        return self._report(self._check, running=True) if self._check else self._last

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
        self._check = Check(guard, self._robot, description, lambda: clock.now() - self._asked < UNSEEN)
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
            try:
                await asyncio.to_thread(
                    files.write, self._path, self._last.model_dump_json(indent=1, exclude_none=True)
                )
            except OSError as error:
                log.warning("The result of the self-check cannot be stored: %s", error)
            self._check = None  # last, so that a page that hears of the end can count on what is stored
        log.info("The self-check is over. %s", check.ended or "All servos were tried")
        for servo in self._last.servos:
            if servo.result == "attention":
                log.warning("Self-check, %s: %s", servo.title, servo.text)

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
        "good": "Answers, follows and stays cool.",
        "attention": " ".join(found.said),
        "in_progress": "Is being checked.",
        "not_checked": "Not checked.",
    }[result]
    return bodies.SelfCheckServo(joint=joint.name, title=joint.title, servo=joint.number, result=result, text=text)
