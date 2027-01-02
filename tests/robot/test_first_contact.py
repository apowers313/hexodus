"""The script for the first contact with the real robot, played against the simulated board by a simulated person."""

import contextlib
import importlib.util
import json
import math
import os
import select
import signal
import statistics
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from hexodus_robot import robotfile, settings
from hexodus_robot.settings import CalibrationFile, OwnerFile
from hexodus_robot.sim.board import NO_ANSWER
from hexodus_robot.sim.hardware import Hardware
from hexodus_robot.tomlfile import TomlFile
from patience import HANG, until

SCRIPT = Path(__file__).with_name("first_contact.py")
ROBOT = robotfile.load_robot("rospider")
JOINED = settings.combine(
    ROBOT, OwnerFile(format=1, robot="rospider", board="laptop", power="lipo-3s"), CalibrationFile(format=1)
)
LISTEN, QUESTIONS, BACKLOG, MOVES, OPENING, LETTING_GO, SQUEEZE, POWER_ON, RANGES = range(1, 10)


@pytest.fixture
def hardware(tmp_path: Path) -> Iterator[Hardware]:
    hardware = Hardware(ROBOT, robotfile.urdf_text("rospider"), JOINED, tmp_path, physics=False)
    hardware.start()
    yield hardware
    hardware.close()


class Person:
    """Reads what the script says and types."""

    def __init__(self, hardware: Hardware, folder: Path, *script: str) -> None:
        self.hardware, self.out = hardware, folder / "files"
        self._fd, other = os.openpty()
        # The system's own Python: the script must run where nothing is installed. Ctrl-C is ignored at its start, as in
        # a program that a script starts in the background.
        self._process = subprocess.Popen(
            [
                *("sh", "-c", 'trap "" INT; exec "$@"', "sh"),
                "/usr/bin/python3",
                "-I",
                *(script or [str(SCRIPT)]),
                "--port",
                str(hardware.board_path),
                "--out",
                str(self.out),
            ],
            stdin=other,
            stdout=other,
            stderr=other,
        )
        os.close(other)
        self.text = ""  # everything it said
        self._seen = 0

    def until(self, *words: str) -> str:
        """Reads on until one of the words is said, and returns that word."""
        while True:
            places = [(at, word) for word in words if (at := self.text.find(word, self._seen)) >= 0]
            if places:
                at, word = min(places)
                self._seen = at + len(word)
                return word
            ready = select.select([self._fd], [], [], HANG)[0]
            assert ready, f"never said {words}; it said:\n{self.text[-3000:]}"
            try:
                data = os.read(self._fd, 65536)
            except OSError:  # it has ended
                raise AssertionError(f"ended before {words}:\n{self.text[-3000:]}") from None
            self.text += data.decode("ascii").replace("\r\n", "\n")

    def asks(self, times: int) -> None:
        """Waits until the script has asked the servos so often."""
        before = self.hardware.board.counts["reads"]
        until(lambda: self.hardware.board.counts["reads"] > before + times)

    def type(self, text: str) -> None:
        os.write(self._fd, text.encode())

    def begin(self, step: int) -> None:
        self.until('"q": end. ')
        self.type(f"{step}\n")
        self.until(f"Step {step} of 9", '"q": end. ')
        self.until('"q": end. ')
        self.type("\n")

    def go(self) -> None:
        self.until('"s" to leave it out: ')
        self.type("go\n")

    def answer(self, question: str, text: str = "") -> None:
        self.until(question)
        self.type(text + "\n")

    def finish(self) -> dict[str, Any]:
        """Ends the script as intended; the motors go limp first. Returns the results in the file."""
        last = "All packets and results are in"
        while (said := self.until('"q": end. ', '"s" to leave it out: ', last)) != last:
            self.type("go\n" if "leave" in said else "q\n")
        assert self._process.wait(HANG) == 0
        with self.hardware.lock:
            assert not self.hardware.board.judge.violations
            assert not self.hardware.body.servos.on.any()
        return {line["result"]: line["value"] for line in self.lines() if "result" in line}

    def lines(self) -> list[dict[str, Any]]:
        [file] = self.out.glob("*.jsonl")
        return [json.loads(line) for line in file.read_text("ascii").splitlines()]

    def turn(self, joint: str, angle: float) -> None:
        """By hand, a limp joint."""
        with self.hardware.lock:
            servos = self.hardware.body.servos
            i = servos.names.index(joint)
            assert not servos.on[i], f"{joint} is not limp"
            servos.angle[i] = angle

    def ends(self) -> int:
        """Waits for the end that comes without a goodbye. Returns the exit code."""
        while True:
            try:
                self.text += os.read(self._fd, 65536).decode("ascii").replace("\r\n", "\n")
            except OSError:
                return self._process.wait(HANG)

    def signal(self, number: int) -> None:
        self._process.send_signal(number)

    def hang_up(self) -> int:
        """The terminal is gone, without a word. Returns the exit code."""
        os.close(self._fd)
        self._fd = -1
        return self._process.wait(HANG)

    def close(self) -> None:
        if self._process.poll() is None:
            self._process.kill()
            self._process.wait()
        if self._fd >= 0:
            os.close(self._fd)


