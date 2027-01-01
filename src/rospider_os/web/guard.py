"""The connections to the guard: the shared one with the state for all viewers, and one for each `live` (11.4)."""

import asyncio
import contextlib
import itertools
import json
import logging
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Any

from rospider_os import clock
from rospider_os.messages import MAX_FROM_GUARD, Refusal, parse
from rospider_os.messages.common import Party
from rospider_os.messages.guard import (
    Command,
    EndPermission,
    Event,
    GuardHello,
    LieDownAfter,
    Result,
    SetChime,
    Show,
    State,
    TryChime,
    WebHello,
    WebStop,
)
from rospider_os.settings.chimes import Notes
from rospider_os.settings.chimes import parse as notes_of
from rospider_os.transport import Lines, LineTooLong, Rate
from rospider_os.web.refused import Refused

SILENT = 2.0  # seconds without a line, while one should come every round: the guard hangs
AGAIN = 0.3  # seconds between two tries to reach it
STOP_EVERY = 0.05  # seconds between two Stops of the same speaker over HTTP: those that come meanwhile are joined
A_ROUND = 10  # messages of the shared connection; the guard disconnects a client that sends more than 20
ROUND = 1 / 30  # seconds

log = logging.getLogger(__name__)


async def its_turn(rate: Rate, seconds: float) -> None:
    """Returns when one more message fits. `seconds`: the stretch of time that the rate is for."""
    if not rate.ok():
        await asyncio.sleep(seconds)
        await its_turn(rate, seconds)


async def read(lines: Lines) -> bytes:
    """The next line. Raises Refused("guard_silent") when the guard has ended or hangs."""
    try:
        async with asyncio.timeout(SILENT):
            line = await lines.read()
    except (TimeoutError, LineTooLong):
        line = None
    if line is None:
        raise Refused("guard_silent")
    return line


async def connect(path: Path, hello: WebHello) -> tuple[Lines, GuardHello]:
    """Raises Refusal: guard_silent, or what the guard says, for example busy."""
    raw = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    raw.setblocking(False)
    loop = asyncio.get_running_loop()
    try:
        await loop.sock_connect(raw, str(path))
        # A guard without room says so and closes, perhaps before our hello. A stream that fails to send forgets what
        # has come, so it is made only now.
        with contextlib.suppress(ConnectionError):
            await loop.sock_sendall(raw, hello.to_line())
        lines = Lines(*await asyncio.open_unix_connection(sock=raw, limit=MAX_FROM_GUARD), MAX_FROM_GUARD)
    except OSError:
        raw.close()
        raise Refused("guard_silent") from None
    except BaseException:
        raw.close()
        raise
    try:
        answer = parse("web.sock.out", await read(lines))
        if isinstance(answer, Result) and answer.error:
            full = "Too many pages and programs are connected to the robot. Close one of them first."
            raise Refused(answer.error, answer.message or (full if answer.error == "busy" else ""))
        if not isinstance(answer, GuardHello):
            raise Refused("guard_silent")
    except BaseException:
        await lines.close()
        raise
    return lines, answer


