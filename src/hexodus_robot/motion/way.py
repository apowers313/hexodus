"""How far a walk came, measured with the lidar. What says "wrong" ends it, and steps count again.

Laying one scan on another takes longer than a round has room for, so a program of its own does it, beside the walking
program and with less right to the processor: python -m hexodus_robot.motion.way SOCKET X Y TURN. It reads the number of
an order on its input, 0 for none, and answers with a line for each scan: "NUMBER TIME X Y TURN", or "NUMBER lost".
"""

import asyncio
import logging
import math
import os
import subprocess
import sys
from collections import deque
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple, Protocol

import numpy as np

from hexodus.wire.messages.common import Refusal
from hexodus.wire.messages.sensors import SensorRequest
from hexodus.wire.sensors import SensorReader
from hexodus_robot.motion.heading import Heading
from hexodus_robot.motion.interface import Until
from hexodus_robot.motion.scans import Seen, Way, since

EVERY = 0.15  # seconds from one scan to the next that is asked for: every second of a lidar with ten turns a second
SERVO_LAG = 0.1  # seconds from a target to the body that is there (measured 2026-12-30)
SILENT = 1.0  # seconds without an answer after which steps count
JUDGED = {"meters": 0.1, "radians": 0.2}  # so much by steps, and the two can be compared
TRUE = 0.35, 1.2  # measured for each calculated meter. A real carpet and tiles: 0.44 to 0.93 (2026-12-31)
TURNS_OFF = 0.1, 0.05  # radians, and part of the turn: how far lidar and motion sensor may be apart

log = logging.getLogger("motion")


class Fix(NamedTuple):
    time: float
    place: tuple[float, float, float]  # x, y and turn since the first one of this order


class Source(Protocol):
    def begin(self, number: int) -> None:
        """From now on fixes for this order; 0: none."""
        ...

    def news(self) -> Sequence[Fix | None]:
        """What came since. None: this order gets no more."""
        ...


class Measured:
    """One order at a time."""

    def __init__(self, source: Source, heading: Heading) -> None:
        self._source, self._heading = source, heading
        self._steps = deque[tuple[float, float]](maxlen=300)
        self.part = 1.0  # of a meter by steps that the robot really comes
        self.beside = np.zeros(2)  # meters it slid ahead and to the left without an order to go there
        self.end()

    def end(self) -> None:
        self._lost, self.part = True, 1.0
        self._source.begin(0)

    def begin(self, now: float, until: Until, velocity: tuple[float, float, float]) -> None:
        x, y, turn = velocity
        size = abs(turn) if until.unit == "radians" else math.hypot(x, y)
        self._lost, self._unit = not size or until.unit == "steps", until.unit
        if self._lost:
            return
        self._along = np.array([0.0, 0.0, turn] if until.unit == "radians" else [x, y, 0.0]) / size
        self._steps.clear()
        self._first: tuple[float, float | None, Fix] | None = None  # steps, motion sensor and place
        self._last: Fix | None = None
        self._gone, self._heard, self.part = 0.0, now, 1.0
        self.beside = np.zeros(2)
        self._source.begin(until.number)

    def gone(self, now: float, steps: float) -> float | None:
        """Meters or radians of this order until now; steps: the same by steps. None: steps have to do."""
        self._steps.append((now, steps))
        if self._lost:
            return None
        for fix in self._source.news():
            why = self._add(fix) if fix else "the lidar does not show where the robot is"
            self._heard = now
            if why:
                return self._give_up(why)
        if now - self._heard > SILENT:
            return self._give_up("no answer from the lidar")
        if self._last is None:
            return None
        return max(self._gone + self.part * (steps - self._steps_at(self._last.time)), 0.0)

    def _give_up(self, why: str) -> None:
        log.info("The way is counted by steps: %s", why)
        self.end()

    def _add(self, fix: Fix) -> str:
        """Empty, or why none of them counts."""
        steps, turned = self._steps_at(fix.time), self._heading.at(fix.time)
        if self._first is None or self._last is None:
            self._first, self._last, self._gone = (steps, turned, fix), fix, steps
            return "" if turned is not None or self._unit == "meters" else "the motion sensor is not ready"
        went = since(np.array(self._last.place), np.array(fix.place))
        self._gone += float(went @ self._along)
        self.beside += (went - (went @ self._along) * self._along)[:2]
        self._last = fix
        first_steps, first_turned, first = self._first
        by_lidar = fix.place[2] - first.place[2]
        if turned is None or first_turned is None:
            if self._unit == "radians":
                return "the motion sensor is silent"
        elif abs(by_lidar - (turned - first_turned)) > TURNS_OFF[0] + TURNS_OFF[1] * abs(by_lidar):
            self._heading.distrust()
            return "lidar and motion sensor do not agree about the turn"
        if steps - first_steps > JUDGED[self._unit]:
            part = (self._gone - first_steps) / (steps - first_steps)
            self.part = min(part, 1.0)
            if not TRUE[0] < part < TRUE[1]:
                return f"for each meter by steps the lidar shows {part:.2f}"
        return ""

    def _steps_at(self, time: float) -> float:
        """By steps when the body was there: the servos follow a little later."""
        told = time - SERVO_LAG
        return next((steps for then, steps in reversed(self._steps) if then <= told), 0.0)


