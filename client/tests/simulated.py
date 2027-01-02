"""The robot of most tests here: the simulator without physics, with the real programs, made-up pictures and scans, and
a page in the hands of the test. Its safety program and walking program are those of a robot; nothing imitates them.
"""

import asyncio
import contextlib
import io
import math
import os
import signal
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Self

import numpy as np
from PIL import Image
from tests.system.driving import Live, Talk, until

from hexodus.order import Pose, seen_from
from hexodus.wire import clock
from hexodus.wire.lines import BlockingLines
from hexodus.wire.messages.sensors import Column, Form, Lens, Part
from hexodus_robot import paths
from hexodus_robot.sim import Simulation
from hexodus_robot.sim.host import Host
from hexodus_robot.transport import SensorServer
from patience import pause

WIDTH, HEIGHT = 640, 400
LENS = Lens(fx=450.0, fy=451.0, cx=320.0, cy=200.0, distortion=[0.1, 0.0, 0.0, 0.0, 0.0])
ANGLES = math.pi - np.arange(360) * math.tau / 360  # of a scan: a head that turns clockwise
LIDAR_AT = 0.09  # meters in front of the middle of the robot
LYING = "lie_down_after = 600\n"  # it stays on its feet between two tests
FORMS: dict[str, tuple[Form, ...]] = {
    "color": ("raw", "jpeg"), "gray": ("raw",), "depth": ("raw", "png"), "features": ("table",), "scan": ("raw",),
}  # fmt: skip


def built() -> bool:
    try:
        return paths.guard_program().is_file()
    except FileNotFoundError:
        return False


def walls(angles: np.ndarray[Any, Any], gone: Pose = (0.0, 0.0, 0.0)) -> np.ndarray[Any, Any]:
    """A room with walls 2 m ahead, 1 m to the left and 5 m elsewhere; nothing known behind. gone: where the robot is
    since then. Its lidar sees it walk, as in a real room: the walking program measures the way with that."""
    x, y = gone[0] + LIDAR_AT * (math.cos(gone[2]) - 1), gone[1] + LIDAR_AT * math.sin(gone[2])
    c, s = np.cos(angles + gone[2]), np.sin(angles + gone[2])
    with np.errstate(divide="ignore"):
        ranges = np.minimum(np.where(c > 0, 2.0 - x, 5.0 + x) / abs(c), np.where(s > 0, 1.0 - y, 5.0 + y) / abs(s))
    return np.where(np.cos(angles) < -0.7, np.nan, ranges)


class Sensors(threading.Thread):
    """Camera and lidar of the robot file, which send the same picture and what `ranges` says, ten times a second."""

    def __init__(self, robot: Simulation) -> None:
        super().__init__(daemon=True)
        self._robot, self._end = robot, threading.Event()
        self.ranges: Callable[[np.ndarray[Any, Any]], np.ndarray[Any, Any]] = walls
        self.held: set[str] = set()  # names of those that send nothing
        self.missing: dict[str, str] = {}  # name -> code
        self.asked: dict[str, float] = {}  # name -> when it was asked last

    def run(self) -> None:
        asyncio.run(self._all())

    async def _all(self) -> None:
        async with asyncio.TaskGroup() as tasks:
            for sensor in self._robot.robot.sensor:
                place = self._robot.run / "sensors" / Path(sensor.socket).stem / sensor.socket
                tasks.create_task(self._one(sensor.name, place, sensor.frame, sensor.kinds))

    async def _one(self, name: str, place: Path, frame: str, kinds: list[str]) -> None:
        server = SensorServer[int](place, frame, {kind: FORMS[kind] for kind in kinds}, self._render)
        await server.start()
        while not self._end.is_set():
            if name in self.missing:
                server.fail(self.missing[name])
            elif name not in self.held:
                server.publish(0, clock.now())
            self.asked[name] = server.last_request
            await asyncio.sleep(0.1)
        await server.close()

    def _render(self, _: int, kind: str, form: Form) -> tuple[Part, bytes]:
        about: dict[str, Any]
        if kind == "scan":
            data = self.ranges(ANGLES).astype("<f4").tobytes() + np.full(len(ANGLES), 7, "<f4").tobytes()
            about = {"count": len(ANGLES), "first_angle": ANGLES[0], "step": ANGLES[1] - ANGLES[0], "seconds": 0.1}
        elif kind == "features":
            table = np.zeros(3, [("x", "<f4"), ("id", "u1", (4,))])
            table["x"], table["id"][:, 1] = [1.5, 2.5, 3.5], 7
            data = table.tobytes()
            about = {"rows": 3, "columns": [Column(name="x", type="f4"), Column(name="id", type="u1", count=4)]}
            about["by"] = "cpu"
        else:
            picture, about = PICTURES[kind], {"width": WIDTH, "height": HEIGHT, "lens": LENS}
            data = picture.tobytes()
            if form != "raw":
                file = io.BytesIO()
                Image.fromarray(picture).save(file, form)
                data = file.getvalue()
        return Part(kind=kind, **{"as": form}, bytes=len(data), **about), data

    def close(self) -> None:
        self._end.set()
        self.join()


