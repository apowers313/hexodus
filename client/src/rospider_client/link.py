"""The connection to the robot: address, key, certificate, HTTP, and the WebSocket `live` with its one thread."""

import contextlib
import ipaddress
import itertools
import json
import os
import ssl
import sys
import threading
import time
import weakref
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, ExitStack
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit

import httpx
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect, unix_connect
from websockets.sync.connection import Connection

from rospider_client.errors import ConnectionLost, NotSignedIn, Refused, RobotError, from_answer
from rospider_client.model import Event, event

LOCAL_SOCKET = "/run/rospider/web/api.sock"
API = "/api/v1/"
INTERFACE = "1"  # the major version this package speaks (section 15.3)
KEEP = 0.1  # seconds between two `keep`
SILENCE = 5.0  # seconds without any message: the robot sends 30 a second
OPENING = 10.0  # seconds
LARGEST = 64 * 1024 * 1024  # bytes in one message


class Address(NamedTuple):
    url: str
    socket: str | None  # a Unix socket: on the robot, or forwarded by SSH
    ssl: ssl.SSLContext | None


def find_address(given: str | None) -> Address:
    text = given or os.environ.get("ROSPIDER_ADDRESS") or LOCAL_SOCKET
    if text.startswith("/"):
        return Address("http://localhost", text, None)
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.path.strip("/"):
        raise ValueError(f"{text} is not an address like https://robot-7f3a.local:8443")
    url = f"{parts.scheme}://{parts.netloc}"
    if parts.scheme == "https":
        return Address(url, None, _trust())
    if not _this_computer(parts.hostname):
        raise ValueError("http is only for this computer, because it would show the key to others. Use https")
    return Address(url, None, None)