@pytest.fixture
def person(hardware: Hardware, tmp_path: Path) -> Iterator[Person]:
    person = Person(hardware, tmp_path)
    yield person
    person.close()


def answered_in(person: Person) -> float:
    """The middle time in ms from a packet to the next answer of a servo, in the file."""
    found, asked = list[float](), 0.0
    for line in person.lines():
        if "out" in line:
            asked = line["t"]
        elif asked and bytes.fromhex(line.get("in", ""))[2:3] == b"\x05":
            found.append(1000 * (line["t"] - asked))
            asked = 0.0
    return statistics.median(found)


def moves(hardware: Hardware) -> int:
    with hardware.lock:
        return hardware.board.counts["moves"]


@pytest.mark.slow
def test_listening_and_questions_move_nothing(person: Person, hardware: Hardware) -> None:
    person.begin(LISTEN)
    person.until("Step 2 of 9")
    person.until('"q": end. ')
    person.type("\n")
    person.until("Step 3 of 9")
    assert moves(hardware) == 0
    found = person.finish()
    assert found["volts"] == pytest.approx(hardware.board.full, abs=0.1)
    assert 100 < found["imu_rate"] < 125
    assert found["servos"]["gripper"]["position"] == 500
    assert found["servos"]["gripper"]["holding"] == 0
    assert found["reading_ms"]["n"] == 2400
    # 2.05 and 6 ms on a robot. A computer that is late adds to both, as the file of all packets shows.
    assert found["reading_ms"]["middle"] == pytest.approx(answered_in(person), rel=0.2) and answered_in(person) > 1.9
    assert found["silent_servo_ms"]["middle"] == pytest.approx(1000 * NO_ANSWER, rel=0.2)
    assert found["answers_in_order"] == 1
    packets = [line for line in person.lines() if "in" in line or "out" in line]
    assert packets == sorted(packets, key=lambda line: line["t"])
    again = sum("lost_answer" in line for line in person.lines())
    assert sum("out" in line for line in packets) == 24 * 6 + 2400 + 20 + 20 + again


def test_moves_before_an_answer(person: Person, hardware: Hardware) -> None:
    person.begin(BACKLOG)
    person.until('"s" to leave it out: ')
    person.type("yes\n")
    person.until('"s" to leave it out: ')
    assert moves(hardware) == 0  # it waits for the word
    person.type("go\n")
    found = person.finish()
    assert found["answer_proves_moves"] is True
    assert found["answer_after_moves_ms"]["24"] > 23.9 + 1.9  # their way over the wire, and that of an answer
    assert all(found["held_after_target"].values())
    assert found["all_limp"] is True


def test_how_a_servo_moves(person: Person) -> None:
    person.begin(MOVES)
    person.go()
    found = person.finish()
    assert found["movement_seen_ms"]["n"] == 6
    assert found["movement_seen_ms"]["middle"] > 25
    assert max(abs(e) for e in found["end_error_counts"]) <= 5


@pytest.mark.slow
def test_the_port_a_hundred_times_though_answers_get_lost(person: Person, hardware: Hardware) -> None:
    hardware.board.unanswered = 0.001  # about nine times as many as on a robot: two or three of 2,400
    person.begin(OPENING)
    person.go()
    person.until("Motors that let go")
    found = person.finish()
    assert found["first_packet_ms"]["n"] == 100
    assert (found["resets"], found["changed_holding"]) == (0, [])
    assert sum("opened" in line for line in person.lines()) == 101


def test_a_reset_by_opening_is_seen(person: Person, hardware: Hardware) -> None:
    person.begin(OPENING)
    person.go()
    person.until("opened   3 times")
    with hardware.lock:
        hardware.board.reset()
        hardware.board.servos.power(False)  # and it switches the servos off for a moment
        hardware.board.judge.all_limp()
        hardware.board.servos.power(True)
    person.until("Motors that let go")
    found = person.finish()
    assert found["resets"] == 1
    assert len(found["changed_holding"]) == 24


