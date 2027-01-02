"""Plays a recording at the sockets of a robot: that of the safety program for the web program, and those of camera and
lidar. Whoever reads there finds a robot; whoever wants to steer it is refused.

Every time in it is moved by the same amount, so that what was `now` then is now. The distances between them stay. While
it is paused, the last state and the last pictures come again and again, as of a robot that stands still.
"""

import asyncio
import io
from datetime import UTC, datetime
from typing import Any

from PIL import Image

from hexodus.codes import ERRORS
from hexodus.wire import clock
from hexodus.wire.lines import Lines, LineTooLong
from hexodus.wire.messages import MAX_TO_GUARD, Refusal, parse
from hexodus.wire.messages.guard import Event, Result, RoundOnly, State, WebHello
from hexodus.wire.messages.sensors import Form, Part
from hexodus_robot import paths
from hexodus_robot.messages.http import ReplayState, SetReplay
from hexodus_robot.replay.recorded import Moment, Picture, Recorded, Scan
from hexodus_robot.robotfile.model import Sensor
from hexodus_robot.transport import LineServer, SensorServer

BEFORE = 1.0  # seconds before a place that are looked through for what was to be seen there
STILL = 0.1  # seconds between two states while it is paused
STILL_PICTURE = 0.5  # the same of pictures and scans: younger than the second after which they count as old
# Clients of the recorded robot had small numbers. With one of them a page would believe that it was in control then.
FIRST_CLIENT = 1_000_000


def moved[T: (State, Event)](message: T, by: float) -> T:
    """The same message with every time in it moved."""

    def times(values: Any) -> Any:
        return [None if t is None else t + by for t in values]

    def part(name: str, *fields: str) -> dict[str, Any]:
        value = getattr(message, name)
        if value is None:
            return {}
        return {name: value.model_copy(update={f: getattr(value, f) + by for f in fields if getattr(value, f)})}

    change: dict[str, Any] = {"now": message.now + by}
    if isinstance(message, Event):
        if message.until is not None:
            change["until"] = message.until + by
        return message.model_copy(update=change)
    change |= part("holder", "since") | part("last_end", "now") | part("last_stop", "now")
    change |= part("permission", "until") | part("battery", "taken") | part("gamepad", "taken")
    change |= {"taken": times(message.taken), "health_taken": times(message.health_taken)}
    change["imu"] = [(sample[0] + by, *sample[1:]) for sample in message.imu]
    return message.model_copy(update=change)


def _picture(picture: Picture, kind: str, form: Form) -> tuple[Part, bytes]:
    """As it was recorded, or in the other form that a robot gives."""
    about, data = picture.parts["color" if kind == "gray" else kind]
    if about.as_ == form and about.kind == kind:
        return about, data
    out = io.BytesIO()
    if kind == "depth":
        size = (about.width or 0, about.height or 0)
        Image.frombytes("I;16", size, data).save(out, "PNG", compress_level=1)
        new = out.getvalue()
    else:
        new = Image.open(io.BytesIO(data)).convert("L" if kind == "gray" else "RGB").tobytes()
    return about.model_copy(update={"kind": kind, "as_": form, "bytes": len(new)}), new


def _scan(scan: Scan, _: str, __: Form) -> tuple[Part, bytes]:
    return scan


