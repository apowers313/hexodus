#!/usr/bin/env python3
"""First contact with a real ROSpider: trials 1, 2, 3 and 12 of ARCHITECTURE.md, section 20.2.

    python3 first_contact.py [--port /dev/rospider/board] [--robot robots/rospider/robot.json] [--out FOLDER]

The robot stands with its body on a stand, all feet in the air. The robot's software is stopped first:
    systemctl stop rospider-guard

Start it on the robot's own terminal, or over SSH inside tmux: then the script goes on when the connection drops, and
"tmux attach" brings it back. Without tmux a lost connection ends the script. It tells the motors to stay where they
are, but nobody watches them any more: support the arm and use the power switch.

One step at a time. Before anything can move, the script says in plain words what will happen and waits for the word
"go". While motors work, ANY KEY stops. Button K1 on the robot stops at any time, also while the script waits for an
answer. Only the empty gripper is really moved, by at most 0.1 radians (6 degrees); all other motors at most take hold
where they are.

Every packet goes with its time to a file, one JSON object a line: {"t": seconds, "out" or "in": hex}, and between them
"step", "answer" and "result". A calibration measured by hand is written beside it. Nothing is ever stored in a servo.

Only Python's standard library is needed, and of this repository only robots/rospider/robot.json. The packets are those
of the public ROSpider specification, api/control-board-serial-protocol.md.
"""

import argparse
import contextlib
import fcntl
import json
import math
import os
import select
import shutil
import signal
import socket
import struct
import sys
import termios
import time
import tomllib
import tty
from collections.abc import Callable, Generator, Iterator, Sequence
from pathlib import Path
from statistics import median
from typing import Any, NamedTuple

COUNT = math.radians(240) / 1000  # radians of one count of a servo
WIRE = 10 * 10 / 115200  # seconds one target needs on the servo wire (calculated)
GRAVITY = 9.80665

SERVO_BUS, BUTTON, IMU, BATTERY = 0x05, 0x06, 0x07, 0x00  # functions
MOVE, STOP, LET_GO, HOLD = 0x01, 0x03, 0x0B, 0x0C  # orders to servos. Those that store something are not in this file
POSITION, VOLTAGE, TEMPERATURE, HOLDING, OFFSET, SWITCH_OFF = 0x05, 0x07, 0x09, 0x0D, 0x22, 0x3A  # questions
FORMS = {POSITION: "<h", VOLTAGE: "<H", TEMPERATURE: "<B", HOLDING: "<b", OFFSET: "<b", SWITCH_OFF: "<B"}

LARGEST_STEP = 0.1  # radians between where a joint is and where it is sent
SHORTEST = 0.1  # seconds for a movement
FRESH = 1.0  # seconds: how old the measured position of a joint may be when it gets a target
CHARGED = 10.0  # volts: below this nothing is moved
SUPPLY_ON = 9.0  # volts; about 3.4 are reported when only the USB cable feeds the board
MARGIN = 0.03  # radians that a calibrated range stays away from the ends found by hand
LEVEL_WITHIN = 10  # degrees
OPENINGS = 100


class Stopped(Exception):
    """Somebody pressed a key or button K1."""


class GiveUp(Exception):
    """This step cannot go on. The text says why."""


class LeftOut(GiveUp):
    """The person does not want this step."""


class Quit(Exception):
    """The person, the system or a lost terminal ends the script."""


def terminal_lost() -> None:
    """Nobody reads any more: what is still said must not fail."""
    nowhere = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(nowhere, fd)
    os.close(nowhere)


def ended_from_outside(number: int, _: object) -> None:
    for one in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(one, signal.SIG_IGN)  # the end is not disturbed by a second one
    if number == signal.SIGHUP:
        terminal_lost()
    raise Quit


def typed() -> bytes:
    """What was typed. Raises Quit when the terminal is gone."""
    data = b""
    with contextlib.suppress(OSError):
        data = os.read(sys.stdin.fileno(), 1000)
    if not data:
        terminal_lost()
        raise Quit
    return data


def crc8(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8C if crc & 1 else 0)
    return crc


def packet(function: int, payload: bytes) -> bytes:
    body = bytes((function, len(payload))) + payload
    return b"\xaa\x55" + body + bytes((crc8(body),))


def split(buffer: bytearray) -> Iterator[bytes]:
    """Takes all whole packets with a right checksum out of the buffer."""
    while (start := buffer.find(b"\xaa\x55")) >= 0 and len(buffer) >= start + 5:
        end = start + 5 + buffer[start + 3]
        if len(buffer) < end and buffer[start + 2] <= 0x0A:
            return
        found = bytes(buffer[start:end])
        if buffer[start + 2] <= 0x0A and crc8(found[2:-1]) == found[-1]:
            del buffer[:end]
            yield found
        else:
            del buffer[: start + 2]


class Joint(NamedTuple):
    name: str
    title: str
    group: str
    servo: int
    zero_count: int
    direction: int
    low: float
    high: float
    zero_within: float
    warm: float  # degrees C at which nothing is moved any more

    def angle(self, counts: int) -> float:
        return (counts - self.zero_count) * self.direction * COUNT

    def counts(self, angle: float) -> int:
        return round(self.zero_count + self.direction * angle / COUNT)


