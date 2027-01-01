"""A guard and two sensors without a robot: the sockets, the lease and joints that follow their targets.

It obeys the rules of sections 10 and 11.4 as far as the bridge can notice them, checks every line it gets, and lets a
test do what is hard to provoke with the real guard. Its rounds are its clock.
"""

import asyncio
import contextlib
import io
import math
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from rospider_os import __version__, clock, paths, settings
from rospider_os.messages import Refusal, parse
from rospider_os.messages import guard as g
from rospider_os.messages.common import Party
from rospider_os.messages.sensors import Column, Lens, Part
from rospider_os.robotfile import load_robot
from rospider_os.settings.model import Joined
from rospider_os.transport import Lines, LineServer, SensorServer

sys.path.append(str(paths.TREE / "client/tests"))  # the last: it has a fake_robot.py, too
from patience import HANG, ROUND, until

HALF_ROOM = (2.0, 1.5)  # meters from the middle to the walls
PILLAR = (0.9, 0.05, 0.12)  # x, y, radius
LIDAR_AT = 0.09  # meters in front of the middle of the robot
PAGE = Party(kind="page", name="Desktop")


class FakeGuard:
    def __init__(self, run: Path, joined: Joined) -> None:
        self.robot = settings.description(joined)
        self.name, self.names = joined.owner.robot, list(self.robot.joints)
        self.wishes: list[g.Wish] = []
        self.refused: list[str] = []  # lines that were not understood
        self.release = __version__
        self.sag = 0.0  # radians by which the limb hangs below its targets
        self.object_at: float | None = None  # the gripper cannot close further
        self.cannot: dict[str, str] = {}
        self.gamepad: g.Gamepad | None = None
        self.round = 1000
        self.status, self.posture = "watching", "lying"
        self.playing: tuple[str, float] | None = None
        self.holder: g.Holder | None = None
        self.lease: str | None = None
        self.last_stop: g.StopRecord | None = None
        self.last_end: g.ControlEnd | None = None
        self.moved = [0.0, 0.0, 0.0]
        self.commanded = dict.fromkeys(self.names, 0.0)
        self.measured = dict.fromkeys(self.names, 0.0)
        self.taken = dict.fromkeys(self.names, clock.now())
        self.wish: g.Wish | None = None
        self.walked: g.Walked | None = None
        self.gives_up_at = math.inf  # of a walk with an end of its own: the gait cannot go on
        self._targets: dict[str, float] = {}
        self._until = self._heard = 0.0
        self._lines: Lines | None = None
        self._clients = 0
        self._server = LineServer(run / "guard/ros.sock", self._serve, 4096)

    async def run(self) -> None:
        await self._server.start()
        try:
            while True:
                await asyncio.sleep(ROUND)
                self._round()
        finally:
            await self._server.close()

    async def close(self) -> None:
        await self._server.close()

    async def restart(self) -> None:
        await self.close()
        self.lease = self.holder = None
        self.moved = [0.0, 0.0, 0.0]
        await self._server.start()

    # ------------------------------------------------------------ what a test does

    def stop(self, by: Party = PAGE, reason: str = "stop_button") -> None:
        self.last_stop = g.StopRecord(round=self.round, now=clock.now(), by=by, reason=reason)
        self._send(g.Event(t="event", now=clock.now(), round=self.round, what="stopped", by=by, reason=reason))
        self.end("stopped", by)
        self.status = "stopped"

    def end(self, reason: str, by: Party | None = None) -> None:
        if self.holder:
            who = Party(kind=self.holder.kind, name=self.holder.name)
            self.last_end = g.ControlEnd(now=clock.now(), who=who, reason=reason, by=by)
        self.holder = self.lease = self.wish = None
        self._targets.clear()
        self.status = "watching"

    def held_by_page(self) -> None:
        self.end("taken_over", PAGE)
        self.holder = g.Holder(kind="page", name="Desktop", client=99, since=clock.now())

    # ------------------------------------------------------------ connection

    async def _serve(self, lines: Lines) -> None:
        self._clients += 1
        while (line := await lines.read()) is not None:
            try:
                command = parse("ros.sock.in", line)
            except Refusal as refusal:
                self.refused.append(f"{refusal}: {line!r}")
                continue
            if isinstance(command, g.Hello):
                self._lines = lines
                offsets = [None] * len(self.names)
                self._send(
                    g.GuardHello(
                        t="hello", v=1, now=clock.now(), boot=clock.boot_id(), round=self.round, round_seconds=ROUND,
                        release=self.release, robot=self.name, client=self._clients, joints=self.names, offsets=offsets,
                    )
                )  # fmt: skip
                continue
            answer = self._do(command)
            fields: dict[str, Any] = {"error": answer} if isinstance(answer, str) else answer
            if command.id is not None or fields:
                self._send(g.Result(t="result", now=clock.now(), id=command.id, ok="error" not in fields, **fields))
        self._lines = None
        if self.holder and self.holder.client == self._clients:
            self.end("closed")

    def _send(self, message: g.GuardMessage) -> None:
        if self._lines:
            self._lines.offer(message.to_line())

    def _do(self, command: Any) -> str | dict[str, Any]:
        """The error, or the fields of the result."""
        if isinstance(command, g.Stop):
            self.stop(Party(kind="ros", name="ROS"), command.reason)
            return {}
        if isinstance(command, g.Take):
            if self.status == "stopped":
                return "stopped"
            if self.holder and self.holder.client != self._clients:
                return {"error": "held_by_other", "holder": self.holder}
            if self.lease is None:  # else it is ours already and stays the same
                self.lease = f"{self.round:08x}"
            self.holder = g.Holder(kind="ros", name=command.name or "ROS", client=self._clients, since=clock.now())
            self._heard = self._time
            return {"lease": self.lease}
        if command.lease != self.lease or self.lease is None:
            return "no_lease"
        self._heard = self._time
        if not isinstance(command, g.Release) and not 0 <= self.round - command.seen <= 15:
            return "too_old"
        match command:
            case g.Release():
                self.end("released")
            case g.Arm():
                self.status = "ready"
            case g.Stand():
                if self.status not in ("ready", "moving"):
                    return "not_armed"
                if self.posture == "standing":
                    return {}
                self.status, self.playing = "moving", ("stand", self._time + 0.6)
            case g.LieDown():
                self.status, self.playing = "lying_down", ("lie_down", self._time + 0.4)
            case g.Wish():
                return self._accept(command)
        return {}

    def _accept(self, wish: g.Wish) -> str | dict[str, Any]:
        if self.playing:
            return "busy"
        if self.status not in ("ready", "moving"):
            return "not_armed"
        if (wish.pose or any(wish.velocity or ())) and self.posture != "standing":
            return "wrong_posture"
        if wish.pose and wish.pose.height is not None:
            low, high = self.robot.pose_limits["height"]
            if not low <= wish.pose.height <= high:
                return {"error": "outside_limits", "part": "height", "allowed": (low, high)}
        for name, angle in (wish.joints or {}).items():
            if name not in self.names or not self.robot.joints[name].direct:
                return {"error": "not_supported", "part": name}
            low, high = self.robot.joints[name].limits
            if not low <= angle <= high:
                return {"error": "outside_limits", "part": name, "allowed": (low, high)}
        self.wishes.append(wish)
        if wish.until and wish.until != (self.wish.until if self.wish else None):
            self.walked = g.Walked(number=wish.until.number, gone=0.0, reached=False, done=False)
        self.wish = wish
        self._targets |= wish.joints or {}
        self._until = min(self._time + 0.45, wish.seen * ROUND + 0.5)
        self.status = "moving"
        return {"velocity": wish.velocity or (0.0, 0.0, 0.0)}

    # ------------------------------------------------------------ a round

    @property
    def _time(self) -> float:
        return self.round * ROUND

    def _round(self) -> None:
        self.round += 1
        now = clock.now()
        if self.playing and self._time > self.playing[1]:
            what, self.playing = self.playing[0], None
            self.posture = "standing" if what == "stand" else "lying"
            self.status = "ready"
            if what == "lie_down":
                self.end("lay_down")
        elif self.status == "moving" and not self.playing:
            self._move()
        if self.holder and self.holder.client == self._clients and self._time - self._heard > 3:
            self.end("silent")
        for name in self.names[self.round % 5 :: 5]:  # a fifth of the joints is read
            sag = self.sag if name.startswith("limb") else 0.0
            self.measured[name], self.taken[name] = self.commanded[name] - sag, now
        self._send(self.state(now))

    def _move(self) -> None:
        if self._time > self._until:
            self.end("silent")
            return
        assert self.wish
        rests = True
        for name, target in self._targets.items():
            step = self.robot.joints[name].speed * ROUND
            if self.object_at is not None and self.robot.joints[name].opening:
                target = max(target, self.object_at - 0.05)
            off = target - self.commanded[name]
            self.commanded[name] += max(-step, min(step, off))
            rests = rests and abs(off) < 1e-9
        velocity, until = self.wish.velocity or (0.0, 0.0, 0.0), self.wish.until
        if until and self.walked:
            rate = {"meters": math.hypot(*velocity[:2]), "radians": abs(velocity[2]), "steps": 5.0}[until.unit]
            gone = self.walked.gone if self.walked.done else self.walked.gone + rate * ROUND
            reached, done = gone >= until.amount, gone >= min(until.amount, self.gives_up_at)
            velocity = (0.0, 0.0, 0.0) if self.walked.done else velocity
            self.walked = g.Walked(number=until.number, gone=gone, reached=reached, done=done, by="lidar")
        c, s = math.cos(self.moved[2]), math.sin(self.moved[2])
        self.moved[0] += (c * velocity[0] - s * velocity[1]) * ROUND
        self.moved[1] += (s * velocity[0] + c * velocity[1]) * ROUND
        self.moved[2] += velocity[2] * ROUND
        if rests and not any(velocity):
            self.status = "ready"

    def state(self, now: float) -> g.State:
        nothing = [None] * len(self.names)
        gripped = self.object_at is not None and any(
            j.opening and self.commanded[n] <= self.object_at for n, j in self.robot.joints.items()
        )
        return g.State(
            t="state", now=now, round=self.round, status=self.status, force="holding", posture=self.posture,
            supply="on", tilt=(0.0, 0.1), playing=self.playing[0] if self.playing else None, holder=self.holder,
            last_end=self.last_end, last_stop=self.last_stop, warnings=[g.Warn(code="battery_low")], cannot=self.cannot,
            battery=g.Battery(voltage=11.4, charge=48, taken=now), gripped=gripped, gamepad=self.gamepad,
            lie_down_in=None, imu=[(now - k * 0.0088, 0.0, 0.0, 0.1, 0.0, 0.0, 9.8) for k in (3, 2, 1, 0)],
            moved=tuple(self.moved), walked=self.walked,
            commanded=list(self.commanded.values()), measured=list(self.measured.values()),
            taken=list(self.taken.values()), temperature=[41.0] * len(self.names), voltage=nothing,
            health_taken=nothing, holding=nothing, counters={"rounds_late": 0},
        )  # fmt: skip


