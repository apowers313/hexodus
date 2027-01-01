"""The connection to the robot for calls that wait: a thread with an event loop, which receives and sends `keep`."""

import asyncio
import contextlib
import itertools
import json
import os
import sys
import threading
import time
import weakref
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from hexodus.codes import BUSY
from hexodus.errors import ConnectionLost, Refused, RobotError, from_answer
from hexodus.local import Local, run_dir
from hexodus.model import Event, event
from hexodus.wire import clock
from hexodus.wire.connection import Connection
from hexodus.wire.messages import MAX_TO_GUARD, Refusal

if TYPE_CHECKING:
    from hexodus import sensors
    from hexodus.remote import Web

KEEP = 0.1  # seconds between two `keep`
OPENING = 20.0  # seconds: no way needs longer to say that there is no robot


class Way(Protocol):
    """How to reach the robot: Local or Web."""

    @property
    def web(self) -> "Web": ...
    async def open(self, name: str) -> Connection: ...
    def about(self) -> tuple[dict[str, Any], str]: ...
    def sensor(self, name: str) -> AbstractContextManager["sensors.Connection"]: ...
    def stop(self, reason: str, seconds: float) -> None: ...
    def close(self) -> None: ...


def find_way(address: str | None, key: str | None, *, direct: bool = True) -> Way:
    """direct: without an address, to the robot's own sockets; else to its web server."""
    address = address or os.environ.get("HEXODUS_ADDRESS")
    if direct and not address:
        return Local(run_dir(), key)
    from hexodus.remote import Web, find_address, find_key  # only who needs them waits for httpx and websockets

    return Web(find_address(address), find_key(key))


def _program() -> str:
    """What the others see before control() gives a name."""
    name = Path(sys.argv[0]).name if sys.argv else ""
    return name[:40] if name.isprintable() and name else "Python"


def _boot() -> str:
    try:
        return clock.boot_id()
    except OSError:
        return "not known"  # not Linux, so not the robot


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


class Link:
    """One connection. Its one thread receives, and sends `keep` while there is a lease; never a movement."""

    def __init__(self, way: Way) -> None:
        self.way = way
        self.closed = False
        self.hello: dict[str, Any] = {}
        self.state: dict[str, Any] = {}  # the newest
        self.answered = float("-inf")  # the robot's clock at the last result
        self.lease: Lease | None = None
        self._seen = 0  # the newest round
        self._clock = clock.Offset()
        self._ended: Mapping[str, Any] | None = None  # why the connection is over
        self._failed: RobotError | None = None  # why there was none
        self._last_refusal: Mapping[str, Any] | None = None
        self._numbers = itertools.count(1)
        self._results: dict[int, dict[str, Any] | None] = {}
        self._events: weakref.WeakSet[Events] = weakref.WeakSet()
        self._changed = threading.Condition()
        self._loop = asyncio.new_event_loop()
        self._receiving = self._loop.create_task(self._receive())
        self._sending: set[asyncio.Task[None]] = set()
        self._thread = threading.Thread(target=self._run, name="hexodus", daemon=True)
        self._thread.start()
        try:
            if not self.wait(lambda: self._failed or (self.hello and self.state), OPENING):
                raise ConnectionLost("The robot accepted the connection but sends no state")
            if self._failed:
                raise self._failed
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        with self._changed:
            self.closed = True
            self._changed.notify_all()
        self._in_loop(self._receiving.cancel)
        self._thread.join(2)
        self.way.close()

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
            if result["error"] == "busy" and self.state["status"] in BUSY:
                result = {"message": BUSY[self.state["status"]], **result}
            raise from_answer(result)
        return result

    def _send(self, message: dict[str, object]) -> None:
        """When the connection has ended, nothing is sent; whoever waits for the answer learns why from `check`."""
        stop = message["t"] == "stop"
        if message["t"] not in ("stop", "release", "ask"):
            message["seen"] = self._seen
        line = json.dumps({"v": 1, **message}, allow_nan=False).encode() + b"\n"
        if len(line) > MAX_TO_GUARD:
            raise Refused("That is too much for one message.", "bad_message")
        self._in_loop(partial(self._start, line, stop))

    def _start(self, line: bytes, stop: bool) -> None:
        task = self._loop.create_task(self._pass_on(line, stop))
        self._sending.add(task)  # the loop itself keeps none
        task.add_done_callback(self._sending.discard)

    async def _pass_on(self, line: bytes, stop: bool) -> None:
        with contextlib.suppress(Refusal):  # it has ended
            await self._connection.pass_on(line, stop=stop)

    def _in_loop(self, call: Callable[[], object]) -> None:
        with contextlib.suppress(RuntimeError):  # the loop is closed, and with it the connection
            self._loop.call_soon_threadsafe(call)

    def _lose(self, text: str) -> None:
        """The first reason stays."""
        with self._changed:
            if self._ended is None:
                self._ended = {"error": "guard_silent", "message": text}
            self.end_lease(self._ended)
            self._changed.notify_all()
        self._in_loop(self._receiving.cancel)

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
            here = time.monotonic()
            return here if self.hello.get("boot") == _BOOT else self._clock.robot(here)  # the same computer

    # ------------------------------------------------------------ the thread

    def _run(self) -> None:
        async def wait() -> None:
            with contextlib.suppress(asyncio.CancelledError):
                await self._receiving

        with asyncio.Runner(loop_factory=lambda: self._loop) as runner:  # ends what is still being sent, too
            runner.run(wait())

    async def _receive(self) -> None:
        try:
            self._connection = connection = await self.way.open(_program())
        except RobotError as error:
            with self._changed:
                self._failed = error
                self._changed.notify_all()
            return
        keeping = asyncio.create_task(self._keep())
        try:
            self._lose(await self._read(connection))
        finally:
            keeping.cancel()
            await connection.close()

    async def _read(self, connection: Connection) -> str:
        """Until the connection ends. Says why it did."""
        line = connection.line
        try:
            while True:
                with self._changed:
                    self._take_in(json.loads(line))
                    self._changed.notify_all()
                line = await connection.read()
        except Refusal as silent:
            if isinstance(silent.__cause__, TimeoutError):
                return f"The robot sent nothing for {connection.silent:g} s"
        except Exception as error:  # nobody may wait for a thread that has died
            return f"The robot sent something this package does not understand: {error!r}"
        with self._changed:
            if self._last_refusal and self._ended is None:  # the robot's last line says why it closed
                self._ended = self._last_refusal
                if self._ended.get("reason") == "new_key":
                    self.end_lease({**self._ended, "error": "no_lease"})
        return "The robot closed the connection"

    async def _keep(self) -> None:
        while True:
            if lease := self.lease:
                self._send({"t": "keep", "lease": lease.name})
            await asyncio.sleep(KEEP)

    def _take_in(self, message: dict[str, Any]) -> None:
        kind = message["t"]
        if kind == "hello":
            self.hello = message
        self._clock.heard(message["now"], time.monotonic())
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


_BOOT = _boot()
# The last line before the robot closes a connection (section 12.3).
_FAREWELLS = {"not_signed_in", "busy", "guard_silent"}