class Port:
    """The serial line of the board, and the file into which everything goes."""

    def __init__(self, path: str, log: Path) -> None:
        self.path = path
        self.log = log.open("x", encoding="ascii")
        self._buffer = bytearray()
        self.fd = -1

    def note(self, **what: Any) -> None:
        self.log.write(json.dumps({"t": round(time.monotonic(), 6)} | what) + "\n")

    def open(self) -> float:
        """Returns when. Linux switches both control lines on as it opens a port; one call switches both off again.

        One line on and the other off would reset the board, so they are never changed one after the other.
        """
        self.fd = os.open(self.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC)
        if not os.ttyname(self.fd).startswith("/dev/pts/"):  # a pseudo terminal of a simulated board has no lines
            fcntl.ioctl(self.fd, termios.TIOCMBIC, struct.pack("i", termios.TIOCM_DTR | termios.TIOCM_RTS))
        opened = time.monotonic()
        fcntl.ioctl(self.fd, termios.TIOCEXCL)
        ends: list[Any] = [b"\0"] * termios.NCCS
        ends[termios.VMIN] = b"\1"
        flags = termios.CS8 | termios.CREAD | termios.CLOCAL
        termios.tcsetattr(self.fd, termios.TCSANOW, [0, 0, flags, 0, termios.B1000000, termios.B1000000, ends])
        self._buffer.clear()
        self.note(opened=self.path)
        return opened

    def close(self) -> None:
        if self.fd >= 0:
            fd, self.fd = self.fd, -1
            os.close(fd)
            self.note(closed=self.path)

    def send(self, data: bytes) -> float:
        now = time.monotonic()
        if os.write(self.fd, data) != len(data):
            raise GiveUp("The serial line does not take what is sent.")
        self.note(out=data.hex())
        return now

    def receive(self) -> list[bytes]:
        """What is there. Damaged bytes are kept in the file too."""
        try:
            data = os.read(self.fd, 65536)
        except BlockingIOError:
            return []
        if not data:
            raise GiveUp("The serial port was closed. Is the cable in place?")
        before = len(self._buffer) + len(data)
        self._buffer += data
        found = list(split(self._buffer))
        for one in found:
            self.note(**{"in": one.hex()})
        if sum(map(len, found)) + len(self._buffer) != before:
            self.note(damaged=data.hex())
        return found

    def flush(self) -> None:
        self.log.flush()
        os.fsync(self.log.fileno())