class FakeRobot:
    """Everything a robot has at its sockets, in a thread of its own."""

    def __init__(self, run: Path) -> None:
        self.joined = settings.load_joined(run / "settings/settings.json")
        self.guard = FakeGuard(run, self.joined)
        self._run, self._loop = run, asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._main)
        self.room = False  # the lidar sees HALF_ROOM and PILLAR in place of the test pattern
        self.asked: dict[str, float] = {}  # sensor -> time of the last request

    def __enter__(self) -> "FakeRobot":
        self._thread.start()
        until((self._run / "guard/ros.sock").exists)
        return self

    def __exit__(self, *_: object) -> None:
        self._loop.call_soon_threadsafe(self._work.cancel)
        self._thread.join()

    def do(self, function: Callable[..., Any], *arguments: Any) -> Any:
        """Runs a function of the guard in its own thread."""

        async def call() -> Any:
            result = function(*arguments)
            return await result if asyncio.iscoroutine(result) else result

        return asyncio.run_coroutine_threadsafe(call(), self._loop).result(HANG)

    def pause(self, seconds: float) -> None:
        """So long in rounds of the guard."""
        end = self.guard.round + seconds / ROUND
        until(lambda: self.guard.round >= end)

    def _main(self) -> None:
        self._work = self._loop.create_task(self._all())
        with contextlib.suppress(asyncio.CancelledError):
            self._loop.run_until_complete(self._work)
        self._loop.close()

    async def _all(self) -> None:
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.guard.run())
            for sensor in load_robot(self.joined.owner.robot).sensor:
                render = self._scan if sensor.kinds == ["scan"] else _picture
                forms = {k: ("raw", "jpeg") if k == "color" else ("table",) if k == "features" else ("raw",)
                         for k in sensor.kinds}  # fmt: skip
                path = self._run / "sensors" / Path(sensor.socket).stem / sensor.socket
                tasks.create_task(self._sensor(sensor.name, path, sensor.frame, forms, render))

    async def _sensor(self, name: str, path: Path, frame: str, forms: Any, render: Any) -> None:
        server = SensorServer[int](path, frame, forms, render)
        await server.start()
        number = 0
        try:
            while True:
                server.publish(number, clock.now())
                self.asked[name] = server.last_request
                number += 1
                await asyncio.sleep(0.1)
        finally:
            await server.close()

    def _scan(self, number: int, kind: str, form: Any) -> tuple[Part, bytes]:
        """A head that turns clockwise."""
        count, first, step = 360, math.pi, -math.radians(1)
        angles = first + step * np.arange(count)
        if self.room:
            ranges = room(self.guard.moved, angles).astype("<f4")
            ranges[np.abs(angles) > math.radians(120)] = np.nan  # its own body
        else:  # `1 + angle / 10` meters, so that every number tells its angle
            ranges = (1 + angles / 10).astype("<f4")
            ranges[10] = np.nan
        data = ranges.tobytes() + np.full(count, 7, "<f4").tobytes()
        part = Part(
            kind="scan", **{"as": form}, bytes=len(data), count=count, first_angle=first, step=step, seconds=0.09
        )
        return part, data


