"""Lines of JSON over Unix stream sockets (section 11.4)."""

import asyncio
import contextlib
import select
import socket
import struct
import time
from pathlib import Path
from typing import Self

from hexodus.wire.messages.common import MAX_FROM_GUARD


class LineTooLong(Exception):
    """The sender is broken or hostile: answer `bad_message` and close."""


class Lines:
    """One connection. A line longer than `limit` bytes raises LineTooLong."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, limit: int) -> None:
        self._reader, self._writer, self._limit = reader, writer, limit

    @classmethod
    async def connect(cls, path: Path, limit: int = MAX_FROM_GUARD) -> Self:
        """Raises OSError when nobody listens."""
        return cls(*await asyncio.open_unix_connection(path, limit=limit), limit)

    @property
    def peer(self) -> int:
        """The number of the account at the other end."""
        end: socket.socket = self._writer.get_extra_info("socket")
        return struct.unpack("3i", end.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]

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


class Rate:
    """At most `count` in any stretch of `seconds`."""

    def __init__(self, count: int, seconds: float) -> None:
        self._times = [float("-inf")] * count
        self._seconds, self._next = seconds, 0
        self._first = asyncio.Lock()

    def ok(self, now: float | None = None) -> bool:
        """Counts one, and says whether it still fits."""
        now = time.monotonic() if now is None else now
        if now - self._times[self._next] < self._seconds:
            return False
        self._times[self._next] = now
        self._next = (self._next + 1) % len(self._times)
        return True

    async def turn(self) -> None:
        """Returns when one more fits, in the order of asking."""
        async with self._first:
            while True:
                if self.ok():
                    return
                await asyncio.sleep(self._seconds)


class BlockingLines:
    """For a program with one loop and no asyncio: the walking program."""

    def __init__(self, path: Path, limit: int = MAX_FROM_GUARD, connecting: float = 0) -> None:
        """connecting: seconds to wait for a place where too many wait already, then BlockingIOError. 0: without end."""
        self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        # Not settimeout: with it a socket of this kind does not wait for a place at all.
        seconds = struct.pack("ll", int(connecting), int(connecting % 1 * 1_000_000))
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, seconds)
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
