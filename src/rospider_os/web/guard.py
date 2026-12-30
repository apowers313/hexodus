"""The connections to the guard: the shared one with the state for all viewers, and one for each `live` (11.4)."""

import asyncio
import itertools
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from rospider_os import clock
from rospider_os.messages import Refusal, parse
from rospider_os.messages.common import Party
from rospider_os.messages.guard import Command, EndPermission, GuardHello, Result, Show, State, WebHello, WebStop
from rospider_os.transport import Lines, LineTooLong
from rospider_os.web.refused import Refused

SILENT = 2.0  # seconds without a line, while one should come every round: the guard hangs
AGAIN = 0.3  # seconds between two tries to reach it

log = logging.getLogger(__name__)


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
    try:
        lines = await Lines.connect(path)
    except OSError:
        raise Refused("guard_silent") from None
    try:
        await lines.send(hello.to_line())
        answer = parse("web.sock.out", await read(lines))
        if isinstance(answer, Result) and answer.error:
            raise Refused(answer.error, answer.message or "")
        if not isinstance(answer, GuardHello):
            raise Refused("guard_silent")
    except BaseException as error:
        await lines.close()
        if isinstance(error, ConnectionError):
            raise Refused("guard_silent") from None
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
        self.boot = ""
        self.offsets: dict[str, int | None] = {}  # stored in the servos, by joint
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
            self._lines, self.boot = lines, hello.boot
            self.offsets = dict(zip(hello.joints, hello.offsets, strict=False))
            log.info("Connected to the guard")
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
        elif offsets := getattr(message, "offsets", None):
            self.offsets = dict(zip(self.offsets, offsets, strict=False))

    def _lost(self) -> None:
        self._lines, self._state = None, None
        for waiting in self._waiting.values():
            if not waiting.done():
                waiting.set_exception(Refused("guard_silent"))
        self._waiting.clear()

    async def ask(self, command: type[Command], **fields: Any) -> Result:
        """Sends a command and waits for its result. Raises Refused."""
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
        """Returns when the stop is latched."""
        await self.ask(WebStop, t="stop", by=by, reason=reason)

    async def show(self, text: str) -> None:
        await self.ask(Show, t="show", text=text)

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
