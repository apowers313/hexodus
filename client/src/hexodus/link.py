"""The connection to the robot under aio.Robot: reads, asks, keeps control, and sends what a waiting call wants."""

import asyncio
import contextlib
import itertools
import json
import os
import sys
import time
import weakref
from collections.abc import Callable, Coroutine, Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from hexodus.codes import BUSY
from hexodus.errors import ConnectionLost, Refused, RobotError, from_answer
from hexodus.local import Local, run_dir
from hexodus.model import Event, event
from hexodus.moving import Driver
from hexodus.wire import clock
from hexodus.wire.connection import Connection
from hexodus.wire.messages import MAX_TO_GUARD, Refusal
from hexodus.wire.messages.guard import FRESH_SECONDS, ControlEnd, Holder, Result, State, Walked, Wish

if TYPE_CHECKING:
    from hexodus import sensors
    from hexodus.remote import Web

KEEP = 0.1  # seconds between two `keep`
# Seconds for the answer to a wish. Twice the time after which the safety program counts a wish as too old: it then ends
# control and says so, and that news has to arrive first.
ANSWER = 2 * FRESH_SECONDS
OPENING = 20.0  # seconds: no way needs longer to say that there is no robot
CLOSED = "This Robot is closed. Make a new one"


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


def _typed(message: dict[str, Any]) -> State:
    """For the Driver. Without a check: what a later robot says in a new way must not end a movement."""
    kinds = {"holder": Holder, "last_end": ControlEnd, "walked": Walked}  # the parts into which the Driver looks
    parts: dict[str, Any] = {
        name: kind.model_construct(**message[name]) for name, kind in kinds.items() if name in message
    }
    return State.model_construct(**(message | parts))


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

    def __aiter__(self) -> "Events":
        return self

    async def __anext__(self) -> Event:
        try:
            await self._link.wait(lambda: self._waiting or self._link.closed)
        except RobotError:
            if not self._waiting:
                raise
        if not self._waiting:
            raise StopAsyncIteration  # close() was called
        return self._waiting.pop(0)