@pytest.mark.slow
def test_letting_go_and_taking_hold(person: Person) -> None:
    person.begin(LETTING_GO)
    person.go()
    person.answer("(y/n): ", "y")
    person.go()
    person.answer("(y/n): ", "n")
    person.until("press Enter. ")
    person.turn("gripper", 0.2)
    person.type("\n")
    person.go()
    person.answer("(y/n): ", "y")
    for angle in (0.3, 0.1):
        person.until("press Enter. ")
        person.turn("gripper", angle)
        person.type("\n")
        person.go()
    found = person.finish()
    assert found["reports_when_held"] is True
    assert found["order_0b"] == {"reports": False, "stiff_before": True, "loose": True}
    assert found["order_0c"] == {"reports": True, "stiff": True, "moved": 0}
    assert found["target_where_it_is"]["holding"] is True
    assert max(abs(p) for _, p in found["target_where_it_is"]["path"]) < 0.01
    assert found["target_nearby"]["path"][-1][1] == pytest.approx(0.1, abs=0.02)


@pytest.mark.slow
def test_squeezing(person: Person, hardware: Hardware) -> None:
    hardware.fault("joint-blocked", "gripper")  # by the cloth between the jaws
    person.begin(SQUEEZE)
    person.go()
    person.answer("(y/n): ", "n")
    person.answer("(y/n): ", "y")
    found = person.finish()
    assert found["touched_at"] == pytest.approx(0, abs=0.01)
    assert [s["press"] for s in found["squeeze"]] == [0.03, 0.05]
    assert [s["behind"] for s in found["squeeze"]] == pytest.approx([0.03, 0.05], abs=0.005)


def test_after_power_on(person: Person, hardware: Hardware) -> None:
    person.begin(POWER_ON)
    person.go()
    person.until("press Enter. ")
    with hardware.lock:
        hardware.board.switch(False)
    person.type("\n")
    person.until("Switch it on again and press Enter. ")
    with hardware.lock:
        hardware.board.switch(True)
    person.type("\n")
    found = person.finish()
    assert found["volts_when_off"] == pytest.approx(3.41)
    assert not any(found["holding_after_power_on"].values())


@pytest.mark.slow
def test_ranges_by_hand(person: Person, tmp_path: Path) -> None:
    person.begin(RANGES)
    person.go()
    person.go()
    person.answer("Measure the zero points too?", "y")
    first, second, third = ROBOT.joint[:3]
    person.turn(third.name, 0.0)  # before the script reads it: on the way there from lying it would count as turned
    for joint, low, high, zero in (
        (first, first.limits[0] - 0.1, 0.2, 0.01),  # turns further than the robot file allows
        (second, -0.3, 0.25, 0.1),  # its horn sits wrong
        (third, 0.0, 0.0, 0.0),  # not turned
    ):
        person.until(f"{joint.title} (servo {joint.wire['servo']})")
        for angle in (low, high):
            person.turn(joint.name, angle)
            person.asks(24)
        person.answer("leave this joint out.")
        person.until("zero pose and press Enter. ")
        person.turn(joint.name, zero)
        person.type("\n")
    for _ in ROBOT.joint[3:]:
        person.answer("leave this joint out.", "s")
    person.answer("leave it alone?", "y")
    person.answer("press Enter. ")
    person.until("joints are in")
    person.finish()

    file = person.out / "calibration.toml"
    measured = TomlFile(file).read(CalibrationFile)
    assert list(measured.joint) == [first.name]
    assert not settings.check_calibration(ROBOT, measured)
    own = measured.joint[first.name]
    assert own.range == pytest.approx((first.limits[0], 0.2 - 0.01 - 0.03), abs=0.005)
    assert own.zero == pytest.approx(0.01, abs=0.0025)
    assert own.offset == person.hardware.body.servos.offset[0]
    assert measured.tilt
    assert measured.tilt.acceleration == pytest.approx((0.15, -0.10, 9.807), abs=0.02)
    assert measured.tilt.turn == pytest.approx((-0.06, 0.04, -0.01), abs=0.002)


def key(person: Person) -> None:
    person.type("x")


def button(person: Person) -> None:
    person.hardware.press(1)


