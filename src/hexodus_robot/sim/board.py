"""The control board of the ROSpider, as its program behaves: packets in, servo wire, reports out.

No clock, thread or port in here: time is passed in, so a test runs a minute in a moment. port.py gives it both.
"""

import random
import struct
from collections import deque
from collections.abc import Sequence
from heapq import heappop, heappush
from math import degrees
from typing import NamedTuple

import numpy as np

from hexodus_robot.robotfile import RobotFile
from hexodus_robot.settings import Joined
from hexodus_robot.sim.body import GRAVITY, Body, Floats
from hexodus_robot.sim.judge import Judge
from hexodus_robot.sim.packets import READS, STORES, Function, Parser, Sub, packet

LINE_BYTE = 1e-5  # seconds a byte takes at 1 Mbit/s
# Measured on a ROSpider on 2026-12-30, from raw packets with the time the computer sent or got them.
MOVE = 0.001  # seconds of the servo wire for one target: a question behind 1 to 24 waited 0.95 to 1.04 ms for each
READ = (0.0015, 0.0026, 0.0017)  # shortest, longest and most frequent reading, without the computer's line. With it
# 62,237 questions for a position took 2.14 ms on average, 90 percent of them 1.9 to 2.7 ms. Recordings of walks on
# 2026-12-31 too have an answer every 2.1 ms, 4.1 to 5.1 positions a round; here it is 3.8 to 4.3
NO_ANSWER = 0.0048  # a number that no servo has: 4.94 ms with the line, middle of 40 questions
UNANSWERED = 1 / 9000  # share of questions that a sound servo leaves open: 19 of about 170,000
UNANSWERED_AFTER = 0.0062  # seconds until the board says so: 6.3 and 6.6 ms with the line, only two were timed
BUFFER = 2047  # bytes that can wait in front of the servo wire
BATTERY_EVERY, MOTION_EVERY, GAMEPAD_EVERY = 1.05, 1 / 114, 0.05
START = 1.0  # seconds from a reset to the first report
USB_ONLY = 3.41  # volts reported while only the USB cable feeds the board

# What this sensor shows at rest on level ground, in body axes, apart from gravity: no sensor is perfect.
REST_ACCELERATION = (0.15, -0.10, 0.0)  # m/s2
REST_TURN = (-0.06, 0.04, -0.01)  # rad/s
NOISE_ACCELERATION, NOISE_TURN = 0.03, 0.002

HELD_AFTER, HELD_AGAIN = 1.5, 0.4  # seconds
# K2 held makes the board move the legs by itself for a while, as a walk on the spot (seen on a robot on 2026-12-30;
# sizes and times are near those of that recording, the rest is made up).
OWN_AFTER, OWN_STEP, OWN_STEPS = 0.4, 0.4, 22
OWN_HIP, OWN_LIFT = 0.23, 0.2  # rad


class Sound(NamedTuple):
    time: float
    pitch: int  # Hz
    on: float
    off: float
    times: int


class Gamepad(NamedTuple):
    buttons: int = 0
    hat: int = 0
    sticks: tuple[int, int, int, int] = (0, 0, 0, 0)  # left x, left y, right x, right y


