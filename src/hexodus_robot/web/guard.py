"""The connections to the guard: the shared one with the state for all viewers, and one for each `live` (11.4)."""

import asyncio
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hexodus.wire import clock
from hexodus.wire.connection import SILENT, Connection
from hexodus.wire.messages import Message, Refusal
from hexodus.wire.messages.common import Party
from hexodus.wire.messages.guard import (
    Command,
    EndPermission,
    Event,
    LieDownAfter,
    Result,
    SetChime,
    Show,
    State,
    TryChime,
    WebHello,
    WebStop,
)
from hexodus_robot.settings.chimes import Notes
from hexodus_robot.settings.chimes import parse as notes_of
from hexodus_robot.web.refused import Refused

AGAIN = 0.3  # seconds between two tries to reach it
STOP_EVERY = 0.05  # seconds between two Stops of the same speaker over HTTP: those that come meanwhile are joined
ROUND = 1 / 30  # seconds

log = logging.getLogger(__name__)


class Shared:
    """The connection that speaks for nobody: it delivers the state, and carries Stop from HTTP."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._guard: Connection | None = None
        self._stops: dict[tuple[str, str], asyncio.Task[None]] = {}  # not sent yet, by speaker
        self._stopped: dict[tuple[str, str], float] = {}  # when a speaker's newest Stop was sent
        self._unheard: WebStop | None = None  # the newest that the guard did not confirm, for the next connection
        self.boot = ""
        self.joints: list[str] = []  # in the order of all lists with one value a joint
        self.cleared = 0  # how often a stop was, or may have been, cleared
        self.lie_down_after: float | None = None  # every guard hears it: its own file may be older
        self.chimes: dict[str, str] = {}  # the same for those that its file does not have, by situation
        self._telling: asyncio.Task[None] | None = None
        self.on_state: list[Callable[[State, str], None]] = []  # with the line as it came

    @property
    def _state(self) -> State | None:
        return self._guard.state if self._guard else None

    @property
    def state(self) -> State:
        """The newest one. Raises Refused when there is none, or it is old."""
        if self._state is None or clock.now() - self._state.now > SILENT:
            raise Refused("guard_silent")
        return self._state

    async def nobody(self, text: str) -> State:
        """The newest state, with nobody in control. Raises Refused with the text when somebody is."""
        for _ in range(10):  # a page that has just given control back is still named for a round or two
            if self.state.holder:
                await asyncio.sleep(ROUND)
        state = self.state
        if state.holder:
            raise Refused("held_by_other", text, holder=state.holder)
        return state

    @property
    def round(self) -> int:
        return self._state.round if self._state else 0

    @property
    def status(self) -> str:
        return self._state.status if self._state else "not_known"

    async def run(self) -> None:
        """For ever: connects, reads, and connects again after the guard has ended."""
        reached = True
        while True:
            try:
                await self._talk()
            except Refusal as error:
                if reached or self._guard:
                    log.warning("No connection to the guard: %s", error)
                reached = False
            finally:
                self._guard = None
            await asyncio.sleep(AGAIN)

    async def _talk(self) -> None:
        guard = await Connection.open(self._path, WebHello(t="hello", v=1))
        try:
            self._guard, self.boot, self.joints = guard, guard.hello.boot, guard.hello.joints
            self.cleared += 1  # perhaps while we were not connected
            log.info("Connected to the guard")
            if stop := self._unheard:
                await guard.send(stop)
                self._unheard = None
            self._telling = asyncio.create_task(self._tell_all())
            while True:
                self._take(await guard.hear(), guard.line)
        finally:
            await guard.close()

    def _take(self, message: Message, line: bytes) -> None:
        if isinstance(message, State):
            text = line.decode()
            for listener in self.on_state:
                listener(message, text)
        elif isinstance(message, Result) and not message.ok:
            log.warning("The guard refused: %s", message.error)
        elif isinstance(message, Event):
            self.cleared += message.what == "stop_cleared"

    async def _ask(self, command: Command) -> None:
        """Sends a command and waits for its result. Raises Refusal."""
        if self._guard is None:
            raise Refused("guard_silent")
        result = await self._guard.ask(command, SILENT)
        if not result.ok:
            raise Refused(result.error or "internal", result.message or "")

    async def stop(self, by: Party, reason: str) -> None:
        """Returns when the stop is latched.

        A speaker's Stops that come faster than STOP_EVERY wait together for the next one that is sent. So nobody can
        bury the Stop of another, and none is answered by a Stop from before it came.
        """
        speaker = by.kind, by.name
        task = self._stops.get(speaker)
        if task is None:
            task = self._stops[speaker] = asyncio.create_task(self._stop(speaker, by, reason))
        await asyncio.shield(task)

    async def _stop(self, speaker: tuple[str, str], by: Party, reason: str) -> None:
        await asyncio.sleep(self._stopped.get(speaker, 0) + STOP_EVERY - clock.now())  # not at all when it is over
        del self._stops[speaker]
        self._stopped[speaker] = clock.now()
        stop = WebStop(t="stop", v=1, by=by, reason=reason)
        try:
            await self._ask(stop)
        except Refusal as refusal:
            if refusal.code == "guard_silent":
                self._unheard = stop
            raise

    async def show(self, text: str) -> None:
        await self._ask(Show(t="show", v=1, text=text))

    async def tell_lie_down_after(self) -> None:
        if self.lie_down_after is not None:
            try:
                await self._ask(LieDownAfter(t="lie_down_after", v=1, seconds=self.lie_down_after))
            except Refusal as refused:  # there is none now; the next one hears it
                log.warning("The guard was not told when the robot lies down: %s", refused)

    async def tell_chimes(self) -> None:
        for name, chime in list(self.chimes.items()):
            try:
                await self._ask(SetChime.model_validate({"t": "chime", "v": 1, "name": name, "notes": notes_of(chime)}))
            except Refusal as refused:  # as above; and with `sounds = false` none is heard
                if refused.code != "not_supported":
                    log.warning("The guard was not told a chime: %s", refused)

    async def _tell_all(self) -> None:
        await self.tell_lie_down_after()
        await self.tell_chimes()

    async def try_chime(self, notes: Notes) -> None:
        await self._ask(TryChime(t="try_chime", v=1, notes=notes))

    async def end_permission(self) -> None:
        await self._ask(EndPermission(t="end_permission", v=1))


def number_of(text: str | bytes) -> int | None:
    """The `id` of a message that could not be read otherwise, so that its sender learns which one it was."""
    try:
        found: Any = json.loads(text)
        number = found.get("id")
    except (ValueError, AttributeError, RecursionError):
        return None
    return number if type(number) is int and 0 <= number < 2**53 else None