def room(place: list[float], angles: Any) -> Any:
    """Meters from the lidar to the nearest thing in each direction."""
    x, y = place[0] + LIDAR_AT * math.cos(place[2]), place[1] + LIDAR_AT * math.sin(place[2])
    c, s = np.cos(angles + place[2]), np.sin(angles + place[2])
    with np.errstate(divide="ignore"):
        walls = np.minimum((np.copysign(1, c) * HALF_ROOM[0] - x) / c, (np.copysign(1, s) * HALF_ROOM[1] - y) / s)
    px, py = PILLAR[0] - x, PILLAR[1] - y
    along = px * c + py * s
    inside = PILLAR[2] ** 2 - (px * s - py * c) ** 2
    pillar = np.where((inside > 0) & (along > 0), along - np.sqrt(np.maximum(inside, 0)), np.inf)
    return np.minimum(walls, pillar)


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.linear_gradient("L").resize((640, 400)).convert("RGB").save(out, "JPEG")
    return out.getvalue()


JPEG = _jpeg()


def _picture(number: int, kind: str, form: Any) -> tuple[Part, bytes]:
    if kind == "features":
        rows = np.zeros(3, dtype=[("x", "<f4"), ("y", "<f4"), ("mark", "u1", 32)])
        rows["x"], rows["mark"] = [1, 2, 3], 5
        columns = [Column(name="x", type="f4"), Column(name="y", type="f4"), Column(name="mark", type="u1", count=32)]
        data = rows.tobytes()
        return Part(kind=kind, **{"as": form}, bytes=len(data), rows=3, columns=columns, by="cpu"), data
    width, height = 640, 400
    if form == "jpeg":
        data = JPEG
    elif kind == "color":
        data = np.full((height, width, 3), (10, 20, 30), "u1").tobytes()
    else:
        data = np.full((height, width), 1500 if kind == "depth" else 20, "<u2" if kind == "depth" else "u1").tobytes()
    lens = Lens(fx=450.0, fy=451.0, cx=320.0, cy=200.0, distortion=[0.1, 0.0, 0.0, 0.0, 0.0])
    return Part(kind=kind, **{"as": form}, bytes=len(data), width=width, height=height, lens=lens), data
