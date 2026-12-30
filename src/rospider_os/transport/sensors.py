"""Both ends of a sensor socket (section 11.6)."""

import asyncio
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import NamedTuple, Self

from rospider_os import clock
from rospider_os.messages import MAX_TO_GUARD, Refusal, parse
from rospider_os.messages.sensors import Form, Part, SensorAnswer, SensorError, SensorItem, SensorRequest
from rospider_os.transport.lines import Lines, LineServer, LineTooLong

MAX_AGE = 1.0  # seconds: an older item is not handed out; the reader waits for the next one
ANSWER = 3.0  # seconds beyond the time that a request may wait: a program that has not answered by then hangs


class _Item[T](NamedTuple):
    number: int
    taken: float
    value: T


class SensorServer[T]:
    """Hands out the newest item to every reader that asks.

    kinds:  what may be asked for, for example {"color": ("raw", "jpeg")}
    render: makes one part and its bytes from an item; called once for each item, kind and form.
    """

    # ponytail: render runs in the loop. Move it to a thread when one part takes more than a few milliseconds.

    def __init__(
        self,
        path: Path,
        frame: str,
        kinds: Mapping[str, tuple[Form, ...]],
        render: Callable[[T, str, Form], tuple[Part, bytes]],
    ) -> None:
        self._frame, self._kinds, self._render = frame, kinds, render
        self._newest: _Item[T] | None = None
        self._number = 0
        self._cache: dict[tuple[str, Form], tuple[Part, bytes]] = {}
        self._error: tuple[str, str] | None = None
        self._changed = asyncio.Event()
        self._server = LineServer(path, self._handle, MAX_TO_GUARD, refused=_error("busy"))
        self.last_request = float("-inf")  # on the robot's clock: a sensor may rest while nobody asks

    async def start(self) -> None:
        await self._server.start()

    def publish(self, value: T, taken: float) -> None:
        """A new item, taken at that time of the robot's clock. Ends an error."""
        self._number += 1
        self._newest, self._error = _Item(self._number, taken, value), None
        self._cache.clear()
        self._wake()

    def fail(self, code: str, text: str = "") -> None:
        """Until the next item every request is answered with this code of errors.ERRORS."""
        self._error, self._newest = (code, text), None
        self._wake()

    async def close(self) -> None:
        await self._server.close()

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    async def _handle(self, lines: Lines) -> None:
        with_lens: set[str] = set()
        while True:
            try:
                line = await lines.read()
            except LineTooLong:
                await lines.send(_error("bad_message", "the line is too long"))
                return
            if line is None:
                return
            try:
                await self._answer(lines, parse("sensors.in", line), with_lens)
            except Refusal as refusal:
                await lines.send(_error(refusal.code, refusal.text))

    async def _answer(self, lines: Lines, request: SensorRequest, with_lens: set[str]) -> None:
        self.last_request = clock.now()
        for kind, form in request.want.items():
            if form not in self._kinds.get(kind, ()):
                raise Refusal("not_supported", f"This program does not offer {kind} as {form} here.")
        item = await self._wait_for(request)
        parts: list[Part] = []
        data: list[bytes] = []
        for kind, form in request.want.items():
            if (kind, form) not in self._cache:
                self._cache[kind, form] = self._render(item.value, kind, form)
            part, content = self._cache[kind, form]
            parts.append(part.model_copy(update={"lens": None}) if kind in with_lens else part)
            data.append(content)
        with_lens.update(request.want)
        answer = SensorItem(number=item.number, now=clock.now(), taken=item.taken, frame=self._frame, parts=parts)
        await lines.send(answer.to_line(), *data)

    async def _wait_for(self, request: SensorRequest) -> _Item[T]:
        after = request.after
        if after is not None and after > self._number:
            after = None  # the number is from before a restart of this program
        until = clock.now() + request.wait_ms / 1000
        while True:
            changed = self._changed
            if self._error:
                raise Refusal(*self._error)
            item = self._newest
            if (
                item
                and clock.now() - item.taken <= MAX_AGE
                and (after is None or item.number > after)
                and (request.taken_after is None or item.taken > request.taken_after)
            ):
                return item
            try:
                async with asyncio.timeout(until - clock.now()):
                    await changed.wait()
            except TimeoutError:
                raise Refusal("no_data") from None


def _error(code: str, text: str = "") -> bytes:
    return SensorError(now=clock.now(), error=code, message=text or None).to_line()


class Answer(NamedTuple):
    line: bytes  # as it came, for a reader that passes it on
    item: SensorItem
    data: list[bytes]  # one for each of item.parts


class SensorReader:
    """One connection to a sensor socket; one request at a time."""

    def __init__(self, lines: Lines) -> None:
        self._lines = lines

    @classmethod
    async def connect(cls, path: Path) -> Self:
        """Raises OSError when the sensor program does not run."""
        return cls(await Lines.connect(path))

    async def ask(self, request: SensorRequest) -> Answer:
        """Raises Refusal with the sensor's code, and ConnectionError when the program ends, hangs or sends something
        that is no answer. Then this connection is of no use any more."""
        try:
            async with asyncio.timeout(request.wait_ms / 1000 + ANSWER):
                return await self._ask(request)
        except ConnectionError:
            raise
        except (OSError, LineTooLong, asyncio.IncompleteReadError) as error:  # TimeoutError is an OSError
            raise ConnectionResetError(f"The sensor program gives no answer: {error!r}") from None

    async def _ask(self, request: SensorRequest) -> Answer:
        await self._lines.send(request.to_line())
        line = await self._lines.read()
        if line is None:
            raise ConnectionResetError("The sensor program has ended")
        try:
            answer: SensorAnswer = parse("sensors.out", line)
        except Refusal as refusal:
            raise ConnectionResetError(f"The sensor program sent a line that is no answer: {refusal.text}") from None
        if isinstance(answer, SensorError):
            raise Refusal(answer.error, answer.message or "")
        if [(part.kind, part.as_) for part in answer.parts] != list(request.want.items()):
            raise ConnectionResetError("The sensor program sent something that was not asked for")
        return Answer(line, answer, [await self._lines.read_bytes(part.bytes) for part in answer.parts])

    async def close(self) -> None:
        await self._lines.close()