def _this_computer(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _trust() -> ssl.SSLContext:
    """Trusts the robot's certificate and nothing else."""
    file = Path(os.environ.get("ROSPIDER_CERTIFICATE") or Path.home() / ".config/rospider/certificate.pem")
    try:
        context = ssl.create_default_context(cafile=str(file))
    except (OSError, ssl.SSLError) as error:
        raise ConnectionLost(
            f"The robot's certificate cannot be read from {file}: {error}. Copy it from the robot over SSH, "
            "as the guide for the page says, or name the file in ROSPIDER_CERTIFICATE."
        ) from error
    # The key that signed it is gone, so the certificate itself is the anchor. Python 3.13 does this by itself.
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    return context


def find_key(given: str | None) -> str:
    if key := given or os.environ.get("ROSPIDER_KEY"):
        return key.strip()
    file = Path.home() / ".config/rospider/key"
    try:
        if file.stat().st_mode & 0o077:
            raise NotSignedIn(f"Others can read the key in {file}. Run: chmod 600 {file}")
        return file.read_text(encoding="utf-8").strip()
    except OSError:
        raise NotSignedIn(
            f"No program key. Make one on the robot's page, under Settings, and put it into {file}, "
            "into the variable ROSPIDER_KEY, or into Robot(key=...)."
        ) from None


def _program() -> str:
    """What the others see before control() gives a name."""
    name = Path(sys.argv[0]).name if sys.argv else ""
    return name[:40] if name.isprintable() and name else "Python"


def _boot() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    except OSError:
        return ""  # not Linux, so not the robot


class Lease:
    """Control, from the moment the robot gave it. `ended` holds the reason once it is over."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.ended: Mapping[str, Any] | None = None

    def check(self) -> None:
        if self.ended:
            raise from_answer(self.ended)


class Events:
    """Iterator over the events from the moment it was made. None is skipped."""

    def __init__(self, link: "Link") -> None:
        self._link = link
        self._waiting: list[Event] = []

    def add(self, new: Event) -> None:
        self._waiting.append(new)

    def __iter__(self) -> "Events":
        return self

    def __next__(self) -> Event:
        try:
            self._link.wait(lambda: self._waiting or self._link.closed)
        except RobotError:
            if not self._waiting:
                raise
        if not self._waiting:
            raise StopIteration  # close() was called
        return self._waiting.pop(0)


def _refusal(answer: httpx.Response) -> RobotError:
    try:
        return from_answer(answer.json()["error"])
    except (ValueError, KeyError, TypeError):
        return ConnectionLost(f"No answer of a robot, but HTTP {answer.status_code}")


class Link:
    """One `live` connection. Its one thread receives, and sends `keep` while there is a lease; never a movement."""

    def __init__(self, address: Address, key: str) -> None:
        self._address, self._headers = address, {"Authorization": f"Bearer {key}"}
        self._http = httpx.Client(
            base_url=address.url,
            headers=self._headers,
            transport=httpx.HTTPTransport(uds=address.socket, verify=address.ssl or True),
            timeout=OPENING,
            trust_env=False,  # the robot is near: no proxy, and no password from .netrc
        )
        self.closed = False
        self.hello: dict[str, Any] = {}
        self.state: dict[str, Any] = {}  # the newest
        self.answered = float("-inf")  # the robot's clock at the last result
        self.lease: Lease | None = None
        self._seen = 0  # the newest round
        self._offset: float | None = None  # this computer's clock minus the robot's
        self._offset_from = 0.0
        self._ended: Mapping[str, Any] | None = None  # why the connection is over
        self._last_refusal: Mapping[str, Any] | None = None
        self._numbers = itertools.count(1)
        self._results: dict[int, dict[str, Any] | None] = {}
        self._events: weakref.WeakSet[Events] = weakref.WeakSet()
        self._changed = threading.Condition()
        self._open = ExitStack()
        try:
            self._live = self._open.enter_context(self.connect("live"))
        except (OSError, WebSocketException) as error:
            self._http.close()
            self._open.close()
            raise ConnectionLost(f"No connection to the robot at {address.socket or address.url}: {error}") from error
        with contextlib.suppress(OSError, WebSocketException):  # closed already: the last line received says why
            self._live.send(json.dumps({"t": "hello", "v": 1, "name": _program(), "rate": 30}))
        self._thread = threading.Thread(target=self._receive, name="rospider_client", daemon=True)
        self._thread.start()
        try:
            if not self.wait(lambda: self.hello and self.state, OPENING):
                raise ConnectionLost("The robot accepted the connection but sends no state")
            interface = str(self.hello["interface"])
            if interface.split(".")[0] != INTERFACE:
                text = f"The robot speaks version {interface} of the interface, this package version {INTERFACE}. "
                raise Refused(text + "Install the rospider-client that fits the robot's release.", "not_supported")
        except BaseException:
            self.close()
            raise

    # ------------------------------------------------------------ connections

    def connect(self, path: str) -> AbstractContextManager[Connection]:
        """A WebSocket. It connects when this is called or entered; the version of websockets decides."""
        if self._address.socket:
            return unix_connect(
                self._address.socket,
                f"ws://localhost{API}{path}",
                additional_headers=self._headers,
                compression=None,
                open_timeout=OPENING,
                close_timeout=1,
                max_size=LARGEST,
            )
        return connect(
            f"ws{self._address.url[4:]}{API}{path}",
            ssl=self._address.ssl,
            proxy=None,
            additional_headers=self._headers,
            compression=None,  # pictures are compressed already, and the rest is small
            open_timeout=OPENING,
            close_timeout=1,
            max_size=LARGEST,
        )

    def http(self, method: str, path: str, body: object = None, timeout: float = OPENING) -> httpx.Response:
        try:
            answer = self._http.request(method, API + path, json=body, timeout=timeout)
        except httpx.HTTPError as error:
            raise ConnectionLost(f"The robot does not answer: {error}") from error
        if answer.is_success:
            return answer
        raise _refusal(answer)

    def download(self, path: str, to: str) -> None:
        """Into a file, piece by piece."""
        try:
            with self._http.stream("GET", API + path, timeout=OPENING) as answer:
                if answer.is_success:
                    with Path(to).open("wb") as file:
                        for piece in answer.iter_bytes():
                            file.write(piece)
                    return
                answer.read()
        except httpx.HTTPError as error:
            raise ConnectionLost(f"The robot does not answer: {error}") from error
        raise _refusal(answer)

    def close(self) -> None:
        with self._changed:
            self.closed = True
            self._changed.notify_all()
        self._open.close()
        self._http.close()
        if threading.current_thread() is not self._thread:
            self._thread.join(2)

    # ------------------------------------------------------------ asking

    def wait(self, done: Callable[[], object], seconds: float | None = None, lease: Lease | None = None) -> bool:
        """Until `done` or the time is over; says which. Raises when connection or control ends first."""
        until = None if seconds is None else time.monotonic() + seconds
        with self._changed:
            while True:
                if lease:
                    lease.check()  # before `done`: a robot that was stopped also comes to rest
                # A state can overtake the event that says why control ended. That reason is worth waiting for.
                if not (lease and self._holder() != self.hello["client"]) and done():
                    return True
                self.check()
                rest = None if until is None else until - time.monotonic()
                if rest is not None and rest <= 0:
                    return False
                self._changed.wait(rest)

    def _holder(self) -> int | None:
        """The number of the client in control, by the newest state."""
        return self.state.get("holder", {}).get("client")

    def check(self) -> None:
        """Raises when the connection is over."""
        if self.closed:
            raise ConnectionLost("This Robot is closed. Make a new one")
        if self._ended:
            raise from_answer(self._ended)

    def request(self, message: Mapping[str, object], timeout: float, lease: Lease | None = None) -> dict[str, Any]:
        """Sends a command and returns its result. Without one in time the connection counts as lost."""
        if lease:
            lease.check()
            message = {**message, "lease": lease.name}
        number = next(self._numbers)
        self._results[number] = None
        try:
            self._send({**message, "id": number})
            if not self.wait(lambda: self._results[number], timeout, lease):
                self._lose(f"No answer within {timeout:g} s. The robot may still be moving")
                raise from_answer(self._ended or {})
            result = self._results[number] or {}
        finally:
            del self._results[number]
        if not result["ok"]:
            raise from_answer(result)
        return result

    def _send(self, message: dict[str, object]) -> None:
        if message["t"] not in ("stop", "release", "ask"):
            message["seen"] = self._seen
        text = json.dumps({"v": 1, **message}, allow_nan=False)
        try:
            self._live.send(text)
        except (OSError, WebSocketException) as error:
            # The robot's last line, which says why it closed, may not be taken in yet. The thread takes it in and ends.
            if threading.current_thread() is self._thread:
                return
            with self._changed:
                if not self._changed.wait_for(lambda: self._ended is not None, 1):
                    self._lose(f"The connection to the robot ended: {error}")

    def _lose(self, text: str) -> None:
        """The first reason stays."""
        with self._changed:
            if self._ended is None:
                self._ended = {"error": "guard_silent", "message": text}
            self.end_lease(self._ended)
            self._changed.notify_all()
        if not self.closed:
            # Closes the line itself, without a farewell that a dead network would hold up.
            with contextlib.suppress(OSError):
                self._live.socket.shutdown(2)

    def give_back(self) -> None:
        """Ends control that nobody can use, because the call that asked for it was interrupted."""
        with self._changed:  # what the thread is taking in is finished first
            if lease := self.lease:
                self._send({"t": "release", "lease": lease.name})
                self.end_lease({"error": "no_lease", "reason": "released", "message": "Control was given back."})

    def end_lease(self, why: Mapping[str, Any]) -> None:
        with self._changed:
            if self.lease:
                self.lease.ended, self.lease = why, None

    # ------------------------------------------------------------ clock

    def now(self) -> float:
        """The robot's clock."""
        with self._changed:
            return time.monotonic() - (self._offset or 0.0)

    def _set_clock(self, robot: float) -> None:
        """The smallest difference seen belongs to the fastest message (section 11.4)."""
        here = time.monotonic()
        if self.hello.get("boot") == _BOOT:
            self._offset = 0.0  # the same computer
            return
        # Two clocks drift apart, by up to 100 millionths. So an old smallest difference slowly gives way.
        aged = float("inf") if self._offset is None else self._offset + (here - self._offset_from) * 1e-4
        self._offset, self._offset_from = min(here - robot, aged), here

    # ------------------------------------------------------------ the thread

    def _receive(self) -> None:
        text = "The robot closed the connection"
        try:
            keep_at = heard = 0.0
            while True:
                now = time.monotonic()
                heard = heard or now
                lease = self.lease
                if lease and now >= keep_at:
                    keep_at = now + KEEP
                    self._send({"t": "keep", "lease": lease.name})
                try:
                    line = self._live.recv(timeout=KEEP)
                except TimeoutError:
                    if time.monotonic() - heard > SILENCE:
                        text = f"The robot sent nothing for {SILENCE:g} s"
                        break
                    continue
                heard = time.monotonic()
                with self._changed:
                    self._take_in(json.loads(line))
                    self._changed.notify_all()
        except (OSError, WebSocketException):
            pass
        except Exception as error:  # nobody may wait for a thread that has died
            text = f"The robot sent something this package does not understand: {error!r}"
        with self._changed:
            if self._last_refusal and self._ended is None:  # the robot's last line says why it closed
                self._ended = self._last_refusal
                if self._ended.get("reason") == "new_key":
                    self.end_lease({**self._ended, "error": "no_lease"})
        self._lose(text)

    def _take_in(self, message: dict[str, Any]) -> None:
        kind = message["t"]
        if kind == "hello":
            self.hello = message
        self._set_clock(message["now"])
        self._seen = max(self._seen, message.get("round", 0))
        if kind == "state":
            self.state = message
        elif kind == "event":
            self._take_event(message)
        elif kind == "result":
            if message.get("id") in self._results:
                self._results[message["id"]] = message
                self.answered = message["now"]
                if lease := message.get("lease"):
                    self.lease = Lease(lease)
            elif lease := message.get("lease"):  # whoever asked was interrupted
                self._send({"t": "release", "lease": lease})
            elif not message["ok"]:
                self._last_refusal = message if message["error"] in _FAREWELLS else None

    def _take_event(self, message: dict[str, Any]) -> None:
        what, mine = message["what"], message.get("client") == self.hello["client"]
        if what == "control_given" and mine:
            self.lease = Lease(message["lease"])
        elif what == "stopped":
            self.end_lease({**message, "error": "stopped"})
        elif what == "control_ended" and mine:
            stopped = message.get("reason") == "stopped"
            self.end_lease({**message, "error": "stopped" if stopped else "no_lease"})
        new = event(message)
        for reader in self._events:
            reader.add(new)

    def events(self) -> Events:
        reader = Events(self)
        with self._changed:
            self._events.add(reader)
        return reader


_BOOT = _boot() or "not known"
# The last line before the robot closes a connection (section 12.3).
_FAREWELLS = {"not_signed_in", "busy", "guard_silent"}