class Board:
    def __init__(self, robot: RobotFile, body: Body, joined: Joined | None = None, seed: int = 1) -> None:
        self.body, self.servos = body, body.servos
        self.judge = Judge(robot, body.servos, joined)
        self._legs = [[body.servos.names.index(name) for name in leg.joints] for leg in robot.leg]
        self._random = random.Random(seed)
        self._noise = np.random.default_rng(seed)
        self._to_sensor = _axes(robot.device.get("board", {}).get("imu_axes", ["x", "y", "z"]))

        # What tests and faults change.
        packs = [p for p in robot.power.values() if p.unlock is not None]
        self.full = (packs[0].unlock or 0) + 0.5 if packs else 12.0
        self.battery = self.full  # volts without load
        self.supply = True  # the power switch
        self.motion_sensor_works = True
        self.gamepad: Gamepad | None = None
        self.damaged = 0.0  # share of packets that are damaged, in both directions
        self.lost = 0.0  # the same for packets that vanish
        self.lose = 0  # so many of the next packets to the board vanish
        self.unanswered = UNANSWERED  # share of questions that a servo leaves open
        self.hung = False  # by hang(), until reset()

        # What tests look at.
        self.sounds: list[Sound] = []
        self.display = ["", ""]
        self.counts = {"moves": 0, "reads": 0, "bad": 0, "overflow": 0}

        self.now = now = body.now
        self._parser = Parser()
        self._arriving: deque[tuple[float, bytes]] = deque()  # when its last byte is here
        self._line_free = now
        self._orders: deque[tuple[float, int, bytes, int]] = deque()  # arrival, function, payload, bytes in the buffer
        self._waiting = 0  # bytes in the buffer
        self._wire_free = now
        self._answer: tuple[float, bytes, bool] | None = None  # of the reading on the wire; True: none will come
        self._out: deque[tuple[float, bytes]] = deque()
        self._out_free = now
        self._buttons: list[tuple[float, int, int]] = []
        self._own: list[tuple[float, dict[int, int]]] = []  # moves nobody ordered: time, counts of servos
        self._start(now)

    # ---------------------------------------------------------------- outside

    def press(self, button: int, seconds: float = 0.1) -> None:
        """Button K1 or K2, from now on for so long."""
        t = self.now
        events = [(0.0, 0x01)]
        if seconds < HELD_AFTER:
            events += [(seconds, 0x10), (seconds, 0x20)]
        else:
            events.append((HELD_AFTER, 0x02))
            again = HELD_AFTER + HELD_AGAIN
            while again < seconds:
                events.append((again, 0x04))
                again += HELD_AGAIN
            events.append((seconds, 0x08))
        for after, event in events:
            heappush(self._buttons, (t + after, button, event))

    def move_by_itself(self) -> None:
        """A motion stored in the board, which the computer did not order: three legs and three legs, by turns."""
        begin, cycle = list(self.servos.angle), [(0.0, OWN_LIFT), (OWN_HIP, OWN_LIFT), (OWN_HIP, 0.0), (0.0, 0.0)]
        for step in range(OWN_STEPS):
            wanted = dict[int, int]()
            for number, (hip, upper, _) in enumerate(self._legs):
                turned, lifted = cycle[-1 if step == OWN_STEPS - 1 else (step + 2 * (number % 2)) % 4]
                wanted[hip] = self.servos.counts_at(hip, begin[hip] + turned)
                wanted[upper] = self.servos.counts_at(upper, begin[upper] + lifted)
            self._own.append((self.now + OWN_AFTER + OWN_STEP * step, wanted))

    def switch(self, on: bool) -> None:
        """The power switch of the servos. The board itself goes on, fed by the USB cable."""
        self.supply = on
        self.servos.power(on)
        self.judge.supply(self.now, on)

    def hang(self) -> None:
        """The board's program stands still until a reset. Servos keep what they were told last."""
        self.hung = True
        self._forget()

    def reset(self) -> None:
        """The board starts anew; servos keep what they were told last."""
        self.hung = False
        self._start(self.now + START)

    def _start(self, first: float) -> None:
        self._battery_at, self._motion_at, self._gamepad_at = first, first, first
        self._deaf_until = first if first > self.now else float("-inf")
        self._forget()

    def _forget(self) -> None:
        self._orders.clear()
        self._waiting, self._answer = 0, None
        self._out.clear()

    # ---------------------------------------------------------------- time

    def feed(self, data: bytes) -> None:
        """Bytes that the computer sends now."""
        for start in range(0, len(data), 64):  # as USB hands them on
            piece = data[start : start + 64]
            self._line_free = max(self._line_free, self.now) + len(piece) * LINE_BYTE
            self._arriving.append((self._line_free, piece))

    def next(self) -> float:
        """When something will happen by itself."""
        times = [self._battery_at, self._motion_at]
        if self.gamepad:
            times.append(self._gamepad_at)
        if self._buttons:
            times.append(self._buttons[0][0])
        if self._arriving:
            times.append(self._arriving[0][0])
        if self._answer:
            times.append(self._answer[0])
        elif self._orders:
            times.append(max(self._orders[0][0], self._wire_free))
        if self._out:
            times.append(self._out[0][0])
        if self._own:
            times.append(self._own[0][0])
        return min(times)

    def run(self, until: float) -> bytes:
        """Lets the time pass, and returns what the computer has received by then."""
        received = bytearray()
        while (t := self.next()) <= until:
            self.body.advance(t)
            self.now = t
            self._step(t)
            while self._out and self._out[0][0] <= t:
                received += self._out.popleft()[1]
        self.body.advance(until)
        self.now = until
        return bytes(received)

    def _step(self, t: float) -> None:
        while self._arriving and self._arriving[0][0] <= t:
            self._receive(t, self._arriving.popleft()[1])
        if self._answer and self._answer[0] <= t:
            _, request, lost = self._answer
            self._answer, self._wire_free = None, t
            self._reply(t, Sub(request[0]), request[1], lost)
        if not self._answer and self._orders and max(self._orders[0][0], self._wire_free) <= t:
            _, function, payload, size = self._orders.popleft()
            self._waiting -= size
            self._obey(t, function, payload)
        if self._own and self._own[0][0] <= t:
            self._move_own(t)
        self._report(t)

    def _move_own(self, t: float) -> None:
        for i, counts in self._own.pop(0)[1].items():
            self._wire_free = max(self._wire_free, t) + MOVE
            self.servos.move(self._wire_free, i, counts, OWN_STEP)

    def _report(self, t: float) -> None:
        if self._battery_at <= t:
            self._battery_at = t + BATTERY_EVERY
            volts = self.battery - self.servos.drop() if self.supply else USB_ONLY
            self._send(t, Function.SYSTEM, struct.pack("<BH", 4, round(volts * 1000)))
        if self._motion_at <= t:
            self._motion_at += MOTION_EVERY
            if self.supply and self.motion_sensor_works:
                self._send(t, Function.IMU, struct.pack("<6f", *self._motion()))
        if (pad := self.gamepad) is None:
            self._gamepad_at = t
        elif self._gamepad_at <= t:
            self._gamepad_at = t + GAMEPAD_EVERY
            self._send(t, Function.GAMEPAD, struct.pack("<HB4b", pad.buttons, pad.hat, *pad.sticks))
        while self._buttons and self._buttons[0][0] <= t:
            _, button, event = heappop(self._buttons)
            self._send(t, Function.BUTTON, bytes((button, event)))
            if (button, event) == (2, 0x02):
                self.move_by_itself()

    def _motion(self) -> list[float]:
        acceleration, turn = self.body.motion_sensor()
        acceleration = acceleration + REST_ACCELERATION + self._noise.normal(0, NOISE_ACCELERATION, 3)
        turn = turn + REST_TURN + self._noise.normal(0, NOISE_TURN, 3)
        in_g = self._to_sensor @ acceleration / GRAVITY
        return [*map(float, in_g), *(degrees(value) for value in self._to_sensor @ turn)]

    # ---------------------------------------------------------------- packets

    def _receive(self, t: float, data: bytes) -> None:
        deaf = self.hung or t < self._deaf_until
        if not deaf and self._waiting + len(data) > BUFFER:
            self.counts["overflow"] += 1
            self.judge.wrong(t, "more was sent than the board can keep; it lost bytes")
            return
        for function, payload in self._parser.feed(data):
            # It was sent, so it is judged, whatever becomes of it.
            if not self._judged(t, function, payload) or deaf:
                continue
            if self.lose or self._random.random() < self.lost + self.damaged:
                self.lose = max(0, self.lose - 1)
                self.counts["bad"] += 1
                continue
            size = len(payload) + 5
            self._waiting += size
            self._orders.append((t, function, payload, size))
        self.counts["bad"] += self._parser.damaged
        self._parser.damaged = 0

    def _send(self, t: float, function: Function, payload: bytes) -> None:
        if self.hung or t < self._deaf_until:
            return
        data = packet(function, payload)
        self._out_free = max(self._out_free, t) + len(data) * LINE_BYTE
        if self._random.random() < self.lost:
            return
        if self._random.random() < self.damaged:
            place = self._random.randrange(2, len(data))
            data = data[:place] + bytes((data[place] ^ (1 << self._random.randrange(8)),)) + data[place + 1 :]
        self._out.append((self._out_free, data))

    def _judged(self, t: float, function: int, payload: bytes) -> bool:
        """Tells the judge what was sent. False: the board can do nothing with it."""
        if function == Function.SERVO_BUS and payload:
            return self._servo_order_judged(t, payload[0], payload[1:], payload.hex(" "))
        if function == Function.DISPLAY and len(payload) >= 2 and len(payload) == 2 + payload[1]:
            if payload[1] > 23:
                self.judge.wrong(t, "a text longer than the 23 characters the board has room for")
            return True
        if (function, len(payload)) in ((Function.BUZZER, 8), (Function.LIGHT, 7)):
            return True
        self.judge.wrong(t, f"packet that the driver may not send: function {function}, {payload.hex(' ')}")
        return False

    def _servo_order_judged(self, t: float, sub: int, rest: bytes, shown: str) -> bool:
        if sub == Sub.MOVE:
            if len(rest) < 3 or len(rest) != 3 + 3 * rest[2]:
                self.judge.wrong(t, "a move whose length does not fit its number of servos")
                return False
            self.judge.move(t, list(struct.iter_unpack("<BH", rest[3:])), int.from_bytes(rest[:2], "little") / 1000)
        elif sub in (Sub.RELEASE, Sub.HOLD) and len(rest) == 1:
            for i in self._named(rest[0]):
                if i is None:
                    self.judge.wrong(t, f"order for servo {rest[0]}, which this robot does not have")
                elif sub == Sub.RELEASE:
                    self.judge.limp(i, t)
                else:
                    self.judge.hold(t, i)
        elif sub in STORES:
            self.judge.wrong(t, f"packet that would change a servo for good: {shown}")
            return False
        elif len(rest) != (1 if sub in READS else 1 + rest[0] if sub == Sub.STOP and rest else -1):
            self.judge.wrong(t, f"servo packet that the board does not know: {shown}")
            return False
        return True

    def _named(self, number: int) -> Sequence[int | None]:
        """Places of the servos meant by a number; 254 means all of them."""
        return range(len(self.servos)) if number == 254 else [self.servos.index.get(number)]

    def _obey(self, t: float, function: int, payload: bytes) -> None:
        if function == Function.SERVO_BUS:
            self._servo_order(t, payload)
        elif function == Function.BUZZER:
            pitch, on, off, times = struct.unpack("<4H", payload)
            self.sounds.append(Sound(t, pitch, on / 1000, off / 1000, times))
        elif function == Function.DISPLAY and payload[0] in (1, 2):
            self.display[payload[0] - 1] = payload[2:].decode("ascii", "replace")

    def _servo_order(self, t: float, payload: bytes) -> None:
        sub, rest = payload[0], payload[1:]
        if sub == Sub.MOVE:
            for number, counts in struct.iter_unpack("<BH", rest[3:]):
                t += MOVE
                if (i := self._reached(number)) is not None:
                    self.servos.move(t, i, counts, int.from_bytes(rest[:2], "little") / 1000)
            self.counts["moves"] += 1
            self._wire_free = t
        elif sub == Sub.STOP:
            for number in rest[1:]:
                t += MOVE
                if (i := self._reached(number)) is not None:
                    self.servos.stop(t, i)
            self._wire_free = t
        elif sub in (Sub.RELEASE, Sub.HOLD):
            self._wire_free = t + MOVE
            for i in self._named(rest[0]):
                if i is not None and not self.servos.silent[i]:
                    (self.servos.release if sub == Sub.RELEASE else self.servos.hold)(t + MOVE, i)
        else:
            silent = self._reached(rest[0]) is None or not self.supply
            lost = not silent and self._random.random() < self.unanswered
            takes = NO_ANSWER if silent else UNANSWERED_AFTER if lost else self._random.triangular(*READ)
            self._answer = (t + takes, payload, lost)

    def _reached(self, number: int) -> int | None:
        i = self.servos.index.get(number)
        return None if i is None or self.servos.silent[i] else i

    def _reply(self, t: float, sub: Sub, number: int, lost: bool) -> None:
        self.counts["reads"] += 1
        i, form = self._reached(number), READS[sub]
        if i is None or lost or not self.supply:
            values = b"\xff" + bytes(struct.calcsize(form))
        else:
            if sub == Sub.POSITION:
                self.judge.read(t, i)
            values = b"\x00" + struct.pack(form, *self._value(i, sub))
        self._send(t, Function.SERVO_BUS, bytes((number, sub)) + values)

    def _value(self, i: int, sub: Sub) -> Sequence[int]:
        s = self.servos
        match sub:
            case Sub.POSITION:
                return (s.counts(i),)
            case Sub.VOLTAGE:
                return (round((self.battery - s.drop()) * 1000),)
            case Sub.TEMPERATURE:
                return (round(float(s.temperature[i])),)
            case Sub.HOLDING:
                return (int(s.told_to_hold(i)),)
            case Sub.ID:
                return (s.number[i],)
            case Sub.OFFSET:
                return (s.offset[i],)
            case Sub.ANGLE_LIMITS:
                return s.stored_limits[i]
            case Sub.VOLTAGE_LIMITS:
                return (4500, 14000)
            case _:
                return (round(float(s.switch_off[i])),)


def _axes(names: Sequence[str]) -> Floats:
    """["y", "-x", "z"], the axes of the body in those of the sensor -> the matrix from body to sensor."""
    body_from_sensor = np.zeros((3, 3))
    for row, name in enumerate(names):
        body_from_sensor[row, "xyz".index(name[-1])] = -1.0 if name.startswith("-") else 1.0
    return body_from_sensor.T
