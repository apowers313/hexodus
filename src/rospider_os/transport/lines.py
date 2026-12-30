"""Lines of JSON over Unix stream sockets (section 11.4)."""

import asyncio
import contextlib
import os
import select
import socket
import struct
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import NamedTuple, Self

from rospider_os.messages import MAX_FROM_GUARD

MAX_CONNECTIONS = 16


class LineTooLong(Exception):
    """The sender is broken or hostile: answer `bad_message` and close."""


class Peer(NamedTuple):
    """The account at the other end, told by the kernel (SO_PEERCRED)."""

    pid: int
    uid: int
    gid: int


class Lines:
    """One connection. A line longer than `limit` bytes raises LineTooLong."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, limit: int) -> None:
        self._reader, self._writer, self._limit = reader, writer, limit

    @classmethod
    async def connect(cls, path: Path, limit: int = MAX_FROM_GUARD) -> Self:
        """Raises OSError when nobody listens."""
        return cls(*await asyncio.open_unix_connection(path, limit=limit), limit)

    @property
    def peer(self) -> Peer:
        """Pid 0 and uid 0 never mean "not known": without an answer of the kernel this raises OSError."""
        sock: socket.socket = self._writer.get_extra_info("socket")
        return Peer(*struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)))

    async def read(self) -> bytes | None:
        """The next line without its end; None when the other side has closed. An unfinished last line is dropped."""
        try:
            line = await self._reader.readuntil(b"\n")
        except asyncio.LimitOverrunError:
            raise LineTooLong from None
        except (asyncio.IncompleteReadError, ConnectionError):
            return None
        if len(line) > self._limit:
            raise LineTooLong
        return line[:-1]

    async def read_bytes(self, count: int) -> bytes:
        """The bytes after a line. Raises asyncio.IncompleteReadError when the other side closes."""
        return await self._reader.readexactly(count)

    async def send(self, *parts: bytes) -> None:
        """Waits while the other side is slow. Raises ConnectionError when it has gone."""
        self._writer.writelines(parts)
        await self._writer.drain()

    def offer(self, line: bytes) -> bool:
        """For state: dropped, with False, while the other side has not read what was sent before."""
        if self._writer.transport.get_write_buffer_size() > 0 or self._writer.is_closing():
            return False
        self._writer.write(line)
        return True

    async def close(self) -> None:
        self._writer.close()
        with contextlib.suppress(ConnectionError):  # the other side was faster
            await self._writer.wait_closed()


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


class Rate:
    """At most `count` in any stretch of `seconds`."""

    def __init__(self, count: int, seconds: float) -> None:
        self._times = [float("-inf")] * count
        self._seconds, self._next = seconds, 0

    def ok(self, now: float | None = None) -> bool:
        """Counts one, and says whether it still fits."""
        now = time.monotonic() if now is None else now
        if now - self._times[self._next] < self._seconds:
            return False
        self._times[self._next] = now
        self._next = (self._next + 1) % len(self._times)
        return True


class BlockingLines:
    """For a program with one loop and no asyncio: the walking program."""

    def __init__(self, path: Path, limit: int = MAX_FROM_GUARD) -> None:
        self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._limit, self._rest = limit, b""
        try:
            self._socket.connect(str(path))
        except OSError:
            self._socket.close()
            raise

    def wait(self, seconds: float) -> list[bytes]:
        """All whole lines that are there, at least one; none after `seconds`. Raises ConnectionError at the end."""
        until = time.monotonic() + seconds
        while True:
            ready, _, _ = select.select([self._socket], [], [], max(0.0, until - time.monotonic()))
            if not ready:
                return []
            data = self._socket.recv(1 << 18)
            if not data:
                raise ConnectionResetError("The other side has closed")
            *lines, self._rest = (self._rest + data).split(b"\n")
            if len(self._rest) > self._limit or any(len(line) > self._limit for line in lines):
                raise LineTooLong
            if lines:
                return lines

    def send(self, line: bytes) -> None:
        self._socket.sendall(line)

    def close(self) -> None:
        self._socket.close()