@pytest.mark.parametrize("stop", [key, button])
def test_a_key_or_the_button_stops(person: Person, hardware: Hardware, stop: Callable[[Person], None]) -> None:
    person.begin(MOVES)
    person.go()
    person.until("ANY KEY STOPS")
    until(lambda: moves(hardware) >= 2)
    stop(person)
    person.until("STOPPED")
    sent = moves(hardware)
    stopped = hardware.board.now
    until(lambda: hardware.board.now > stopped + 0.1)
    here = hardware.angle("gripper")
    until(lambda: hardware.board.now > stopped + 0.6)
    assert (moves(hardware), hardware.angle("gripper")) == (sent, here)
    person.finish()


def holding(hardware: Hardware) -> int:
    with hardware.lock:
        return int(hardware.body.servos.on.sum())


def stops(person: Person) -> int:
    """Orders to stay where they are, in the file of an ended script."""
    return sum(line.get("out", "").startswith("aa5505") and line["out"][8:10] == "03" for line in person.lines())


@pytest.mark.parametrize("silent", ["at the end", "before the ranges"])
def test_a_motor_that_does_not_answer_may_hold(person: Person, hardware: Hardware, silent: str) -> None:
    person.begin(BACKLOG)
    person.go()
    person.until("Motors that do not hold after a target: none. Without an answer: none.")
    hardware.fault("servo-silent", "gripper")
    if silent == "at the end":
        person.answer('"q": end. ', "q")
    else:
        person.begin(RANGES)
    person.go()
    person.go()
    person.until("Motors that still hold: none. Without an answer: gripper.")
    person.until("MAY HOLD")
    assert holding(hardware) == 1
    if silent == "at the end":
        assert person.ends() == 1
        assert "MOTORS MAY STILL HOLD" in person.text
    else:
        hardware.clear("servo-silent", "gripper")
        person.finish()
        assert "Turn it slowly by hand" not in person.text


def test_without_supply_no_motor_holds(person: Person, hardware: Hardware) -> None:
    person.begin(BACKLOG)
    person.go()
    person.until("Motors that do not hold after a target")
    with hardware.lock:
        hardware.board.switch(False)
    assert person.finish()["all_limp"] is True


@pytest.mark.parametrize("how", ["button", "q", "Ctrl-C"])
def test_the_gripper_stops_pressing_at_a_question(person: Person, hardware: Hardware, how: str) -> None:
    hardware.fault("joint-blocked", "gripper")  # by a finger
    person.begin(SQUEEZE)
    person.go()
    person.until("Does it stay? (y/n): ")
    assert holding(hardware) == 1
    match how:
        case "button":
            hardware.press(1)
        case "q":
            person.type("q\n")
        case _:
            person.signal(signal.SIGINT)
    person.until("told to let go")
    assert holding(hardware) == 0
    if how == "button":
        person.until("STOPPED")
        person.finish()
    else:
        person.ends()
    assert stops(person) == 1


def test_the_button_stops_while_the_menu_waits(person: Person, hardware: Hardware) -> None:
    person.begin(BACKLOG)
    person.go()
    person.until("Step 4 of 9", '"q": end. ')
    person.until('"q": end. ')
    hardware.press(1)
    person.until("STOPPED")
    person.finish()
    assert stops(person) == 1


@pytest.mark.parametrize("how", ["SIGHUP", "SIGTERM", "no terminal"])
@pytest.mark.parametrize("when", ["moving", "waiting"])
def test_an_end_from_outside_stops_the_motors(person: Person, hardware: Hardware, how: str, when: str) -> None:
    person.begin(BACKLOG)
    person.go()
    person.until("ANY KEY STOPS" if when == "moving" else "Motors that do not hold after a target")
    until(lambda: moves(hardware) >= 1)
    if how == "no terminal":
        code = person.hang_up()
    else:
        person.signal(getattr(signal, how))
        code = person.ends()
    assert code == 1
    assert stops(person) == 1
    lines = person.lines()  # every one is whole
    assert any("stopped" in line for line in lines)
    assert "closed" in lines[-1]
    if how == "SIGTERM":
        assert "MOTORS MAY STILL HOLD" in person.text


def test_nothing_moves_without_supply(person: Person, hardware: Hardware) -> None:
    with hardware.lock:
        hardware.board.switch(False)
    person.begin(BACKLOG)
    person.go()
    person.until("The servos have no power")
    assert moves(hardware) == 0
    person.finish()


