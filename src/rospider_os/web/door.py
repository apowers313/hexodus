"""The listening sockets, and who may stay when more connections come than there is room for (section 14).

A connection is accepted before anybody knows whose it is. So nobody is refused at the door. When it is full, the one
that matters least goes: first those that have not signed in, and of these one from the device with the most. Devices
with no more than a browser opens at once count alike, and then the oldest connection goes. So somebody with many
addresses, who uses each once, does not push out the owner, whose browser opens several and signs in at once.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
from asyncio.sslproto import SSLProtocol
from collections import Counter
from pathlib import Path
from typing import Any

import h11
from uvicorn.protocols.http.h11_impl import H11Protocol
from uvicorn.protocols.websockets.websockets_sansio_impl import WebSocketsSansIOProtocol

from rospider_os import clock
from rospider_os.messages.common import Speaker
from rospider_os.web.computer import network_of

MOST = 200  # open connections at all listeners together. systemd allows a program 1024 open files
STRANGERS = 120  # of these may be of somebody who has not signed in. Each can make this program hold half a MB
# Who has not signed in has rank 0. A page is never sent away, so that its Stop always arrives.
PAGE = 2
A_BROWSER = 6  # connections that a browser opens at once
RANKS: dict[Speaker, int] = {"assistant": 1, "program": 1, "page": PAGE}
TCP_NOTSENT_LOWAT = 25  # linux/tcp.h; Python has no name for it
UNWANTED = 64 * 1024  # bytes of a request that may follow its answer
UNSENT = 4096  # bytes that the kernel keeps back: more would be old before a slow viewer gets it
# With HTTPS every connection has buffers for what comes in, also before the handshake. asyncio makes them 256 KiB, for
# uploads. Here a request is small, and 200 connections of strangers must fit beside everything else (board.toml).
SSLProtocol.max_size = INCOMING = 16 * 1024  # bytes; one record of TLS


class Guest(socket.socket):
    """An accepted connection."""

    door: Door
    address = ""
    since = 0.0
    rank = 0
    leaving = False

    def close(self) -> None:
        self.door.guests.pop(self.fileno(), None)
        super().close()


class Door:
    def __init__(self) -> None:
        self.guests: dict[int, Guest] = {}  # by the number of the open file

    def welcome(self, guest: Guest) -> bool:
        """Makes room if there is none. False: everybody here matters more."""
        self.guests[guest.fileno()] = guest
        staying = [g for g in self.guests.values() if not g.leaving]
        if len(staying) <= MOST and sum(g.rank == 0 for g in staying) <= STRANGERS:
            return len(self.guests) < 2 * MOST  # those that leave need a moment to be gone
        many = Counter(g.address for g in staying if g.rank == 0)
        least = min(staying, key=lambda g: (g is guest, g.rank, -max(many[g.address], A_BROWSER), g.since))
        if least is guest or least.rank == PAGE:
            return False
        least.leaving = True
        with contextlib.suppress(OSError):  # it has gone already
            least.shutdown(socket.SHUT_RDWR)  # its reader then sees the end and closes it
        return True


class Listener(socket.socket):
    """asyncio calls accept until nobody waits. While somebody is leaving it gets one at a time."""

    door: Door
    _pause = False

    def accept(self) -> tuple[socket.socket, Any]:
        if self._pause:
            self._pause = False
            raise BlockingIOError
        accepted, address = super().accept()
        guest = Guest(fileno=accepted.detach())
        guest.door, guest.since = self.door, clock.now()
        guest.address = network_of(str(address[0])) if self.family != socket.AF_UNIX else ""
        if not self.door.welcome(guest):
            guest.close()
            raise BlockingIOError
        self._pause = any(one.leaving for one in self.door.guests.values())
        return guest, address


class Protocol(H11Protocol):
    """Lets the program say whose connection this is: `state.signed_in(kind)` of a request or WebSocket."""

    def __init__(self, door: Door, **more: Any) -> None:
        super().__init__(**more)
        self._door = door
        self._unwanted = 0

    def data_received(self, data: bytes) -> None:
        """Reads the rest of a body that nobody wanted, but not without end: that would hold up everybody else."""
        answered = self.conn.our_state is h11.DONE and self.conn.their_state is h11.SEND_BODY
        self._unwanted = self._unwanted + len(data) if answered else 0
        if self._unwanted > UNWANTED:
            self.transport.close()
        else:
            super().data_received(data)

    def connection_made(self, transport: asyncio.Transport) -> None:  # type: ignore[override]
        super().connection_made(transport)
        # Beside UNSENT nothing waits, so that the next state is chosen when this one has gone. With HTTPS a second
        # transport lies below the first, and asyncio has no public name for it.
        below: asyncio.Transport | None = getattr(getattr(transport, "_ssl_protocol", None), "_transport", None)
        for each in (transport, below):
            if each:
                each.set_write_buffer_limits(1)
        if below:
            transport.set_read_buffer_limits(INCOMING)  # type: ignore[attr-defined]
        guest = self._door.guests[transport.get_extra_info("socket").fileno()]

        def signed_in(kind: Speaker) -> None:
            guest.rank = max(guest.rank, RANKS[kind])

        self.app_state = self.app_state | {"signed_in": signed_in}

    def connection_lost(self, exc: Exception | None) -> None:
        super().connection_lost(exc)
        self._unset_keepalive_if_required()  # the library leaves it when the visitor was cut off, and it holds all this


class WebSocketProtocol(WebSocketsSansIOProtocol):
    def keepalive_timeout(self) -> None:
        """A client that does not answer has gone or stands still. The library waits until it has taken what is on its
        way to it, which may be never; so its connection ends here."""
        super().keepalive_timeout()
        self.transport.abort()


def local_listener(path: Path, door: Door) -> Listener:
    """Every account of the computer may connect, and still needs the key or the password."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    listener = Listener(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.door = door
    listener.bind(str(path))
    path.chmod(0o666)
    return listener


def network_listener(address: str, port: int, door: Door, interface: str = "") -> Listener:
    """`interface`: what comes in elsewhere does not reach it, whatever address it asks for."""
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    listener = Listener(family, socket.SOCK_STREAM)
    listener.door = door
    try:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if interface:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.encode())
        if family == socket.AF_INET6:
            listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        listener.setsockopt(socket.IPPROTO_TCP, TCP_NOTSENT_LOWAT, UNSENT)
        listener.bind((address, port))
    except OSError:
        listener.close()
        raise
    return listener