class Shared:
    """The connection that speaks for nobody: it delivers the state, and carries Stop from HTTP."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lines: Lines | None = None
        self._ids = itertools.count(1)
        self._waiting: dict[int, asyncio.Future[Result]] = {}
        self._state: State | None = None
        self._rate = Rate(A_ROUND, ROUND)
        self._stops: dict[tuple[str, str], asyncio.Task[None]] = {}  # not sent yet, by speaker
        self._stopped: dict[tuple[str, str], float] = {}  # when a speaker's newest Stop was sent
        self.boot = ""
        self.joints: list[str] = []  # in the order of all lists with one value a joint
        self.cleared = 0  # how often a stop was, or may have been, cleared
        self.lie_down_after: float | None = None  # every guard hears it: its own file may be older
        self.chimes: dict[str, str] = {}  # the same for those that its file does not have, by situation
        self._telling: asyncio.Task[None] | None = None
        self.on_state: list[Callable[[State, str], None]] = []  # with the line as it came

    @property
    def state(self) -> State:
        """The newest one. Raises Refused when there is none, or it is old."""
        if self._state is None or clock.now() - self._state.now > SILENT:
            raise Refused("guard_silent")
        return self._state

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
            except (Refusal, ConnectionError) as error:
                if reached or self._state:
                    log.warning("No connection to the guard: %s", error)
                reached = False
            finally:
                self._lost()
            await asyncio.sleep(AGAIN)

    async def _talk(self) -> None:
        lines, hello = await connect(self._path, WebHello(t="hello", v=1))
        try:
            self._lines, self.boot, self.joints = lines, hello.boot, hello.joints
            self.cleared += 1  # perhaps while we were not connected
            log.info("Connected to the guard")
            self._telling = asyncio.create_task(self._tell_all())
            while True:
                self._take(await read(lines))
        finally:
            await lines.close()

    def _take(self, line: bytes) -> None:
        try:
            message = parse("web.sock.out", line)
        except Refusal as refusal:
            log.error("The guard sent a line that is no message: %s", refusal)
            return
        if isinstance(message, State):
            self._state = message
            text = line.decode()
            for listener in self.on_state:
                listener(message, text)
        elif isinstance(message, Result):
            waiting = self._waiting.pop(message.id, None) if message.id is not None else None
            if waiting and not waiting.done():
                waiting.set_result(message)
            elif not message.ok:
                log.warning("The guard refused: %s", message.error)
        elif isinstance(message, Event):
            self.cleared += message.what == "stop_cleared"

    def _lost(self) -> None:
        self._lines, self._state = None, None
        for waiting in self._waiting.values():
            if not waiting.done():
                waiting.set_exception(Refused("guard_silent"))
        self._waiting.clear()

    async def ask(self, command: type[Command], **fields: Any) -> Result:
        """Sends a command and waits for its result. Raises Refused."""
        await its_turn(self._rate, ROUND)
        if self._lines is None:
            raise Refused("guard_silent")
        number = next(self._ids)
        message = command.model_validate({"v": 1, "id": number} | fields)
        waiting = self._waiting[number] = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(SILENT):
                await self._lines.send(message.to_line())
                result = await waiting
        except (TimeoutError, ConnectionError):
            raise Refused("guard_silent") from None
        finally:
            self._waiting.pop(number, None)
        if not result.ok:
            raise Refused(result.error or "internal", result.message or "")
        return result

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
        await self.ask(WebStop, t="stop", by=by, reason=reason)

    async def show(self, text: str) -> None:
        await self.ask(Show, t="show", text=text)

    async def tell_lie_down_after(self) -> None:
        if self.lie_down_after is not None:
            try:
                await self.ask(LieDownAfter, t="lie_down_after", seconds=self.lie_down_after)
            except Refused as refused:  # there is none now; the next one hears it
                log.warning("The guard was not told when the robot lies down: %s", refused)

    async def tell_chimes(self) -> None:
        for name, chime in list(self.chimes.items()):
            try:
                await self.ask(SetChime, t="chime", name=name, notes=notes_of(chime))
            except Refused as refused:  # as above; and with `sounds = false` none is heard
                if refused.code != "not_supported":
                    log.warning("The guard was not told a chime: %s", refused)

    async def _tell_all(self) -> None:
        await self.tell_lie_down_after()
        await self.tell_chimes()

    async def try_chime(self, notes: Notes) -> None:
        await self.ask(TryChime, t="try_chime", notes=notes)

    async def end_permission(self) -> None:
        await self.ask(EndPermission, t="end_permission")


def number_of(text: str | bytes) -> int | None:
    """The `id` of a message that could not be read otherwise, so that its sender learns which one it was."""
    try:
        found: Any = json.loads(text)
        number = found.get("id")
    except (ValueError, AttributeError, RecursionError):
        return None
    return number if type(number) is int and 0 <= number < 2**53 else None