class Player:
    def __init__(self, recorded: Recorded, sensors: list[Sensor], *, paused: bool = False) -> None:
        self._recorded = recorded
        self._servers: dict[str, SensorServer[Any]] = {}
        for sensor in sensors:
            kind = recorded.sensors.get(sensor.name)
            if kind is None:
                continue  # its socket stays away, as that of a sensor that is not there
            path, frame = paths.sensor_socket(sensor.socket), sensor.frame
            forms: dict[str, tuple[Form, ...]] = {"color": ("jpeg", "raw"), "gray": ("raw",), "depth": ("raw", "png")}
            self._servers[sensor.name] = (
                SensorServer[Any](path, frame, {"scan": ("raw",)}, _scan)
                if kind == "scan"
                else SensorServer[Any](path, frame, {k: f for k, f in forms.items() if k in sensor.kinds}, _picture)
            )
        self._guard = LineServer(paths.guard_socket("web"), self._client, MAX_TO_GUARD)
        self._clients: dict[int, tuple[Lines, bool]] = {}  # number -> its connection, whether it wants states
        self._count = FIRST_CLIENT
        self._round = recorded.hello.round
        # It stands at this time of the recording, or stood there at that time of our clock and has run since.
        self._place, self._since = recorded.begin, clock.now()
        self._paused = paused
        self._from = recorded.begin  # where it was sent last
        self._changed, self._jumped = asyncio.Event(), False
        self._last: dict[str, Moment] = {}  # of each source the newest, for a pause

    # ------------------------------------------------------------ where it is

    def _now(self) -> float:
        """On the robot's clock as it was recorded."""
        passed = 0.0 if self._paused else clock.now() - self._since
        return min(self._place + passed, self._recorded.end)

    def state(self) -> ReplayState:
        begin, now = self._recorded.begin, self._now()
        return ReplayState(
            at=round(max(0.0, now - begin), 3),
            length=round(self._recorded.end - begin, 3),
            paused=self._paused,
            time=datetime.fromtimestamp(now + self._recorded.offset, UTC).isoformat(timespec="seconds"),
        )

    def set(self, wanted: SetReplay) -> ReplayState:
        """At the end, going on means from the beginning."""
        at = None if wanted.at is None else min(self._recorded.begin + wanted.at, self._recorded.end)
        if wanted.paused is False and at is None and self._now() >= self._recorded.end:
            at = self._recorded.begin
        self._place, self._since = self._now() if at is None else at, clock.now()
        if wanted.paused is not None:
            self._paused = wanted.paused
        if at is not None:
            self._from, self._jumped = at, True
        self._tell()
        return self.state()

    def _tell(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    # ------------------------------------------------------------ playing

    async def run(self) -> None:
        for server in (self._guard, *self._servers.values()):
            await server.start()
        still = asyncio.create_task(self._stand_still())
        try:
            while True:
                await self._play()
        finally:
            still.cancel()
            for server in (self._guard, *self._servers.values()):
                await server.close()

    async def _play(self) -> None:
        """From where it was sent to the end, and then until it is sent somewhere else."""
        self._jumped = False
        moments = self._recorded.moments(self._from - BEFORE)
        while not self._jumped:
            moment = await asyncio.to_thread(next, moments, None)
            if moment is None:
                self._place, self._paused = self._recorded.end, True
                while not self._jumped:
                    await self._changed.wait()
            elif await self._reach(moment.now):
                self._give(moment)

    async def _reach(self, when: float) -> bool:
        """Waits for that time of the recording. False: it was sent somewhere else."""
        while not self._jumped:
            left = when - self._now()
            if left <= 0:
                return True
            changed = self._changed
            try:
                async with asyncio.timeout(None if self._paused else left):
                    await changed.wait()
            except TimeoutError:
                pass
        return False

    def _give(self, moment: Moment) -> None:
        by = clock.now() - self._now()
        if isinstance(moment.what, Event):
            if moment.now >= self._from:  # else it was before the place that is shown
                line = moved(moment.what, by).model_copy(update={"round": self._round}).to_line()
                for lines, _ in self._clients.values():
                    lines.offer(line)
            return
        self._last[moment.name] = moment
        if isinstance(moment.what, State):
            self._round += 1
            state = moved(moment.what, by).model_copy(update={"round": self._round})
            line, small = state.to_line(), RoundOnly(t="round", now=state.now, round=self._round).to_line()
            for lines, wants in self._clients.values():
                lines.offer(line if wants else small)
        elif server := self._servers.get(moment.name):
            server.publish(moment.what, moment.now + by)

    async def _stand_still(self) -> None:
        due = 0.0
        while True:
            await asyncio.sleep(STILL)
            if not self._paused:
                continue
            pictures = clock.now() >= due
            if pictures:
                due = clock.now() + STILL_PICTURE
            for name, moment in list(self._last.items()):
                if name == "" or pictures:
                    self._give(moment)

    # ------------------------------------------------------------ in place of the safety program

    async def _client(self, lines: Lines) -> None:
        try:
            hello: WebHello = parse("web.sock.in", await lines.read() or b"")
        except (Refusal, LineTooLong):
            return
        self._count += 1
        number = self._count
        told = self._recorded.hello.model_copy(update={"now": clock.now(), "round": self._round, "client": number})
        await lines.send(told.to_line())
        self._clients[number] = lines, hello.state
        try:
            while (line := await lines.read()) is not None:
                await lines.send(refused(line).to_line())
        except (Refusal, LineTooLong):
            return
        finally:
            del self._clients[number]


def refused(line: bytes) -> Result:
    """The answer to every command, also to a Stop: nothing here can be stopped."""
    command = parse("web.sock.in", line)
    return Result(t="result", now=clock.now(), id=command.id, ok=False, error="replay", message=ERRORS["replay"].text)