def _pictures() -> dict[str, np.ndarray[Any, Any]]:
    color = np.zeros((HEIGHT, WIDTH, 3), np.uint8)
    color[:, WIDTH // 2 :] = (200, 40, 40)
    gray = np.tile(np.arange(WIDTH, dtype=np.uint16) // 3, (HEIGHT, 1)).astype(np.uint8)
    depth = np.full((HEIGHT, WIDTH), 1234, "<u2")
    depth[:10] = 0
    return {"color": color, "gray": gray, "depth": depth}


PICTURES = _pictures()


class PageAtGuard(Talk):
    """What the web server says for a page, where there is no web server."""

    def __init__(self, robot: Simulation) -> None:
        super().__init__()
        self._socket = BlockingLines(robot.run / "guard/web.sock")
        self._send('{"t":"hello","v":1,"kind":"page","name":"Desktop"}')
        self._begin()

    def _send(self, line: str) -> None:
        self._socket.send(line.encode() + b"\n")

    def _lines(self) -> Any:
        with contextlib.suppress(OSError):  # the guard has ended
            while not self.closed:
                yield from self._socket.wait(0.1)
        self._socket.close()

    def close(self) -> None:
        self.closed = True
        for thread in self._threads:
            thread.join()


class SimulatedRobot:
    def __init__(self, robot: str | Path = "rospider", *, web: bool = True) -> None:
        programs = {"guard", "motion", "web"} if web else {"guard", "motion"}
        self.sim = Simulation(robot, physics=False, programs=programs, owner=LYING)
        self.sensors = Sensors(self.sim)
        self.wishes: list[dict[str, Any]] = []  # that were in force, one for each round
        self._web = web
        take = self.sim.witness._take  # pyright: ignore[reportPrivateUsage]

        def remember(message: dict[str, Any]) -> None:
            take(message)
            if "wish" in message:
                self.wishes.append(message["wish"])

        self.sim.witness._take = remember  # pyright: ignore[reportPrivateUsage]

    def __enter__(self) -> Self:
        self.sim.__enter__()
        try:
            until(lambda: "motion_missing" not in {w["code"] for w in self.state["warnings"]})
            self._stand_in_room()
            self.sensors.start()
            self.names = [joint.name for joint in self.sim.robot.joint]
            self.page = self._open_page()
            self.host = Host(self.sim.run)
            self.host.start()
        except BaseException:
            self.sim.abandon()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        self._leave_page()
        self.sensors.close()
        self.host.close()
        self.sim.close()

    # what it does now, as it says itself

    @property
    def state(self) -> dict[str, Any]:
        return self.sim.witness.state

    @property
    def status(self) -> str:
        return self.state["status"]

    @property
    def walks(self) -> bool:
        return any(self.state.get("wish", {}).get("velocity", ()))

    def hold_up(self) -> None:
        """The walking program is late by two plans in a row, as on a computer with too much to do."""
        pid, before = self.sim.programs["motion"].pid, self.state["counters"]["held_up"]
        assert pid
        os.kill(pid, signal.SIGSTOP)
        try:
            until(lambda: self.state["counters"]["held_up"] > before)
        finally:
            os.kill(pid, signal.SIGCONT)

    @property
    def moved(self) -> list[float]:
        return self.state["moved"]

    @property
    def holder(self) -> dict[str, Any] | None:
        return self.state.get("holder")

    @property
    def last_end(self) -> str:
        """Why control ended last."""
        return self.state.get("last_end", {}).get("reason", "")

    @property
    def round(self) -> int:
        return self.state["round"]

    def pause(self, seconds: float) -> None:
        """So long, in rounds of the safety program."""
        pause(self, seconds)

    def q(self, joint: str) -> float:
        """Where a joint is told to be."""
        return self.state["commanded"][self.names.index(joint)]

    # what a person does

    def press_stop(self) -> None:
        self.page.do("stop", reason="page_stop")

    def take_over(self) -> None:
        self.page.do("take", from_other=True)

    def restart(self, name: str) -> None:
        """A program ends without a warning. It is started again, and the page connects once more."""
        starts, seen = self.sim.programs[name].starts, self.page.visible
        self.sim.kill(name)
        until(lambda: self.sim.programs[name].starts > starts)
        started = clock.now()
        until(lambda: self.state["now"] > started)  # what the guard before said does not count
        self.sim.wait()
        self._leave_page()
        self.page = self._open_page()
        self.page.visible = seen

    def _open_page(self) -> Talk:
        return Live(self.sim) if self._web else PageAtGuard(self.sim)

    def _leave_page(self) -> None:
        if isinstance(self.page, PageAtGuard):
            self.page.close()
        elif isinstance(self.page, Live):
            self.page.__exit__()

    def leave(self) -> None:
        """Nobody is in control, and nothing stops the robot. It stays as it is, on its feet or not."""
        self.host.start_again()
        self.sensors.held.clear()
        self.sensors.missing.clear()
        begun = clock.now()
        until(lambda: self.state["now"] > begun, lambda: self.state)  # the one before may not know of a stop yet
        until(lambda: self.status in ("watching", "ready", "moving", "stopped"), lambda: self.state)
        if self.status == "stopped":
            until(lambda: self.page.ask("clear_stop")["ok"])
        elif self.holder:
            self.take_over()
        if self.page.lease:
            self.page.do("release")
        until(lambda: self.status == "watching" and not self.holder, lambda: self.state)
        self.wishes.clear()
        self._stand_in_room()

    def _stand_in_room(self) -> None:
        here = self.moved
        self.sensors.ranges = lambda angles: walls(angles, seen_from(here, self.moved))

    def lie_down(self) -> None:
        self.leave()
        if (self.state["force"], self.state["posture"]) != ("limp", "lying"):
            self.take_over()
            self.page.do("arm")
            self.page.do("lie_down")
        until(lambda: self.state["force"] == "limp" and not self.holder, lambda: self.state)
        self.wishes.clear()
