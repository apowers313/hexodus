"""The compiled guard as a program: against the simulated board, and its words against the messages of the contracts."""

import contextlib
import json
import os
import signal
import socket
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from hexodus.wire import clock
from hexodus.wire.lines import BlockingLines
from hexodus.wire.messages import parse
from patience import HANG, until
from rospider_os import paths
from rospider_os.sim import Simulation


def _guard() -> Path | None:
    try:
        return paths.guard_program()
    except FileNotFoundError:
        return None


GUARD = _guard()
WALK = {"velocity": [0.1, 0.0, 0.0]}
pytestmark = pytest.mark.skipif(GUARD is None, reason="the guard is not built: tools/check cpp")


class Page:
    """A page, as the web program speaks for it."""

    def __init__(self, robot: Simulation) -> None:
        self.robot = robot
        self.lines = BlockingLines(robot.run / "guard/web.sock")
        self.lease = ""
        self.round = 0
        self.state: dict[str, Any] = {}
        self.results: dict[int, dict[str, Any]] = {}
        self.number = 0
        self.tell("hello", kind="page", name="Laptop")

    def close(self) -> None:
        self.lines.close()

    def tell(self, t: str, **more: Any) -> int:
        self.number += 1
        message = {"t": t, "v": 1, "id": self.number} | more
        if t in {"take", "arm", "keep", "wish", "stand", "lie_down", "clear_stop"}:
            message.setdefault("seen", self.round)
        if t in {"arm", "keep", "wish", "stand"}:
            message.setdefault("lease", self.lease)
        self.lines.send(json.dumps(message).encode() + b"\n")
        return self.number

    def hear(self, seconds: float = 0.02) -> None:
        for line in self.lines.wait(seconds):
            message = parse("web.sock.out", line, exact=True).model_dump(exclude_unset=True)
            self.round = max(self.round, message.get("round", 0))
            if message["t"] == "state":
                self.state = message
            elif message["t"] == "result" and "id" in message:
                self.results[message["id"]] = message

    def ask(self, t: str, **more: Any) -> dict[str, Any]:
        number = self.tell(t, **more)
        self.until(lambda: number in self.results)
        return self.results[number]

    def until(self, true: Callable[[], object], **wish: Any) -> None:
        """Meanwhile sends `keep`, or the wish given."""
        end = time.monotonic() + HANG
        sent = 0.0
        while not true():
            assert time.monotonic() < end, self.state
            if self.lease and time.monotonic() - sent > 0.05:
                sent = time.monotonic()
                self.tell("wish" if wish else "keep", **wish)
            self.hear()

    def rest(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        self.until(lambda: time.monotonic() > end)

    def walk(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        self.until(lambda: time.monotonic() > end, velocity=[0.1, 0.0, 0.0])

    def stand_up(self) -> None:
        self.until(lambda: self.state)
        self.lease = self.ask("take")["lease"]
        assert self.ask("arm")["ok"]
        answer = self.ask("stand")
        assert answer["ok"], answer
        self.until(lambda: self.state["status"] == "ready" and self.state["posture"] == "standing")


def simulated() -> Simulation:
    return Simulation(physics=False, programs={"guard", "motion"})


def _rounds_old(states: list[dict[str, Any]], joints: slice) -> int:
    """How many rounds of the guard the oldest measured position of these joints ever was behind."""
    begun = {state["round"]: state["now"] for state in states}

    def read_in(taken: float) -> int:
        return max((number for number, now in begun.items() if now <= taken), default=min(begun))

    return max(state["round"] - read_in(min(state["taken"][joints])) for state in states[len(states) // 2 :])


def test_walk_stop_clear_lie_down() -> None:
    with simulated() as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        states = [page.state]
        page.until(lambda: len(states) >= 90 or (page.state is not states[-1] and states.append(page.state)), **WALK)
        assert page.state["status"] == "moving"
        legs = len(robot.hardware.robot.joint) - 6
        assert _rounds_old(states, slice(legs)) <= 8  # section 8.1: 0.25 s
        assert _rounds_old(states, slice(legs, None)) <= 23  # the limb rests: 0.75 s
        assert page.state["counters"]["plans_refused"] == 0
        assert page.state["moved"][0] > 0.15

        page.tell("stop", reason="stop_button")
        page.lease = ""
        page.until(lambda: page.state["status"] == "stopped")
        assert page.state["last_stop"]["reason"] == "stop_button"

        cleared = page.ask("clear_stop")
        assert cleared["ok"], cleared
        assert page.ask("lie_down", lease=cleared["lease"])["ok"]
        page.until(lambda: page.state["force"] == "limp" and page.state["status"] == "watching")
        assert page.state["posture"] == "lying"


LATE_AT_THE_START = """
import time
from rospider_os.motion import legged

class Body(legged.Body):
    walked = False

    def plan(self, now, wish, end_by):
        plan, walks = super().plan(now, wish, end_by), any(wish.velocity)
        if walks and not self.walked:  # asked half a round before it is due, this comes a sixth of a round too late
            time.sleep(self._dt * 4 / 6)
        self.walked = walks
        return plan
"""


def test_a_late_first_step_is_no_refused_plan(tmp_path: Path) -> None:
    """The robot waited where it stood; from there the second target of that plan is two steps away."""
    (tmp_path / "__init__.py").write_text(LATE_AT_THE_START)
    with (
        Simulation(physics=False, programs={"guard", "motion"}, gait=tmp_path) as robot,
        contextlib.closing(Page(robot)) as page,
    ):
        page.stand_up()
        for _ in range(6):
            page.walk(0.7)
            page.until(lambda: page.state["status"] == "ready", velocity=[0.0, 0.0, 0.0])
        counters = page.state["counters"]
        assert counters["plans_missed"] >= 6
        assert counters["plans_refused"] == 0
        assert page.state["moved"][0] > 0.15


def test_a_joint_that_other_software_left_outside_its_limits_comes_back_slowly() -> None:
    robot = simulated()  # its judge refuses every jump, at the end of the test
    servos = robot.hardware.body.servos
    for i in range(len(servos.names)):
        servos.move(clock.now(), i, 500, 0.02)
    servos.move(clock.now(), servos.names.index("lf_hip"), 142, 0.02)
    with robot, contextlib.closing(Page(robot)) as page:
        page.until(lambda: page.state.get("status") == "stopped")
        found = robot.hardware.angle("lf_hip")
        assert found > 1.4
        assert page.ask("lie_down")["ok"]
        page.until(lambda: robot.hardware.angle("lf_hip") < found - 0.1)
        begun, there = time.monotonic(), robot.hardware.angle("lf_hip")
        time.sleep(0.1)
        turned = there - robot.hardware.angle("lf_hip")
        assert turned < 5 * (time.monotonic() - begun)  # radians a second
        page.until(lambda: page.state["force"] == "limp" and page.state["status"] == "stopped")
        assert page.state["posture"] == "lying"


def test_the_guard_dies_in_mid_step_and_puts_the_feet_down_once() -> None:
    with simulated() as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        page.walk(1.3)
        robot.witness.events.clear()
        robot.kill("guard")

        def told(what: str) -> list[dict[str, Any]]:
            return [event for event in robot.witness.events if event["what"] == what]

        until(lambda: told("ending_played"))
        assert [event["reason"] for event in told("ending_played")] == ["robot_restarted"]
        assert robot.witness.state["status"] in {"settling", "watching"}


def test_a_motion_that_the_board_plays_by_itself_is_held_down() -> None:
    with simulated() as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        assert page.ask("stop")["ok"]
        page.lease = ""
        page.rest(1)
        servos, away = robot.hardware.body.servos, list[float]()
        before = servos.angle.copy()
        robot.hardware.press(2, 2.0)
        for _ in range(110):
            page.rest(0.1)
            away.append(float(abs(servos.angle - before).max()))
        assert max(away) > 0.05, "the board moved nothing"
        assert sum(away) / len(away) < 0.08
        assert away[-1] < 0.02
        assert page.state["status"] == "stopped"


def test_a_page_clears_a_stop_of_k1_and_k2_clears_nothing() -> None:
    with simulated() as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        page.walk(0.5)
        robot.hardware.press(1)
        page.lease = ""
        page.until(lambda: page.state["status"] == "stopped")
        assert page.state["last_stop"]["by"]["kind"] == "button"
        robot.hardware.press(2, 2.0)
        page.rest(3)
        assert page.state["status"] == "stopped"
        assert page.ask("clear_stop")["ok"]
        page.until(lambda: page.state["status"] == "watching")


def test_a_stop_of_a_page_halts_the_lie_down_that_followed_k1() -> None:
    with simulated() as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        robot.hardware.press(1)
        page.lease = ""
        page.until(lambda: page.state["status"] == "stopped")
        assert page.ask("lie_down")["ok"]
        page.until(lambda: page.state.get("playing") == "lie_down")
        page.rest(0.5)
        assert page.ask("stop")["ok"]
        page.until(lambda: page.state["status"] == "stopped")
        page.rest(0.5)
        held = page.state["measured"]
        page.rest(3)
        assert page.state["force"] == "holding"
        assert page.state["last_stop"]["by"]["kind"] == "page"
        assert max(abs(a - b) for a, b in zip(held, page.state["measured"], strict=True)) < 0.03


def test_after_the_servo_supply_was_off_arming_makes_every_servo_hold() -> None:
    with simulated() as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        page.lease = ""
        servos = robot.hardware.body.servos
        robot.hardware.board.switch(False)
        page.until(lambda: page.state["supply"] == "off")
        page.rest(1)
        assert not servos.on.any()
        robot.hardware.board.switch(True)
        page.until(lambda: page.state["supply"] == "on")
        page.rest(2)
        assert not servos.on.any()
        page.lease = page.ask("take")["lease"]
        armed = page.ask("arm")
        assert armed["ok"], armed
        page.rest(3)
        assert servos.on.all()
        assert page.state["status"] == "ready", page.state["last_stop"]


@pytest.mark.slow
def test_after_a_long_time_without_its_cable_a_stopped_robot_stays_where_it_is() -> None:
    with simulated() as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        assert page.ask("stop", reason="stop_button")["ok"]
        page.lease = ""
        page.rest(1)
        robot.hardware.plug(False)
        page.rest(35)
        assert page.state["status"] == "not_known"
        robot.hardware.plug(True)
        page.until(lambda: page.state["status"] == "stopped")
        page.rest(12)
        assert page.state["status"] == "stopped"
        assert page.state["force"] == "holding"
        assert "lying_down" not in {event["what"] for event in robot.witness.events}


def test_told_to_end_it_lies_down_first() -> None:
    with simulated() as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        page.walk(0.5)
        guard = robot.programs["guard"].pid
        assert guard
        robot.close(orderly=True)
        assert not robot.hardware.body.servos.on.any()


def test_the_command_line(tmp_path: Path) -> None:
    assert GUARD
    version = subprocess.run([GUARD, "--version"], capture_output=True, text=True, check=True)
    assert version.stdout.count(".") == 2
    assert "--port" in subprocess.run([GUARD, "--help"], capture_output=True, text=True, check=True).stdout
    for wrong in ([], ["--robot", "x"], ["--robot"] * 8):
        assert subprocess.run([GUARD, *wrong], capture_output=True).returncode == 2
    files = ["--robot", str(tmp_path / "no"), "--settings", "x", "--run", str(tmp_path), "--port", "x"]
    done = subprocess.run([GUARD, *files], capture_output=True, text=True)
    assert done.returncode == 1
    assert "cannot be opened" in done.stderr


def test_without_board_and_settings_it_is_ready_feeds_the_watchdog_and_ends_at_once(tmp_path: Path) -> None:
    assert GUARD
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as manager:
        manager.bind(str(tmp_path / "notify"))
        manager.settimeout(HANG)
        robot = paths.robot_dir("rospider") / "robot.json"
        files = ["--robot", str(robot), "--settings", str(tmp_path / "none"), "--run", str(tmp_path), "--port", "/none"]
        env = os.environ | {"NOTIFY_SOCKET": str(tmp_path / "notify")}
        with subprocess.Popen([GUARD, *files], env=env, stderr=subprocess.PIPE, text=True) as process:
            try:
                assert manager.recv(100) == b"READY=1"
                assert (tmp_path / "web.sock").is_socket()
                assert manager.recv(100) == b"WATCHDOG=1"
                second = subprocess.run([GUARD, *files], capture_output=True, text=True, timeout=HANG)
                assert second.returncode == 1
                assert "another guard" in second.stderr
                lines = BlockingLines(tmp_path / "watch.sock")
                lines.send(b'{"t":"hello","v":1}\n')
                end = time.monotonic() + HANG
                state: dict[str, Any] = {}
                while not state and time.monotonic() < end:
                    for line in lines.wait(0.1):
                        message = json.loads(line)
                        state = message if message["t"] == "state" else state
                lines.close()
                assert state["status"] == "not_known"
                assert state["cannot"]["arm"] == "board_not_known"
                assert "settings_refused" in {warning["code"] for warning in state["warnings"]}
                process.send_signal(signal.SIGTERM)
                assert process.wait(HANG) == 0
                assert process.stderr and "/none: open" in process.stderr.read()
            finally:
                process.kill()
        assert not (tmp_path / "web.sock").exists()


def test_every_line_that_the_guard_can_say_fits_the_contracts(tmp_path: Path) -> None:
    """The unit tests of the guard store all that their clients heard."""
    assert GUARD
    program = GUARD.parent / "tests/guard_test"
    if not program.is_file():
        pytest.skip("the unit tests of the guard are not built beside it")
    lines = tmp_path / "lines"
    env = os.environ | {"HEXODUS_GUARD_LINES": str(lines)}
    command = [program, "--source-file-exclude=*fuzz*,*doors*,*board_test*"]
    done = subprocess.run(command, env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout[-3000:]
    said: set[str] = set()
    for number, line in enumerate(lines.read_text().splitlines()):
        entry = json.loads(line)
        message = entry["message"]
        if message["t"] in {"state", "round"} and number % 20:
            continue  # they are many and alike
        parse(entry["channel"], json.dumps(message), exact=True)
        said.add(message.get("what", message["t"]))
    assert {"hello", "state", "round", "result", "stopped", "control_given", "plan_refused", "offsets"} <= said