class Lidar:
    """The program beside this one."""

    def __init__(self, socket: Path, at: tuple[float, float, float]) -> None:
        self._number = 0
        self._rest = b""
        command = [sys.executable, "-m", "hexodus_robot.motion.way", str(socket), *map(str, at)]
        self.program = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        assert self.program.stdin and self.program.stdout
        self._to, self._from = self.program.stdin.fileno(), self.program.stdout.fileno()
        os.set_blocking(self._to, False)
        os.set_blocking(self._from, False)

    def begin(self, number: int) -> None:
        if number == self._number == 0:
            return
        self._number = number
        try:
            os.write(self._to, b"%d\n" % number)
        except OSError:  # it has ended or hangs: it gives no fixes, and steps count
            log.warning("The program that measures the way does not run")

    def news(self) -> Sequence[Fix | None]:
        try:
            data = os.read(self._from, 65536)
        except BlockingIOError:
            return []
        except OSError:
            data = b""
        if not data:
            return [None]
        *lines, self._rest = (self._rest + data).split(b"\n")
        found = list[Fix | None]()
        for line in lines:
            number, *numbers = line.split()
            if int(number) == self._number:
                time, x, y, turn = map(float, numbers) if len(numbers) == 4 else (math.nan,) * 4
                found.append(None if math.isnan(time + x + y + turn) else Fix(time, (x, y, turn)))
        return found


async def _follow(socket: Path, at: tuple[float, float, float], number: int) -> None:
    """Until the scans no longer say where the robot is."""
    way, last = Way(at), None
    try:
        reader = await SensorReader.connect(socket)
        try:
            while True:
                answer = await reader.ask(SensorRequest(want={"scan": "raw"}, taken_after=last, wait_ms=1000))
                part, taken = answer.item.parts[0], answer.item.taken
                distances = np.frombuffer(answer.data[0], "<f4", part.count or 0)
                seconds = part.seconds or 0.0
                if not way.feed(Seen(taken, seconds, part.first_angle or 0.0, part.step or 0.0, distances)):
                    break
                x, y, turn = way.place.tolist()
                print(number, f"{taken + seconds:.4f} {x:.5f} {y:.5f} {turn:.5f}", flush=True)
                last = taken + EVERY
        finally:
            await reader.close()
    except (OSError, Refusal):  # no lidar, or none that answers
        pass
    print(number, "lost", flush=True)


async def _serve(socket: Path, at: tuple[float, float, float]) -> None:
    """Until the input ends, with the walking program."""
    orders = asyncio.StreamReader()
    await asyncio.get_running_loop().connect_read_pipe(lambda: asyncio.StreamReaderProtocol(orders), sys.stdin)
    following: asyncio.Task[None] | None = None
    while line := await orders.readline():
        if following:
            following.cancel()
        number = int(line)
        following = asyncio.create_task(_follow(socket, at, number)) if number else None


if __name__ == "__main__":
    os.nice(15)  # from the -10 of the walking program to 5: the plans go first
    if others := set(range(os.cpu_count() or 1)) - os.sched_getaffinity(0):  # not on the core kept for guard and plans
        os.sched_setaffinity(0, others)
    asyncio.run(_serve(Path(sys.argv[1]), (float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]))))