@pytest.fixture(scope="module")
def script() -> Any:
    """The script as a module, for what needs no robot."""
    spec = importlib.util.spec_from_file_location("first_contact", SCRIPT)
    assert spec and spec.loader
    module: Any = importlib.util.module_from_spec(spec)
    sys.modules["first_contact"] = module
    spec.loader.exec_module(module)
    return module


def test_a_second_calibration_goes_on_with_the_first(
    script: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    joints, axes = script.load(ROBOT_JSON)

    def nothing(*_: object) -> None:
        pass

    monkeypatch.setattr(script, "let_all_go", nothing)
    monkeypatch.setattr(script, "yes", nothing)
    port = script.Port("", tmp_path / "log")
    request.addfinalizer(port.log.close)
    robot = script.Robot(port, joints)
    file = tmp_path / "calibration.toml"

    def measure(high: float, measured: list[str], bad: str = "", quits: bool = False, tilt: bool = False) -> None:
        def one_range(_: Any, joint: Any, __: bool) -> dict[str, Any]:
            if joint.name == bad:
                raise script.GiveUp("Its zero point is off.")
            if joint.name in measured:
                return {"range": [-0.1, high], "zero": 0.0, "offset": 3}
            if quits:
                raise script.Quit
            return {}

        flat = {"acceleration": [0.0, 0.0, 9.8], "turn": [0.0, 0.0, 0.0]}

        def level(*_: object) -> dict[str, Any]:
            return flat if tilt else {}

        monkeypatch.setattr(script, "one_range", one_range)
        monkeypatch.setattr(script, "level", level)
        with contextlib.suppress(script.Quit):
            script.ranges(robot, tmp_path, axes)

    names = [j.name for j in joints]
    measure(0.1, names[:23], tilt=True)
    measure(0.2, names[:1], quits=True)
    measure(0.3, names[23:], bad=names[1])
    found = TomlFile(file).read(CalibrationFile)
    assert not settings.check_calibration(ROBOT, found)
    assert {n: j.range[1] for n, j in found.joint.items()} == (
        {names[0]: 0.2} | dict.fromkeys(names[2:23], 0.1) | {names[23]: 0.3}
    )
    assert found.tilt
    assert list(tmp_path.glob("calibration-before-*.toml"))
    file.write_text("[joint.x\n")
    with pytest.raises(script.GiveUp, match="cannot be read"):
        script.ranges(robot, tmp_path, axes)
    assert file.read_text() == "[joint.x\n"


@pytest.mark.parametrize(("degrees", "level"), [(3, True), (45, False)])
def test_the_tilt_sensor_is_not_measured_on_a_slope(
    script: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, degrees: float, level: bool
) -> None:
    joints, axes = script.load(ROBOT_JSON)
    port = script.Port("", tmp_path / "log")
    robot = script.Robot(port, joints)
    sample = (math.sin(math.radians(degrees)), 0.0, math.cos(math.radians(degrees)), 0.0, 0.0, 0.0)

    def wait(_: float) -> None:
        robot.imu.extend([(0.0, sample)] * 200)

    def yes(*_: object) -> bool:
        return True

    def line(*_: object) -> str:
        return ""

    monkeypatch.setattr(script, "yes", yes)
    monkeypatch.setattr(robot, "line", line)
    monkeypatch.setattr(robot, "wait", wait)
    assert bool(script.level(robot, axes)) == level
    port.log.close()


def test_a_large_movement_is_refused(script: Any) -> None:
    """The one function that sends targets, asked for too much."""
    joints, axes = script.load(ROBOT_JSON)
    assert axes == ["y", "-x", "z"]
    robot = script.Robot(None, joints)  # without a port: anything sent would fail
    with pytest.raises(script.GiveUp, match="not asked just before"):
        robot.move({robot.gripper: 0.0}, 0.1)
    robot.where[robot.gripper.servo] = time.monotonic(), 0.0
    with pytest.raises(script.GiveUp, match="further"):
        robot.move({robot.gripper: 0.2}, 0.1)
    robot.where[robot.gripper.servo] = time.monotonic(), 1.18
    with pytest.raises(script.GiveUp, match="limits"):
        robot.move({robot.gripper: 1.26}, 0.1)
    robot.where[robot.gripper.servo] = time.monotonic(), 1.34  # found outside: it may only come back
    with pytest.raises(script.GiveUp, match="limits"):
        robot.move({robot.gripper: 1.39}, 0.1)
    with pytest.raises(AttributeError):  # allowed, and there is no port
        robot.move({robot.gripper: 1.29}, 0.1)


ROBOT_JSON = SCRIPT.parents[2] / "robots/rospider/robot.json"
