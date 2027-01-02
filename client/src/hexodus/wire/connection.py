"""One connection to the safety program: hello, commands with their answers, messages in turn, silence noticed."""

import asyncio
import contextlib
import itertools
import logging
import socket
import time
from pathlib import Path
from typing import Protocol, Self

from hexodus.wire.lines import Lines, LineTooLong, Rate
from hexodus.wire.messages import MAX_FROM_GUARD, Refusal, parse
from hexodus.wire.messages.guard import Command, Event, GuardHello, Hello, Result, RoundOnly, State, Stop, WebHello

SILENT = 2.0  # seconds without a line, while one should come every round: the safety program hangs
LOOK = 0.1  # seconds for what has come already, when that time is over
ANSWER_WITHIN = 10.0  # seconds. `arm` waits for all joints, `take` until the robot has settled
# The safety program disconnects a client that sends more than 20 messages in a round. So they wait their turn here.
# A Stop does not wait for the others and has a number of its own.
A_ROUND = 7
STOPS_A_ROUND = 3
FULL = "Too many pages and programs are connected to the robot. Close one of them first."

log = logging.getLogger(__name__)


class Way(Protocol):
    """What carries the lines: Lines, or a WebSocket of the web server."""

    async def read(self) -> bytes | None: ...
    async def send(self, *parts: bytes) -> None: ...
    def offer(self, line: bytes) -> bool: ...
    async def close(self) -> None: ...


class Connection:
    """Whoever has one reads it all the time, with `hear` or `read`: only then do answers arrive.

    When the safety program ends, hangs or cannot be reached, everything here raises Refusal("guard_silent").
    """

    def __init__(self, lines: Way, line: bytes, hello: GuardHello, silent: float | None = None) -> None:
        self._lines, self.silent = lines, silent or SILENT
        self.hello = hello
        self.line = line  # the newest, as it came
        self.state: State | None = None  # the newest that `hear` gave
        self._rate, self._stops = Rate(A_ROUND, hello.round_seconds), Rate(STOPS_A_ROUND, hello.round_seconds)
        self._numbers = itertools.count(1)
        self._waiting: dict[int, asyncio.Future[Result]] = {}
        self._ended = self._strange = False
        self._understood = time.monotonic()

    @classmethod
    async def open(cls, path: Path, hello: Hello | WebHello) -> Self:
        """Raises Refusal: guard_silent, with its OSError as the cause, or what the safety program says, as busy."""
        raw = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        raw.setblocking(False)
        loop = asyncio.get_running_loop()
        try:
            await loop.sock_connect(raw, str(path))
            # Without room the other side says so and closes, perhaps before our hello. A stream that fails to send
            # forgets what has come, so it is made only now.
            with contextlib.suppress(ConnectionError):
                await loop.sock_sendall(raw, hello.to_line())
            lines = Lines(*await asyncio.open_unix_connection(sock=raw, limit=MAX_FROM_GUARD), MAX_FROM_GUARD)
        except OSError as error:
            raw.close()
            raise Refusal("guard_silent") from error
        except BaseException:
            raw.close()
            raise
        return await cls.greeted(lines, "ros.sock.out")

    @classmethod
    async def greeted(cls, lines: Way, channel: str, silent: float | None = None) -> Self:
        """When hello has been sent. Raises Refusal as `open` does."""
        try:
            line = await _next(lines, silent or SILENT)
            answer = parse(channel, line)
            if isinstance(answer, Result) and answer.error:
                raise Refusal(answer.error, answer.message or (FULL if answer.error == "busy" else ""))
            if not isinstance(answer, GuardHello):
                raise Refusal("guard_silent")
        except BaseException:
            await lines.close()
            raise
        return cls(lines, line, answer, silent)

    # ------------------------------------------------------------ hearing

    async def read(self) -> bytes:
        """The next line as it came, for whoever passes it on. Answers to `ask` are then not looked for."""
        try:
            self.line = await _next(self._lines, self.silent)
        except Refusal:
            self._end()
            raise
        return self.line

    async def hear(self) -> GuardHello | RoundOnly | State | Event | Result:
        """The next message but for the answers that somebody waits for: those go there."""
        while True:
            try:
                message = parse("ros.sock.out", await self.read())
            except Refusal as refusal:
                if self._ended:
                    raise
                if time.monotonic() - self._understood > self.silent:  # of use to nobody, though it is not silent
                    self._end()
                    raise Refusal("guard_silent", "What it sends is not understood") from refusal
                if not self._strange:  # said once: of a later version they would come every round
                    log.warning("The safety program sent a line that is not understood: %s", refusal)
                self._strange = True
                continue
            self._understood = time.monotonic()
            if isinstance(message, State):
                self.state = message
            elif isinstance(message, Result) and message.id is not None and message.id in self._waiting:
                waiting = self._waiting.pop(message.id)
                if not waiting.done():
                    waiting.set_result(message)
                continue
            return message

    def _end(self) -> None:
        self._ended = True
        for waiting in self._waiting.values():
            if not waiting.done():
                waiting.set_exception(Refusal("guard_silent"))
                waiting.exception()  # seen, also when nobody waits any more
        self._waiting.clear()

    # ------------------------------------------------------------ sending

    def next_id(self) -> int:
        return next(self._numbers)

    async def turn(self) -> None:
        """Returns when one more message fits into this round."""
        await self._rate.turn()

    async def pass_on(self, line: bytes, *, stop: bool = False) -> None:
        """Sends a line when it is its turn. stop: ahead of all that wait."""
        await (self._stops if stop else self._rate).turn()
        if self._ended:
            raise Refusal("guard_silent")
        try:
            await self._lines.send(line)
        except ConnectionError:
            raise Refusal("guard_silent") from None

    async def send(self, command: Command) -> None:
        """Without waiting for an answer."""
        await self.pass_on(command.to_line(), stop=isinstance(command, Stop))

    def offer(self, command: Command) -> bool:
        """At once or not at all: a wish that waited would be old. For whoever sends one for each state, so it is not
        counted. False: it was not sent."""
        return not self._ended and self._lines.offer(command.to_line())

    async def order(self, command: Command) -> asyncio.Future[Result]:
        """Sends it under a number of its own. What comes back is done when the answer is there."""
        number = self.next_id()
        waiting = self._waiting[number] = asyncio.get_running_loop().create_future()
        try:
            await self.send(command.model_copy(update={"id": number}))
        except BaseException:
            self._waiting.pop(number, None)
            raise
        return waiting

    async def ask(self, command: Command, seconds: float = ANSWER_WITHIN) -> Result:
        """The answer, also when it is a refusal. To wait for its turn does not count as silence."""
        waiting = await self.order(command)
        for limit in (seconds, LOOK):  # once more: the answer may have come while this program was held up
            if (await asyncio.wait([waiting], timeout=limit))[0]:
                return waiting.result()
        raise Refusal("guard_silent")

    async def close(self) -> None:
        self._end()
        await self._lines.close()


async def _next(lines: Way, silent: float) -> bytes:
    """A program that stood still itself, for longer than `silent`, first reads what came meanwhile."""
    loop = asyncio.get_running_loop()
    due = loop.time() + silent
    try:
        try:
            async with asyncio.timeout_at(due):
                line = await lines.read()
        except TimeoutError:  # the later this is noticed, the longer it stood still
            async with asyncio.timeout(min(loop.time() - due, silent) + LOOK):
                line = await lines.read()
    except (TimeoutError, LineTooLong) as error:
        raise Refusal("guard_silent") from error
    if line is None:
        raise Refusal("guard_silent")
    return line
