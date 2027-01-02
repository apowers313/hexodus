"""The recorder: python -m hexodus_robot.recorder

State and scans are kept while a servo holds and for one minute afterward, events always. Beside that it keeps pictures
and videos for the owner when the web program asks for them (media.py), and recordings of everything (everything.py).
"""

import asyncio
import contextlib
import logging
import signal
import sys
import time

from hexodus.wire import clock
from hexodus.wire.connection import Connection
from hexodus.wire.messages import Refusal, parse
from hexodus.wire.messages.guard import Event, GuardHello, Hello, State
from hexodus.wire.messages.sensors import SensorRequest
from hexodus.wire.sensors import SensorReader
from hexodus_robot import paths, settings
from hexodus_robot.recorder import viewer
from hexodus_robot.recorder.everything import Everything
from hexodus_robot.recorder.media import Media, serve
from hexodus_robot.recorder.store import Item, Store
from hexodus_robot.robotfile import load_robot
from hexodus_robot.transport import alive, notify

TAIL = 60.0  # seconds after the last servo has let go
FLUSH = 2.0  # seconds between two writes: what a power cut can cost
AGAIN = 1.0  # seconds until a program that is not there is looked for again
WAITING = 8_000_000  # bytes that may wait for a slow card. Beyond it state and scans are dropped, events are not
OWN_ACTIONS = {"hot", "battery", "no_temperature"}  # reasons for lying down that are faults; "nobody" is none

log = logging.getLogger("recorder")


class Recorder:
    def __init__(self, store: Store, everything: Everything | None = None) -> None:
        self._store, self._everything = store, everything or Everything({}, None, store.room)
        self._items: list[Item] = []
        self._size = 0
        self._head: Item | None = None
        self._faults: list[str] = []
        self._until = float("-inf")
        self._keeps = False  # state and scans, for the ring
        self._active = asyncio.Event()

    def line(self, line: bytes) -> None:
        """One line of the guard."""
        try:
            message = parse("watch.sock.out", line)
        except Refusal as refusal:
            log.warning("A line of the guard was not understood: %s", refusal.text)
            return
        match message:
            case GuardHello():
                self._head = Item("/hello", message.now, line)
                self._everything.add(self._head)
            case State():
                if message.force in ("holding", "mixed"):
                    self._until = message.now + TAIL
                self._keeps = message.now < self._until
                self._look()
                item = Item("/state", message.now, line)
                self._everything.add(item)
                if self._keeps:
                    self._add(item)
            case Event():
                self._items.append(Item("/event", message.now, line))
                self._everything.add(self._items[-1])
                by_itself = message.by is not None and message.by.kind == "guard"
                if (message.what == "stopped" and by_itself) or (
                    message.what == "lying_down" and message.reason in OWN_ACTIONS
                ):
                    self._faults.append(message.reason or message.what)
            case _:
                pass

    def _look(self) -> None:
        """Whether anybody wants scans now."""
        if self._keeps or self._everything.recording:
            self._active.set()
        else:
            self._active.clear()

    def _add(self, item: Item) -> None:
        if self._size < WAITING:
            self._items.append(item)
            self._size += len(item.data)

    async def watch(self) -> None:
        """Reads what the guard says, as long as this program runs."""
        while True:
            with contextlib.suppress(Refusal):
                guard = await Connection.open(paths.guard_socket("watch"), Hello(t="hello", v=1, name="recorder"))
                try:
                    self.line(guard.line)
                    while True:
                        self.line(await guard.read())
                finally:
                    await guard.close()
            self._keeps = False
            self._look()
            await asyncio.sleep(AGAIN)

    async def scans(self, name: str, socket: str) -> None:
        """Asks for every scan while state is recorded, or everything. A sensor that is missing leaves a gap."""
        while True:
            await self._active.wait()
            with contextlib.suppress(OSError, Refusal):
                reader = await SensorReader.connect(paths.sensor_socket(socket))
                number = None
                try:
                    while self._active.is_set():
                        answer = await reader.ask(SensorRequest(want={"scan": "raw"}, after=number, wait_ms=1000))
                        number = answer.item.number
                        item = Item(f"/{name}", answer.item.taken, viewer.scan(answer, time.time() - clock.now()))
                        self._everything.add(item)
                        if self._keeps:
                            self._add(item)
                finally:
                    await reader.close()
            await asyncio.sleep(AGAIN)

    async def keep(self) -> None:
        """Brings to the card what has come, every two seconds and once more at the end."""
        await asyncio.to_thread(self._store.start)
        work: asyncio.Future[None] | None = None
        try:
            while True:
                await asyncio.sleep(FLUSH)
                work = asyncio.ensure_future(asyncio.to_thread(self._write, *self._take()))
                await asyncio.shield(work)
        finally:
            if work:
                await asyncio.wait([work])
            self._write(*self._take())
            self._store.close()

    def _take(self) -> tuple[Item | None, list[Item], list[str]]:
        taken = self._head, self._items, self._faults
        self._head, self._items, self._faults, self._size = None, [], [], 0
        return taken

    def _write(self, head: Item | None, items: list[Item], faults: list[str]) -> None:
        """In a thread: a card can take a second."""
        if head:
            self._store.head(head)
        written = self._store.write(items, clock.now())
        for reason in faults:
            if written:  # the event itself is among the items
                self._store.set_aside(reason, clock.now())
            else:  # older minutes without the fault must not push out a real one
                log.warning("The fault %s could not be recorded, so nothing is set aside", reason)


async def run() -> None:
    owner = settings.load_joined().owner
    known = load_robot(owner.robot).sensor
    sensors = [s for s in known if "scan" in s.kinds]
    camera = next(((s.name, paths.sensor_socket(s.socket), s.kinds) for s in known if "color" in s.kinds), None)
    topics = viewer.schemas([s.name for s in sensors])
    store = Store(paths.var_dir() / "recordings", int(owner.recorder.keep_gib * 2**30), topics)
    everything = Everything(topics, camera, store.room)
    recorder = Recorder(store, everything)
    media = Media(paths.media_dir(), camera[1] if camera else None, store.room, everything)
    notify("READY=1")
    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(alive())  # also while a slow card holds up its thread: a new start would not make it faster
        tasks.create_task(recorder.keep())
        tasks.create_task(recorder.watch())
        tasks.create_task(serve(media))
        for sensor in sensors:
            tasks.create_task(recorder.scans(sensor.name, sensor.socket))


async def _main() -> None:
    task = asyncio.ensure_future(run())
    for number in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(number, task.cancel)
    with contextlib.suppress(asyncio.CancelledError):
        await task


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s", stream=sys.stderr)
    asyncio.run(_main())
