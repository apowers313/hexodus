"""The listening ends: of a socket that carries lines (section 11.4) and of a sensor socket (section 11.6)."""

import asyncio
import os
import socket
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import NamedTuple

from rospider_os import clock
from rospider_os.messages import MAX_TO_GUARD, Refusal, parse
from rospider_os.messages.sensors import Form, Part, SensorError, SensorItem, SensorRequest
from rospider_os.transport.lines import Lines, LineTooLong

MAX_CONNECTIONS = 16
MAX_AGE = 1.0  # seconds: an older item is not handed out; the reader waits for the next one


class LineServer:
    """Listens on a path and closes each connection when `handle` returns."""

    def __init__(
        self,
        path: Path,
        handle: Callable[[Lines], Awaitable[None]],
        limit: int,
        *,
        mode: int = 0o660,
        refused: bytes = b"",  # for a connection beyond MAX_CONNECTIONS, before it is closed
    ) -> None:
        self._path, self._handle, self._limit = path, handle, limit
        self._mode, self._refused = mode, refused
        self._open: set[asyncio.Task[None]] = set()
        self._server: asyncio.Server | None = None

    async def start(self) -> None:
        listener = self._bind()
        self._server = await asyncio.start_unix_server(self._connected, sock=listener, limit=self._limit)

    def _bind(self) -> socket.socket:
        self._path.parent.mkdir(parents=True, exist_ok=True)  # on the robot the host has made it, for this account
        self._path.unlink(missing_ok=True)  # left over from a program that was killed
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old = os.umask(0o777 & ~self._mode)
        try:
            listener.bind(str(self._path))
        finally:
            os.umask(old)
        return listener

    async def _connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task
        self._open.add(task)
        lines = Lines(reader, writer, self._limit)
        try:
            if len(self._open) > MAX_CONNECTIONS:
                await lines.send(self._refused)
            else:
                await self._handle(lines)
        except (ConnectionError, asyncio.CancelledError):
            pass  # gone while we answered, or we end
        finally:
            self._open.discard(task)
            await lines.close()

    async def close(self) -> None:
        if self._server is None:
            return
        self._server.close()
        tasks = list(self._open)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self._server.wait_closed()
        self._remove()

    def _remove(self) -> None:
        self._path.unlink(missing_ok=True)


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