class Link:
    """One connection, in the event loop that opened it. One task reads it.

    While there is a lease, each state is answered: with what the Driver of a waiting call says, else with `keep`.
    So no movement goes out unless a call waits for it."""

    def __init__(self, way: Way) -> None:
        self.way = way
        self.closed = False
        self.hello: dict[str, Any] = {}
        self.state: dict[str, Any] = {}  # the newest
        self.answered = float("-inf")  # the robot's clock at the last result
        self.lease: Lease | None = None
        self.driver: Driver | None = None  # of the call that waits for a movement
        self._kept = float("-inf")
        self._seen = 0  # the newest round
        self._clock = clock.Offset()
        self._asked: dict[int, float] = {}  # wishes without an answer: the robot's time when each was sent
        self._ended: Mapping[str, Any] | None = None  # why the connection is over
        self._last_refusal: Mapping[str, Any] | None = None
        self._numbers = itertools.count(1)
        self._results: dict[int, dict[str, Any] | None] = {}
        self._events: weakref.WeakSet[Events] = weakref.WeakSet()
        self._changed = asyncio.Event()
        self._connection: Connection | None = None
        self._tasks: set[asyncio.Task[None]] = set()  # the loop itself keeps none
        self._reading: asyncio.Task[None] | None = None

    async def open(self) -> None:
        """Raises RobotError. Then, too, somebody has to close it."""
        self._connection = connection = await self.way.open(_program())
        self._reading = self._start(self._receive(connection))
        if not await self.wait(lambda: self.hello and self.state, OPENING):
            raise ConnectionLost("The robot accepted the connection but sends no state")

    async def close(self) -> None:
        self.closed = True
        self._tell()
        if self._reading:
            self._reading.cancel()
            await asyncio.wait([self._reading])
        self.way.close()

    def _start(self, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _tell(self) -> None:
        """Everybody who waits looks again."""
        self._changed.set()
        self._changed = asyncio.Event()

    # ------------------------------------------------------------ asking

    async def wait(self, done: Callable[[], object], seconds: float | None = None, lease: Lease | None = None) -> bool:
        """Until `done` or the time is over; says which. Raises when connection or control ends first."""
        try:
            async with asyncio.timeout(seconds):
                while not self._is(done, lease):
                    await self._changed.wait()
        except TimeoutError:
            return self._is(done, lease)
        return True

    def _is(self, done: Callable[[], object], lease: Lease | None) -> bool:
        if lease:
            lease.check()  # before `done`: a robot that was stopped also comes to rest
        # A state can overtake the event that says why control ended. That reason is worth waiting for.
        if not (lease and self._holder() != self.hello["client"]) and done():
            return True
        self.check()
        return False

    def _holder(self) -> int | None:
        """The number of the client in control, by the newest state."""
        return self.state.get("holder", {}).get("client")

    def check(self) -> None:
        """Raises when the connection is over."""
        if self.closed:
            raise ConnectionLost(CLOSED)
        if self._ended:
            raise from_answer(self._ended)

    async def request(
        self, message: Mapping[str, object], seconds: float, lease: Lease | None = None
    ) -> dict[str, Any]:
        """Sends a command and returns its result. Without one in time the connection counts as lost."""
        if lease:
            lease.check()
            message = {**message, "lease": lease.name}
        number = next(self._numbers)
        self._results[number] = None
        try:
            self._send({**message, "id": number})
            if not await self.wait(lambda: self._results[number], seconds, lease):
                self._silent(seconds)
                self.check()
            result = self._results[number] or {}
        finally:
            del self._results[number]
        if not result["ok"]:
            raise self.refusal(result)
        return result

    def refusal(self, result: Mapping[str, Any]) -> RobotError:
        if result["error"] == "busy" and self.state["status"] in BUSY:
            result = {"message": BUSY[self.state["status"]], **result}
        return from_answer(result)

    def _send(self, message: dict[str, object]) -> None:
        """When the connection has ended, nothing is sent; whoever waits for the answer learns why from `check`."""
        stop = message["t"] == "stop"
        if message["t"] not in ("stop", "release", "ask"):
            message["seen"] = self._seen
        line = json.dumps({"v": 1, **message}, allow_nan=False).encode() + b"\n"
        if len(line) > MAX_TO_GUARD:
            raise Refused("That is too much for one message.", "bad_message")
        self._start(self._pass_on(line, stop))

    async def _pass_on(self, line: bytes, stop: bool = False) -> None:
        with contextlib.suppress(Refusal):  # it has ended
            if self._connection:
                await self._connection.pass_on(line, stop=stop)

    def _silent(self, seconds: float) -> None:
        self._lose(f"No answer within {seconds:g} s. The robot may still be moving")
        if self._reading:
            self._reading.cancel()

    def _lose(self, text: str) -> None:
        """The first reason stays."""
        if self._ended is None:
            self._ended = {"error": "guard_silent", "message": text}
        self.end_lease(self._ended)
        self._tell()

    def give_back(self) -> None:
        """Ends control that nobody can use, because the call that asked for it was interrupted."""
        if lease := self.lease:
            self._send({"t": "release", "lease": lease.name})
            self.end_lease({"error": "no_lease", "reason": "released", "message": "Control was given back."})

    def end_lease(self, why: Mapping[str, Any]) -> None:
        if self.lease:
            self.lease.ended, self.lease = why, None

    # ------------------------------------------------------------ clock

    def now(self) -> float:
        """The robot's clock; from any thread."""
        here = time.monotonic()
        return here if self.hello.get("boot") == _BOOT else self._clock.robot(here)  # the same computer

    # ------------------------------------------------------------ reading

    async def _receive(self, connection: Connection) -> None:
        try:
            self._lose(await self._read(connection))
        finally:
            await connection.close()

    async def _read(self, connection: Connection) -> str:
        """Until the connection ends. Says why it did."""
        line = connection.line
        try:
            while True:
                self._take_in(line)
                self._tell()
                line = await connection.read()
        except Refusal as silent:
            if isinstance(silent.__cause__, TimeoutError):
                return f"The robot sent nothing for {connection.silent:g} s"
        except Exception as error:  # nobody may wait for a task that has ended
            return f"The robot sent something this package does not understand: {error!r}"
        if self._last_refusal and self._ended is None:  # the robot's last line says why it closed
            self._ended = self._last_refusal
            if self._ended.get("reason") == "new_key":
                self.end_lease({**self._ended, "error": "no_lease"})
        return "The robot closed the connection"

    def _take_in(self, line: bytes) -> None:
        message: dict[str, Any] = json.loads(line)
        kind = message["t"]
        if kind == "hello":
            self.hello = message
        self._clock.heard(message["now"], time.monotonic())
        self._seen = max(self._seen, message.get("round", 0))
        if kind == "state":
            self.state = message
            if self.lease:
                self._go_on(self.lease)
        elif kind == "event":
            self._take_event(message)
        elif kind == "result":
            self._take_result(message)

    def _take_result(self, message: dict[str, Any]) -> None:
        if message.get("id") in self._results:
            self._results[message["id"]] = message
            self.answered = message["now"]
            if lease := message.get("lease"):
                self.lease = Lease(lease)
        elif lease := message.get("lease"):  # whoever asked was interrupted
            self._send({"t": "release", "lease": lease})
        elif self.driver and self.driver.answered(Result.model_construct(**message)):
            self.answered = message["now"]
        elif not message["ok"]:
            last = message.get("id") is None and message["error"] in _FAREWELLS  # else a late answer to a wish
            self._last_refusal = message if last else None

    def _go_on(self, lease: Lease) -> None:
        """Once a round."""
        now = self.state["now"]
        if self.driver is None:
            if now - self._kept >= KEEP:
                self._kept = now
                self._send({"t": "keep", "lease": lease.name})
            return
        if command := self.driver.step(_typed(self.state), next(self._numbers)):
            if isinstance(command, Wish) and command.id is not None:
                self._asked[command.id] = self.now()
            self._start(self._pass_on(command.to_line()))
        oldest = self.driver.unanswered
        self._asked = {number: at for number, at in self._asked.items() if oldest is not None and number >= oldest}
        # Since it was sent, not since the state it was made from: this program may have been held up before. The lines
        # come in order, so a state made that much later has the answer before it.
        if oldest is not None and now - self._asked[oldest] > ANSWER:
            self._silent(ANSWER)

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
        self._events.add(reader)
        return reader


_BOOT = _boot()
# The last line before the robot closes a connection (section 12.3).
_FAREWELLS = {"not_signed_in", "busy", "guard_silent"}