class Robot:
    """Questions and orders, with the rules that hold for every order."""

    def __init__(self, port: Port, joints: list[Joint]) -> None:
        self.port, self.joints = port, joints
        self.gripper = next(j for j in joints if j.group == "gripper")
        self.where: dict[int, tuple[float, float]] = {}  # servo -> when measured, angle
        self.sent: dict[int, float] = {}  # servo -> its last target, while it holds that
        self.holds = False  # some motor may hold because of this script
        self.volts: float | None = None
        self.imu: list[tuple[float, tuple[float, ...]]] = []
        self.keys = False  # any key stops
        self._typed = b""

    # ---------------------------------------------------------------- waiting

    def wait(self, seconds: float, until: Callable[[bytes], bool] = lambda _: False) -> bytes | None:
        """Listens for so long, or until a packet fits. All waiting goes through here, so a key or K1 stops."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            ready, _, _ = select.select([self.port.fd, *([sys.stdin] if self.keys else [])], [], [], left)
            if self.keys and sys.stdin in ready:
                typed()
                self.halt()
                raise Stopped
            if self.port.fd in ready:
                fits = None
                for one in self.port.receive():
                    self._hear(one)
                    if fits is None and until(one):
                        fits = one
                if fits:
                    return fits
        return None

    def _hear(self, one: bytes) -> None:
        function, payload = one[2], one[4:-1]
        if function == BATTERY and len(payload) == 3:
            self.volts = int.from_bytes(payload[1:], "little") / 1000
        elif function == IMU and len(payload) == 24:
            self.imu.append((time.monotonic(), struct.unpack("<6f", payload)))
            del self.imu[:-2000]
        elif function == BUTTON and payload == b"\x01\x01" and (self.keys or self.sent):
            self.halt()
            raise Stopped

    def halt(self) -> None:
        """All that have a target stay where they are."""
        if self.sent:  # an order to a limp motor might wake it
            if self.port.fd < 0:
                self.port.open()
            self.port.send(packet(SERVO_BUS, bytes((STOP, len(self.sent), *self.sent))))
            self.sent.clear()
        self.port.note(stopped=True)

    @contextlib.contextmanager
    def acting(self) -> Generator[None]:
        """While motors work: any key stops them."""
        sys.stdout.write("    working -- ANY KEY STOPS\n")
        sys.stdout.flush()
        before = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin, termios.TCSAFLUSH)
        self.keys = True
        try:
            yield
        except KeyboardInterrupt:
            self.halt()
            raise Stopped from None
        finally:
            self.keys = False
            with contextlib.suppress(termios.error):  # the terminal may be gone
                termios.tcsetattr(sys.stdin, termios.TCSAFLUSH, before)

    def line(self, prompt: str, meanwhile: Callable[[], None] | None = None) -> str:
        """One line from the keyboard. The board is listened to meanwhile: for K1, and so that nothing piles up."""
        sys.stdout.write(prompt)
        sys.stdout.flush()
        while b"\n" not in self._typed:
            ready, _, _ = select.select([sys.stdin], [], [], 0)
            if ready:
                self._typed += typed()
            elif self.port.fd < 0:
                time.sleep(0.05)
            else:
                if meanwhile:
                    meanwhile()
                self.wait(0.05)
        first, self._typed = self._typed.split(b"\n", 1)
        text = first.decode("ascii", "replace").strip()
        self.port.note(answer=text, to=prompt.strip())
        return text

    # ---------------------------------------------------------------- questions

    def ask(self, servo: int, question: int) -> tuple[float, int | None]:
        """Seconds until the answer, and the value; None when the servo did not answer twice in a row.

        A good servo leaves about one question in 9,000 open.
        """
        took, value = self.ask_once(servo, question)
        if value is None:
            self.port.note(lost_answer=servo)
            took, value = self.ask_once(servo, question)
        return took, value

    def ask_once(self, servo: int, question: int) -> tuple[float, int | None]:
        sent = self.port.send(packet(SERVO_BUS, bytes((question, servo))))
        return self._answer(servo, question, sent)

    def _answer(self, servo: int, question: int, sent: float) -> tuple[float, int | None]:
        begins = bytes((servo, question))
        answer = self.wait(0.25, lambda p: p[2] == SERVO_BUS and p[4:6] == begins)
        took = time.monotonic() - sent
        if answer is None:
            raise GiveUp("The control board did not answer. Press its button RST if that goes on.")
        value = None
        if answer[6] == 0:
            [value] = struct.unpack(FORMS[question], answer[7:-1])
            if question == POSITION:
                joint = next((j for j in self.joints if j.servo == servo), None)
                if joint:
                    self.where[servo] = time.monotonic(), joint.angle(value)
        return took, value

    def angle(self, joint: Joint) -> float:
        _, value = self.ask(joint.servo, POSITION)
        if value is None:
            raise GiveUp(f"{joint.title} (servo {joint.servo}) does not answer.")
        return joint.angle(value)

    def holding(self, joints: Sequence[Joint]) -> dict[str, bool | None]:
        found: dict[str, bool | None] = {}
        for joint in joints:
            _, value = self.ask(joint.servo, HOLDING)
            found[joint.name] = None if value is None else value != 0
        return found

    def look_who_holds(self) -> dict[str, bool | None]:
        """Of all joints; None: nobody knows, because the servo did not answer. Without supply none can hold."""
        self.holds = True  # until the opposite is known
        states = self.holding(self.joints)
        if None in states.values():
            volts = self.supply()
            if volts is not None and volts < SUPPLY_ON:
                states.update(dict.fromkeys(states, False))
        self.holds = any(value is not False for value in states.values())
        return states

    def supply(self) -> float | None:
        """What the board reports from now on. None: nothing. The first report may have been on its way before."""
        for _ in range(2):
            self.volts = None
            self.wait(3.0, lambda _: self.volts is not None)
        return self.volts

    # ---------------------------------------------------------------- orders

    def move(self, targets: dict[Joint, float], seconds: float) -> float:
        """The only place that sends a joint anywhere. Refuses everything but a small movement from a known place.

        The last target may be sent again: the joint holds it already. A joint found outside its limits may come back,
        in as many steps as it needs, and never goes farther out.
        """
        now, parts = time.monotonic(), b""
        for joint, target in targets.items():
            if self.sent.get(joint.servo) != target:
                taken, here = self.where.get(joint.servo, (-math.inf, 0.0))
                if now - taken > FRESH:
                    raise GiveUp(f"Where {joint.title} stands was not asked just before.")
                if abs(target - here) > LARGEST_STEP + COUNT or seconds < SHORTEST:
                    raise GiveUp(f"{joint.title} would move further than this script allows.")
                if not min(joint.low, here - 2 * COUNT) <= target <= max(joint.high, here + 2 * COUNT):
                    raise GiveUp(f"{joint.title} would leave its limits.")
            parts += struct.pack("<BH", joint.servo, min(max(joint.counts(target), 0), 1000))
        self.holds = True
        self.sent |= {joint.servo: target for joint, target in targets.items()}
        return self.port.send(packet(SERVO_BUS, struct.pack("<BHB", MOVE, round(seconds * 1000), len(targets)) + parts))

    def order(self, what: int, joint: Joint) -> None:
        """LET_GO or HOLD for one servo."""
        self.holds |= what == HOLD
        self.sent.pop(joint.servo, None)
        if what == HOLD:
            self.sent[joint.servo] = math.nan  # it may move, to nobody knows where, and must hear a stop
        self.port.send(packet(SERVO_BUS, bytes((what, joint.servo))))
        self.wait(0.1)

    def take_hold(self, joints: Sequence[Joint]) -> dict[Joint, float]:
        """All hold where they are."""
        targets = {joint: self.angle(joint) for joint in joints}
        self.move(targets, 1.0)
        self.wait(1.2)
        for joint, target in targets.items():
            if abs(self.angle(joint) - target) > LARGEST_STEP:
                raise GiveUp(f"{joint.title} does not stay where it was told to hold.")
        return targets


# ---------------------------------------------------------------- steps


def say(text: str) -> None:
    for line in text.strip().splitlines():
        print("    " + line.strip())


def go(robot: Robot, text: str) -> None:
    """Says what is going to happen and waits for the word."""
    print()
    say(text)
    while True:
        answer = robot.line('    Type "go" to do it, "s" to leave it out: ')
        if answer == "go":
            return
        if answer == "s":
            raise LeftOut("Left out.")
        if answer == "q":
            raise Quit


def yes(robot: Robot, question: str) -> bool:
    while True:
        answer = robot.line(f"    {question} (y/n): ")
        if answer in ("y", "n"):
            return answer == "y"
        if answer == "q":
            raise Quit


def result(robot: Robot, name: str, value: Any, text: str) -> None:
    robot.port.note(result=name, value=value)
    print(f"    => {text}")


def spread(seconds: Sequence[float]) -> dict[str, float]:
    ms = sorted(s * 1000 for s in seconds)
    return {
        "n": len(ms),
        "least": round(ms[0], 2),
        "middle": round(median(ms), 2),
        "p95": round(ms[int(0.95 * (len(ms) - 1))], 2),
        "most": round(ms[-1], 2),
    }


def those(states: dict[str, bool | None], what: bool | None) -> str:
    return ", ".join(name for name, value in states.items() if value is what) or "none"


def ready_to_move(robot: Robot) -> None:
    volts = robot.supply()
    if volts is None or volts < SUPPLY_ON:
        raise GiveUp(f"The servos have no power (the board reports {volts} V).")
    if volts < CHARGED:
        raise GiveUp(f"The battery is too low ({volts} V). Charge it first.")
    for joint in robot.joints:
        _, value = robot.ask(joint.servo, TEMPERATURE)
        if value is not None and value >= joint.warm:
            raise GiveUp(f"{joint.title} is warm ({value} C). Let it cool first.")


def listen(robot: Robot) -> None:
    say("For 5 seconds the script only listens. Nothing is sent, nothing moves.")
    robot.imu.clear()
    before = time.monotonic()
    robot.wait(5.0)
    rate = len(robot.imu) / (time.monotonic() - before)
    result(robot, "volts", robot.volts, f"The board reports {robot.volts} V.")
    result(robot, "imu_rate", round(rate, 1), f"The motion sensor sends {rate:.0f} samples a second.")
    if robot.volts is None:
        raise GiveUp("The board says nothing. Check the USB cable, and whether another program holds the port.")
    if robot.volts < SUPPLY_ON:
        print("    The servos have no power. Switch the robot on at its power switch, then do this step again.")


def questions(robot: Robot) -> None:
    say("Every servo is asked for its values, again and again, for about 10 seconds. Nothing moves.")
    table: dict[str, dict[str, int | None]] = {}
    for joint in robot.joints:
        about = {
            name: robot.ask(joint.servo, question)[1]
            for name, question in (
                ("position", POSITION),
                ("millivolts", VOLTAGE),
                ("temperature", TEMPERATURE),
                ("holding", HOLDING),
                ("offset", OFFSET),
                ("switch_off", SWITCH_OFF),
            )
        }
        table[joint.name] = about
        print(f"    {joint.servo:3} {joint.title:24} " + "  ".join(f"{k} {v}" for k, v in about.items()))
    silent = [name for name, about in table.items() if about["position"] is None]
    result(robot, "servos", table, f"Silent servos: {', '.join(silent) or 'none'}.")
    times: list[float] = []
    for _ in range(100):
        times += [robot.ask(joint.servo, POSITION)[0] for joint in robot.joints if joint.name not in silent]
    if times:
        numbers = spread(times)
        result(robot, "reading_ms", numbers, f"A reading takes {numbers} ms. The design counts on at most 3.5.")
    nobody = next(n for n in range(30, 60) if n not in {j.servo for j in robot.joints})
    numbers = spread([robot.ask_once(nobody, POSITION)[0] for _ in range(20)])
    result(robot, "silent_servo_ms", numbers, f"A servo that is not there costs {numbers} ms.")
    present = [j for j in robot.joints if j.name not in silent][:3]
    order = 0
    for _ in range(20):
        now = robot.port.send(b"".join(packet(SERVO_BUS, bytes((POSITION, j.servo))) for j in present))
        came: list[int] = []

        def note(one: bytes, came: list[int] = came) -> bool:
            if one[2] == SERVO_BUS:
                came.append(one[4])
            return len(came) == len(present)

        robot.wait(0.25, note)
        order += came == [j.servo for j in present]
        robot.port.note(three_at_once=came, seconds=round(time.monotonic() - now, 6))
    result(robot, "answers_in_order", order / 20, f"Three questions at once: answered in order {order} of 20 times.")


def moves_before_an_answer(robot: Robot) -> None:
    go(
        robot,
        """All 24 motors take hold where they are. The legs and the arm may twitch by a few degrees, and stay stiff
        afterward. The body lies safely on its stand, no foot touches anything, hands are away from legs and arm.""",
    )
    ready_to_move(robot)
    with robot.acting():
        targets = robot.take_hold(robot.joints)
        found: dict[int, float] = {}
        last = robot.joints[-1]
        for number in (0, 1, 6, 12, 18, len(robot.joints)):
            times: list[float] = []
            for _ in range(20):
                chosen = robot.joints[:number]
                if chosen:
                    robot.move({j: targets[j] for j in chosen}, SHORTEST)
                times.append(robot.ask(last.servo, POSITION)[0])
                robot.wait(0.02)
            found[number] = median(times)
        held = robot.holding(robot.joints)
    more = found[len(robot.joints)] - found[0]
    each = more / len(robot.joints)
    text = {n: round(s * 1000, 2) for n, s in found.items()}
    result(robot, "answer_after_moves_ms", text, f"An answer asked for after so many targets took (ms): {text}.")
    waits = more > 0.7 * WIRE * len(robot.joints)
    result(
        robot,
        "answer_proves_moves",
        waits,
        f"{each * 1000:.2f} ms for each target; {WIRE * 1000:.2f} were calculated. An answer "
        + (
            "waits for the moves before it, as the design assumes." if waits else "DOES NOT PROVE that moves were done."
        ),
    )
    text = f"Motors that do not hold after a target: {those(held, False)}. Without an answer: {those(held, None)}."
    result(robot, "held_after_target", held, text)


def how_a_servo_moves(robot: Robot) -> None:
    gripper = robot.gripper
    go(robot, "The EMPTY gripper opens or closes by 6 degrees and goes back, three times. Keep fingers out of it.")
    ready_to_move(robot)
    delays: list[float] = []
    ends: list[float] = []
    with robot.acting():
        [home] = robot.take_hold([gripper]).values()
        away = LARGEST_STEP if home + LARGEST_STEP <= gripper.high else -LARGEST_STEP
        for target in (home + away, home) * 3:
            here = robot.angle(gripper)
            # Back again it may stand a dead zone further away than the last target.
            target = min(max(target, here - LARGEST_STEP), here + LARGEST_STEP)
            sent = robot.move({gripper: target}, SHORTEST)
            began = None
            while time.monotonic() - sent < 0.6:
                now = robot.angle(gripper)
                if began is None and abs(now - here) > 1.5 * COUNT:
                    began = time.monotonic() - sent
            if began is not None:
                delays.append(began)
            ends.append(robot.angle(gripper) - target)
    if delays:
        numbers = spread(delays)
        result(robot, "movement_seen_ms", numbers, f"The first movement is seen after {numbers} ms.")
    result(
        robot,
        "end_error_counts",
        [round(e / COUNT, 1) for e in ends],
        f"It ended at most {max(map(abs, ends)) / COUNT:.0f} counts from its target.",
    )
    if not delays:
        print("    The gripper did not move at all. Look at its cable.")


def opening_the_port(robot: Robot) -> None:
    go(
        robot,
        f"""All motors take hold where they are. Then the port is closed and opened {OPENINGS} times, for about a
        minute. If that resets the board, motors may let go: legs and arm would drop. The body lies on its stand, and
        the arm is folded or supported so that it cannot fall far.""",
    )
    ready_to_move(robot)
    lost: list[str] = []
    waits: list[float] = []
    most, resets = 0.0, 0
    with robot.acting():
        before = robot.take_hold(robot.joints)
        should = robot.holding(robot.joints)
        for number in range(OPENINGS):
            robot.port.close()
            time.sleep(0.05)
            opened = robot.port.open()
            first = robot.wait(5.0, lambda _: True)
            waits.append(time.monotonic() - opened)
            again = waits[-1] > 0.3
            if first:
                try:
                    robot.angle(robot.joints[0])
                except GiveUp:  # the first packet was one from before a reset
                    again, first = True, robot.wait(5.0, lambda _: True)
            if first is None:
                raise GiveUp(f"The board is silent since opening {number + 1}. Press its button RST.")
            resets += again
            for joint in robot.joints:
                most = max(most, abs(robot.angle(joint) - before[joint]))
            now = robot.holding(robot.joints)
            lost = [name for name, value in now.items() if {value, should[name]} == {True, False}]
            print(f"\r    opened {number + 1:3} times", end="", flush=True)
            if lost:
                break
    print()
    numbers = spread(waits)
    result(robot, "first_packet_ms", numbers, f"After opening, the first packet came within {numbers} ms.")
    result(robot, "resets", resets, f"The board was silent for more than 0.3 s, as after a reset, {resets} times.")
    result(robot, "moved_most", round(most, 4), f"No joint moved more than {math.degrees(most):.1f} degrees.")
    result(robot, "changed_holding", lost, f"Motors that let go or took hold by it: {', '.join(lost) or 'none'}.")


def letting_go(robot: Robot) -> None:
    gripper = robot.gripper

    def told() -> bool | None:
        return robot.holding([gripper])[gripper.name]

    go(robot, "The EMPTY gripper takes hold where it is.")
    ready_to_move(robot)
    with robot.acting():
        robot.take_hold([gripper])
        after_target = told()
    result(robot, "reports_when_held", after_target, f"After a target it reports: holding {after_target}.")
    stiff = yes(robot, "Push gently at a finger. Does the gripper resist?")

    go(robot, "The gripper is told to let go (order 0x0B). It should become loose; nothing else happens.")
    robot.order(LET_GO, gripper)
    after_0b = told()
    loose = not yes(robot, "Push gently at a finger. Does the gripper resist?")
    result(
        robot,
        "order_0b",
        {"reports": after_0b, "stiff_before": stiff, "loose": loose},
        f"Order 0x0B {'LETS GO' if loose else 'DOES NOT LET GO'}; the servo then reports: holding {after_0b}.",
    )

    robot.line("    Turn the gripper by hand by about 10 degrees. Take your hand away and press Enter. ")
    go(robot, "The gripper is told to hold (order 0x0C). It may jump back to where it was: keep fingers out.")
    with robot.acting():
        here = robot.angle(gripper)
        robot.order(HOLD, gripper)
        robot.wait(0.7)
        jumped, after_0c = robot.angle(gripper) - here, told()
    stiff = yes(robot, "Push gently at a finger. Does the gripper resist?")
    result(
        robot,
        "order_0c",
        {"reports": after_0c, "stiff": stiff, "moved": round(jumped, 4)},
        f"Order 0x0C {'HOLDS' if stiff else 'DOES NOT HOLD'}; it moved by {math.degrees(jumped):.1f} degrees "
        f"and reports: holding {after_0c}.",
    )

    for name, step, text in (
        ("target_where_it_is", 0.0, "It is told to go where it already is"),
        ("target_nearby", LARGEST_STEP, "It is told to go 6 degrees further"),
    ):
        robot.order(LET_GO, gripper)
        robot.line("    The gripper is loose again. Turn it a little by hand, take your hand away and press Enter. ")
        go(robot, f"{text}, in one second, while it is loose. Keep fingers out.")
        with robot.acting():
            here = robot.angle(gripper)
            way = step if here + step <= gripper.high else -step
            sent = robot.move({gripper: here + way}, 1.0)
            path: list[tuple[float, float]] = []
            while time.monotonic() - sent < 1.6:
                path.append((round(time.monotonic() - sent, 3), round(robot.angle(gripper) - here, 4)))
            wakes = told()
        least, most = min(p for _, p in path), max(p for _, p in path)
        result(
            robot,
            name,
            {"wanted": way, "path": path, "holding": wakes},
            f"It then reports: holding {wakes}. It moved between {math.degrees(least):.1f} and "
            f"{math.degrees(most):.1f} degrees from where it was; {math.degrees(way):.1f} were asked for.",
        )


def after_power_on(robot: Robot) -> None:
    go(
        robot,
        """Only if the computer has a supply of its OWN; otherwise leave this out, because the power switch would switch
        the computer off too. You will switch the servos off and on. Legs and arm go limp: hold the arm.""",
    )
    robot.line("    Hold the arm, switch the robot off at its power switch, and press Enter. ")
    volts = robot.supply()
    result(robot, "volts_when_off", volts, f"The board now reports {volts} V.")
    robot.line("    Switch it on again and press Enter. Keep holding the arm. ")
    robot.wait(1.0)
    robot.sent.clear()
    states = robot.look_who_holds()
    text = (
        f"Motors that report holding after power-on: {those(states, True)}. Without an answer: {those(states, None)}."
    )
    result(robot, "holding_after_power_on", states, text)


def squeeze(robot: Robot) -> None:
    gripper = robot.gripper
    go(
        robot,
        """Hold something soft and light, a folded cloth or a piece of foam, between the jaws. The gripper closes
        slowly, a degree at a time, until it feels it, and then presses a little more, up to 6 degrees. Keep fingers
        out.""",
    )
    ready_to_move(robot)
    print("    BUTTON K1 lets the gripper go at any time, also at a question. So does q and Enter.")
    try:
        press(robot)
    except BaseException:  # whatever happened, it must not go on pressing: it may be a finger
        robot.halt()
        robot.order(LET_GO, gripper)
        print("\n    The gripper was told to let go.")
        raise


def press(robot: Robot) -> None:
    gripper = robot.gripper
    found: list[dict[str, Any]] = []
    with robot.acting():
        [target] = robot.take_hold([gripper]).values()
        touched = None
        while target - 0.02 >= gripper.low:
            target -= 0.02
            robot.angle(gripper)
            robot.move({gripper: target}, SHORTEST)
            robot.wait(0.3)
            behind = robot.angle(gripper) - target
            if behind > 5 * COUNT:  # without a load it ends about 3 counts short
                touched = target + behind
                break
        if touched is None:
            raise GiveUp("The gripper closed without meeting anything.")
    result(robot, "touched_at", round(touched, 3), f"It met something at {touched:.2f} rad.")
    for more in (0.03, 0.05, 0.07, 0.09):
        with robot.acting():
            target = max(touched - more, gripper.low, robot.angle(gripper) - LARGEST_STEP)
            robot.move({gripper: target}, SHORTEST)
            robot.wait(2.0)
            behind = robot.angle(gripper) - target
            _, warm = robot.ask(gripper.servo, TEMPERATURE)
        firm = yes(robot, f"Pressing {more} rad beyond the touch. Pull gently at the thing. Does it stay?")
        found.append({"press": more, "behind": round(behind, 3), "temperature": warm, "firm": firm})
        if firm:
            break
    enough = next((f["press"] for f in found if f["firm"]), None)
    result(robot, "squeeze", found, f"Enough to hold it: {enough} rad. The robot file says how much is used.")
    with robot.acting():
        robot.angle(gripper)
        robot.move({gripper: min(robot.where[gripper.servo][1] + LARGEST_STEP, gripper.high)}, 0.5)
        robot.wait(0.6)


def let_all_go(robot: Robot) -> None:
    legs = [j for j in robot.joints if j.group == "legs"]
    rest = [j for j in robot.joints if j.group != "legs"]
    go(robot, "All LEGS go limp and hang down. The body lies on its stand.")
    for joint in legs:
        robot.order(LET_GO, joint)
    go(robot, "The ARM goes limp. HOLD IT NOW with one hand, and lay it down gently afterward.")
    for joint in reversed(rest):  # the hand first, the shoulder last
        robot.order(LET_GO, joint)
    states = robot.look_who_holds()
    text = f"Motors that still hold: {those(states, True)}. Without an answer: {those(states, None)}."
    result(robot, "all_limp", not robot.holds, text)
    if robot.holds:
        raise GiveUp(
            "A motor that holds would work against your hand, and one that does not answer MAY HOLD. "
            "Support the arm and switch the servos off, or look at the step before."
        )


def ranges(robot: Robot, folder: Path, axes: Sequence[str]) -> None:
    """Trial 12. No order is sent after all motors are limp."""
    say("The true range of every joint, measured by hand, with all motors limp. This makes the file calibration.toml.")
    let_all_go(robot)
    zero_too = yes(robot, "Measure the zero points too? That needs the drawn zero pose at hand, exact to a degree.")
    path = folder / "calibration.toml"
    found: dict[str, Any] = {"joint": {}}
    if path.exists():  # what is not measured again stays
        try:
            found |= tomllib.loads(path.read_text(encoding="ascii"))
        except ValueError as error:
            raise GiveUp(f"{path} cannot be read: {error}. Correct it or move it away.") from None
        kept = path.with_name(time.strftime("calibration-before-%Y%m%dT%H%M%SZ.toml", time.gmtime()))
        shutil.copy2(path, kept)
        print(f"    {path} is continued: {len(found['joint'])} joints are in it. A copy is {kept.name}.")

    def store() -> None:  # after each joint, so that an interruption costs only one
        tables = {f"joint.{name}": about for name, about in found["joint"].items()}
        if "tilt" in found:
            tables["tilt"] = found["tilt"]
        lines = ["format = 1"]
        for name, about in tables.items():
            lines += [f"[{name}]", *(f"{key} = {value}" for key, value in about.items())]
        new = path.with_suffix(".new")
        with new.open("w", encoding="ascii") as file:
            file.write("\n".join(lines) + "\n")
            file.flush()
            os.fsync(file.fileno())
        new.replace(path)

    for joint in robot.joints:
        try:
            about = one_range(robot, joint, zero_too)
        except GiveUp as reason:
            print(f"\n    {reason} It is NOT calibrated.")
            if found["joint"].pop(joint.name, None):  # the earlier numbers are in doubt too
                store()
            continue
        if about:
            found["joint"][joint.name] = about
            store()
    tilt = level(robot, axes)
    if tilt:
        found["tilt"] = tilt
    store()
    number = len(found["joint"])
    result(robot, "calibration", str(path), f"{number} of {len(robot.joints)} joints are in {path}.")
    print("    It counts once it is copied to /var/lib/rospider/web/calibration.toml and the programs are restarted.")


def one_range(robot: Robot, joint: Joint, zero_too: bool) -> dict[str, Any]:
    """Its values for calibration.toml; none when it was left out."""
    low, high = math.inf, -math.inf

    def look() -> None:
        nonlocal low, high
        now = robot.angle(joint)
        low, high = min(low, now), max(high, now)
        text = f"now {math.degrees(now):7.1f}   {math.degrees(low):7.1f} to {math.degrees(high):6.1f} degrees"
        print(f"\r    {text}  ", end="", flush=True)

    print(f"\n  {joint.title} (servo {joint.servo})")
    print("    Turn it slowly by hand to both ends, without force and without pinching a cable.")
    look()
    print()
    if robot.line('    Press Enter when done, "s" to leave this joint out.\n', look) == "s":
        return {}
    zero = 0.0
    if zero_too:
        robot.line("    Now bring it into the drawn zero pose and press Enter. ")
        zero = robot.angle(joint)
    _, offset = robot.ask(joint.servo, OFFSET)
    about = {"low": round(low, 4), "high": round(high, 4), "zero": round(zero, 4), "offset": offset}
    result(robot, f"range_{joint.name}", about, f"{joint.title}: {about}")
    if abs(zero) > joint.zero_within:
        print("    The horn may sit one tooth off, or the pose was not exact. Look at it, then measure it again.")
        raise GiveUp(f"Its zero point is more than {joint.zero_within} rad off.")
    least, most = max(low - zero + MARGIN, joint.low), min(high - zero - MARGIN, joint.high)
    if least >= most:
        raise GiveUp("It was hardly turned.")
    found: dict[str, Any] = {"range": [round(least, 4), round(most, 4)], "zero": round(zero, 4)}
    return found | ({"offset": offset} if offset is not None else {})


def level(robot: Robot, axes: Sequence[str]) -> dict[str, list[float]]:
    """What the motion sensor shows at rest on level ground, turned into the axes of the body."""
    print()
    if not yes(robot, "Tilt sensor: can you set the robot on LEVEL ground now, motors limp, and leave it alone?"):
        return {}
    robot.line("    Set it down, take your hands away and press Enter. ")
    robot.imu.clear()
    robot.wait(5.0)
    if len(robot.imu) < 100:
        print("    The motion sensor sent too little, so the tilt was NOT measured.")
        return {}
    columns = list(zip(*(sample for _, sample in robot.imu), strict=True))
    if max(max(c) - min(c) for c in columns[:3]) > 0.2:
        print("    The robot was moving, so the tilt was NOT measured.")
        return {}
    means = [sum(c) / len(c) for c in columns]

    def body(values: Sequence[float], factor: float) -> list[float]:
        return [round((-1 if a[0] == "-" else 1) * values["xyz".index(a[-1])] * factor, 4) for a in axes]

    acceleration, turn = body(means[:3], GRAVITY), body(means[3:], math.radians(1))
    result(robot, "tilt", [acceleration, turn], f"At rest: {acceleration} m/s2, {turn} rad/s.")
    off = math.degrees(math.atan2(math.hypot(*acceleration[:2]), acceleration[2]))
    if off > LEVEL_WITHIN:
        print(f"    That is {off:.0f} degrees from level: too much for the ground. The tilt was NOT measured.")
        return {}
    return {"acceleration": acceleration, "turn": turn}


# ---------------------------------------------------------------- program


def software_runs(folder: Path = Path("/run/rospider")) -> bool:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        try:
            probe.connect(str(folder / "guard/watch.sock"))
        except PermissionError:
            return True
        except OSError:
            return False
    return True


def may_begin() -> bool:
    """Whether a person can stop the script and the port is free. If not, it was said why."""
    if not sys.stdin.isatty():
        print("This script needs a keyboard. Over SSH, use: ssh -t")
        return False
    if "SSH_CONNECTION" in os.environ and "TMUX" not in os.environ:
        print(
            "CAUTION: when this connection drops, the script ends while motors may hold. Better start it inside tmux."
        )
    if software_runs():
        print("The robot's software is running and holds the port. First: systemctl stop rospider-guard")
        return False
    return True


def load(path: Path) -> tuple[list[Joint], list[str]]:
    robot = json.loads(path.read_text(encoding="utf-8"))
    joints = [
        Joint(
            name=j["name"],
            title=j["title"],
            group=j["group"],
            servo=j["wire"]["servo"],
            zero_count=j["wire"]["zero_count"],
            direction=j["wire"]["direction"],
            low=j["limits"][0],
            high=j["limits"][1],
            zero_within=j["zero_within"],
            warm=j["temperature"]["warn"],
        )
        for j in robot["joint"]
    ]
    return joints, robot["device"]["board"]["imu_axes"]


def main() -> int:
    here = Path(__file__).resolve().parents
    parser = argparse.ArgumentParser(description="First contact with a real ROSpider on a stand, one step at a time.")
    parser.add_argument("--port", default="/dev/rospider/board")
    parser.add_argument("--robot", type=Path, default=here[2] / "robots/rospider/robot.json" if len(here) > 2 else None)
    parser.add_argument("--out", type=Path, default=Path("first-contact"), help="folder for the files (first-contact)")
    given = parser.parse_args()
    if not may_begin():
        return 2
    joints, axes = load(given.robot)
    given.out.mkdir(parents=True, exist_ok=True)
    log = given.out / time.strftime("first-contact-%Y%m%dT%H%M%SZ.jsonl", time.gmtime())
    port = Port(given.port, log)
    robot = Robot(port, joints)
    port.note(clock="monotonic", boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip(), day=time.time())
    steps: list[tuple[str, Callable[[], None]]] = [
        ("Listen to the control board", lambda: listen(robot)),
        ("Trial 1a: how long answers take", lambda: questions(robot)),
        ("Trial 1b: does an answer prove that earlier moves were done", lambda: moves_before_an_answer(robot)),
        ("Trial 1c: how a servo moves", lambda: how_a_servo_moves(robot)),
        (f"Trial 2: open the port {OPENINGS} times", lambda: opening_the_port(robot)),
        ("Trial 3a: letting go and taking hold, on the empty gripper", lambda: letting_go(robot)),
        ("Trial 3b: how firmly the gripper presses", lambda: squeeze(robot)),
        ("Trial 3c: a servo just after power-on", lambda: after_power_on(robot)),
        ("Trial 12: ranges by hand", lambda: ranges(robot, given.out, axes)),
    ]
    print("First contact with a real ROSpider, one step at a time. Nothing moves before you typed the word go.")
    print("The body lies on a stand, all feet in the air. Keep one hand near the power switch.")
    print("While motors work, ANY KEY stops. Button K1 stops at any time. Everything is written to", log)
    try:
        port.open()
    except OSError as error:
        print(f"{given.port} cannot be opened: {error.strerror}. Another program may hold it.")
        return 1
    number, code = 0, 0
    stopped = "\n    STOPPED. The motors were told to stay where they are. You can do the step again."
    may_hold = "MOTORS MAY STILL HOLD: support the arm, then switch the robot off at its power switch."
    for one in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(one, ended_from_outside)
    signal.signal(signal.SIGINT, signal.default_int_handler)  # started in the background, a program ignores Ctrl-C
    try:
        while number < len(steps):
            name, step = steps[number]
            print(f"\nStep {number + 1} of {len(steps)}. {name}")
            try:
                answer = robot.line('  Enter: begin.  "s": next step.  A number: go to that step.  "q": end. ')
            except Stopped:
                print(stopped)
                continue
            if answer == "q":
                break
            if answer.isdigit() and 1 <= int(answer) <= len(steps):
                number = int(answer) - 1
                continue
            if answer not in ("", "s"):
                continue
            if answer == "":
                port.note(step=name)
                try:
                    step()
                except Stopped:
                    print(stopped)
                    port.flush()
                    continue
                except GiveUp as reason:
                    port.note(gave_up=str(reason))
                    print(f"\n    {reason}")
                    if port.fd < 0:
                        port.open()
                port.flush()
            number += 1
        if robot.holds:
            print("\nSome motors still hold and get warm.")
            try:
                let_all_go(robot)
            except (GiveUp, Stopped) as reason:
                port.note(gave_up=str(reason))
                print(f"\n{reason}\n{may_hold}")
                code = 1
    except (Quit, KeyboardInterrupt, termios.error):
        robot.halt()
        print("\nEnded." + (f" {may_hold}" if robot.holds else ""))
        code = 1 if robot.holds else 0
    except OSError as error:
        if not os.isatty(1):  # it was the terminal that failed, in the middle of a sentence
            terminal_lost()
        with contextlib.suppress(OSError, GiveUp):
            robot.halt()
        print(f"\nThe serial port failed: {error.strerror}. {may_hold}")
        code = 1
    finally:
        port.close()
        port.flush()
    print(f"\nAll packets and results are in {log}")
    return code


if __name__ == "__main__":
    sys.exit(main())
