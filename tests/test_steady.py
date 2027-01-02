"""No test decides by the clock (CONTRIBUTING.md, "Tests do not measure the computer").

A test that compares seconds, sleeps for a fixed time or gives up after a time of its own passes on an idle computer and
fails on a slow one. What is refused, in tests, their helpers and the programs that they hold as text:

- elapsed time as the smaller side of a comparison, or as equal to something: an upper limit, a rate that must be
  reached. Also through variables. A lower limit stays allowed, "not before 0.5 s" holds on every computer, and so does
  "no more than fits into the time that went by";
- any other decision by the clock: a loop or a check against a deadline;
- a sleep, a timer, and a wait that is counted in turns of the loop;
- a limit of its own on a wait, a process, a request or a socket: only `HANG` of client/tests/patience.py may stand
  there;
- a mark that repeats a test that failed, or limits its time.

There is no comment that switches this off. An exception is an entry in EXCEPTIONS, where it is reviewed.
"""

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from hexodus_robot.paths import TREE

MEASURED = "measures the robot itself, and runs only there"
RHYTHM = "plays or asks something again and again; how late it does decides nothing"
SLOW = "plays something slow or silent, which the code under test must bear"
PROMISE = "the time is handed to the code under test, which must wait so long and not for ever; how late is free"
MOMENTS = "tries the same at different moments, and each of them must do"
SIMULATED = "moves the clock of the simulated board, and nobody waits"
LENGTH = "how long somebody uses the robot; what is judged is what was done, and it goes on until there was enough"
CLOCK = "in simulated time, and its subject is that time: a program works for none of it"
EXCEPTIONS = {
    "tests/simulated_time/test_simulated_time.py": CLOCK,
    "tests/system/test_deadlines.py": CLOCK,
    "client/tests/patience.py": "the waiting itself, and the one limit",
    "client/tests/script.py": RHYTHM,
    "client/tests/simulated.py": RHYTHM,
    "client/tests/test_aio.py::test_a_canceled_walk_comes_to_rest_first_and_keeps_control": PROMISE,
    "client/tests/test_aio.py::test_sensors": PROMISE,
    "client/tests/test_aio.py::test_a_canceled_wait_for_a_sensor_ends_at_once_and_its_connection_later.read": PROMISE,
    "client/tests/test_aio.py::test_a_loop_that_only_asks_for_the_state_gets_new_ones": SLOW,
    "client/tests/test_remote.py::test_closing_that_is_interrupted_leaves_no_socket_open": SLOW,
    "client/tests/test_robot.py::test_the_clock_of_a_robot_elsewhere": "waits until two clocks agree",
    "client/tests/test_robot.py::test_why_the_robot_hung_up_though_a_command_finds_the_closed_line_first": SLOW,
    "client/tests/test_robot.py::test_a_silent_sensor_raises_pythons_own_error": PROMISE,
    "client/tests/test_robot.py::test_a_sensor_connection_too_many_says_so_though_the_question_finds_it_closed": SLOW,
    "ros/hexodus_bridge/test/conftest.py::Repeated": RHYTHM,
    "ros/hexodus_bridge/test/test_robot.py::TELEOP": RHYTHM,
    "ros/hexodus_bridge/test/test_robot.py::test_a_cancel_is_never_a_failure": MOMENTS,
    "tests/board": MEASURED,
    "tests/camera/test_program.py::test_the_simulator_sends_pictures.simulator": RHYTHM,
    "tests/client/test_direct.py::test_a_program_that_stood_still_itself_keeps_its_connection": SLOW,
    "tests/client/test_direct.py::test_a_program_that_stood_still_before_its_walk_walks": SLOW,
    "tests/client/test_direct.py::test_lying_down_is_finished_also_when_canceled_before_its_answer": MOMENTS,
    "tests/client/test_whole_robot.py::page_that_allows.stay": RHYTHM,
    "tests/guard/test_program.py::LATE_AT_THE_START": SLOW,
    "tests/host/air.py": RHYTHM,
    "tests/host/own_wifi_in_sandbox.py::main": RHYTHM,
    "tests/host/test_releases.py::test_a_program_that_sends_a_byte_now_and_then_holds_nobody_up.drip": SLOW,
    "tests/lidar/test_program.py::turn_head": RHYTHM,
    "tests/mcp/test_tools.py::Owner._look": RHYTHM,
    "tests/power": "a computer without a clock of its own: its time is counted by the emulator",
    "tests/recorder/test_media.py::Camera.run": RHYTHM,
    "tests/recorder/test_media.py::test_the_end_of_the_recorder_during_a_write_writes_nothing_twice.slow": SLOW,
    "tests/recorder/test_program.py::lidar.turn": RHYTHM,
    "tests/recorder/test_program.py::test_a_fault_while_standing.say": RHYTHM,
    "tests/recorder/test_program.py::test_events_alone_while_every_servo_is_limp.say": RHYTHM,
    "tests/robot/first_contact.py": MEASURED,
    "tests/robot/joint_check.py": MEASURED,
    "tests/robot/joint_ends.py": MEASURED,
    "tests/robot/key_to_servo.py": MEASURED,
    "tests/sim/test_board.py": SIMULATED,
    "tests/sim/test_hardware.py::test_waiting_for_the_lock_counts_as_late": SLOW,
    "tests/sim/test_hardware.py::test_a_fault_lasts_as_long_as_it_was_given_also_when_the_computer_is_late": SLOW,
    "tests/sim/test_judge.py": SIMULATED,
    "tests/sim/test_what_counts.py": SLOW,
    "tests/system/driving.py::Talk._repeat": RHYTHM,
    "tests/system/driving.py::Ros._lines": RHYTHM,
    "tests/system/driving.py::Joints.run": RHYTHM,
    "tests/system/driving.py::WALKER": RHYTHM,
    "tests/system/hostile.py": RHYTHM,
    "tests/system/test_load.py::test_random_use": LENGTH,
    "tests/system/test_load.py::test_hostile_commands_at_every_door": RHYTHM,
    "tests/system/test_load.py::test_each_key_press_soon_moves_the_servos": MOMENTS,
    "tests/system/test_security.py::test_a_video_is_kept_by_the_recorder_and_read_by_the_web_program.look": RHYTHM,
    "tests/system/test_sensors.py::Reader.run": RHYTHM,
    "tests/system/test_sensors.py::_slow": SLOW,
    "tests/system/test_sensors.py::SONAR": RHYTHM,
    "tests/system/test_watchdog.py::HANGING": SLOW,
    "tests/system/user.py": LENGTH,
    "tests/system/weak.py": SLOW,
    "tests/test_connection.py::test_an_answer_that_never_comes.talk": RHYTHM,
    "tests/test_connection.py::test_one_of_which_nothing_is_understood_is_not_waited_for_for_ever.talk": RHYTHM,
    "tests/test_docs.py::test_own_gait.program": RHYTHM,
    "tests/test_steady.py::test_it_finds": "what the rule finds",
    "tests/test_connection.py::test_a_program_that_was_held_up_does_not_call_the_other_side_silent": SLOW,
    "tests/test_transport.py::test_blocking_lines": PROMISE,
    "tests/web/fakes.py::Guard._run": RHYTHM,
    "tests/web/test_media.py::recorder.look": RHYTHM,
    "tests/web/test_with_guard.py::Client._keep": RHYTHM,
}

_CLOCKS = ("monotonic", "perf_counter", "process_time", "thread_time", "time", "now", "clock_gettime")
CLOCKS = {*_CLOCKS, *(f"{name}_ns" for name in _CLOCKS)}
TIMERS = {"Timer": 0, "call_later": 0, "call_at": 0}  # and the place of the time among the arguments
LIMITS = {
    "wait": 0, "join": 0, "settimeout": 0, "timeout": 0, "timeout_at": 0, "result": 0, "wait_for": 1,
    "create_connection": 1, "select": 3, "wait_for_service": 0, "wait_for_server": 0,
}  # fmt: skip
AGAIN = {"flaky", "reruns", "timeout"}
# What has a limit that nobody sees: httpx 5 s, a WebSocket 10 s to open and 20 s for the answer to a ping.
HTTP = {"Client", "AsyncClient", "get", "post", "put", "delete", "request", "stream"}
HIDDEN = {"httpx": ("timeout",), "connect": ("open_timeout", "ping_interval"), "urlopen": ("timeout",)}
# How long a WebSocket waits at its end for the goodbye of the other side: then all checks are done.
NO_LIMIT = {"close_timeout"}


def _called(node: ast.AST) -> str:
    """The last part of the name of what is called."""
    match node:
        case ast.Call(func=ast.Attribute(attr=name)) | ast.Call(func=ast.Name(id=name)):
            return name
        case _:
            return ""


def _number(node: ast.expr) -> bool:
    return _called(node) == "timedelta" or all(
        isinstance(n, ast.Constant | ast.BinOp | ast.UnaryOp | ast.operator | ast.unaryop) for n in ast.walk(node)
    )


def _seconds(node: ast.expr) -> bool:
    return _number(node) or bool(re.search("HANG|second|timeout|limit|pause", ast.unparse(node)))


class _Steady(ast.NodeVisitor):
    """What is wrong in one file: the line, the place by name, and why."""

    def __init__(self) -> None:
        self.found: list[tuple[int, str, str]] = []
        self._where: list[str] = []
        self._moments: list[set[str]] = [set()]  # names that hold a reading of the clock, one set for each function
        self._ends: list[set[str]] = [set()]  # one to which something was added: a deadline
        self._passed: list[dict[str, set[int]]] = [{}]  # a time that went by: as it is (1), or as a divisor (-1)
        self._asserted = False

    def _say(self, node: ast.AST, why: str) -> None:
        self.found.append((getattr(node, "lineno", 0), ".".join(self._where), why))

    # ------------------------------------------------------------ times

    def _moment(self, node: ast.AST) -> bool:
        """It is a point in time, or holds one."""
        for n in ast.walk(node):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in CLOCKS:
                return True
            if isinstance(n, ast.Name | ast.Attribute):
                name = ast.unparse(n)
                if any(name in known for known in (*self._moments, *self._ends)):
                    return True
        return False

    def _gone(self, node: ast.AST, sign: int = 1) -> set[int]:
        """With which signs a time that went by is in it."""
        match node:
            case ast.BinOp(left=left, op=ast.Sub(), right=right):
                if self._moment(left):
                    return {sign} if not _number(right) and not self._gone(left) else self._gone(left, sign)
                own = {-sign} if self._moment(right) and not self._gone(right) else self._gone(right, -sign)
                return self._gone(left, sign) | own
            case ast.BinOp(left=left, op=ast.Div(), right=right):
                return self._gone(left, sign) | self._gone(right, -sign)
            case ast.Name() | ast.Attribute() if any(ast.unparse(node) in known for known in self._passed):
                [*_, signs] = [known[ast.unparse(node)] for known in self._passed if ast.unparse(node) in known]
                return {sign * s for s in signs}
            case ast.Call(func=ast.Name(id="abs"), args=[inner]):
                return {1, -1} if self._gone(inner) else set()
            case ast.Lambda():
                return set()
            case _:
                return {s for child in ast.iter_child_nodes(node) for s in self._gone(child, sign)}

    def _end(self, node: ast.AST) -> bool:
        """It is a deadline: a point in time and something more."""
        for n in ast.walk(node):
            if isinstance(n, ast.Name | ast.Attribute) and any(ast.unparse(n) in known for known in self._ends):
                return True
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add) and self._moment(n) and not self._gone(n):
                return True
        return False

    def _named(self, target: ast.expr, value: ast.expr) -> None:
        if isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple) and len(target.elts) == len(value.elts):
            for one, its in zip(target.elts, value.elts, strict=True):
                self._named(one, its)
            return
        if not isinstance(target, ast.Name | ast.Attribute):
            return
        name = ast.unparse(target)
        gone = self._gone(value)
        for known in (self._moments[-1], self._ends[-1]):
            known.discard(name)
        self._passed[-1].pop(name, None)
        plain = isinstance(value, ast.BinOp | ast.Call | ast.Name | ast.Attribute)
        if gone and not isinstance(value, ast.Compare):
            self._passed[-1][name] = gone
        elif plain and self._end(value):
            self._ends[-1].add(name)
        elif plain and self._moment(value) and (_called(value) in CLOCKS or not isinstance(value, ast.Call)):
            self._moments[-1].add(name)

    # ------------------------------------------------------------ the walk through the file

    def _inside(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
        self._where.append(node.name)
        self._moments.append(set())
        self._ends.append(set())
        self._passed.append({})
        self.generic_visit(node)
        for kept in (self._where, self._moments, self._ends, self._passed):
            kept.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._inside(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._inside(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._inside(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        match node:
            case ast.Assign(targets=[ast.Name(id=name)], value=ast.Constant(value=str(text))):
                self._where.append(name)
                self._text(node, text)
                self._where.pop()
                return
            case _:
                self.generic_visit(node)
        for target in node.targets:
            self._named(target, node.value)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.generic_visit(node)
        self._named(node.target, node.value)

    def _text(self, node: ast.AST, text: str) -> None:
        """A program that the test starts."""
        if "import" in text and "\n" in text:
            try:
                inner = ast.parse(text)
            except SyntaxError:
                return
            within = _Steady()
            within.visit(inner)
            for line, where, why in within.found:
                place = ".".join([*self._where, *([where] if where else [])])
                self.found.append((getattr(node, "lineno", 0) + line - 1, place, why))

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            self._text(node, node.value)

    def visit_Expr(self, node: ast.Expr) -> None:
        if not isinstance(node.value, ast.Constant):  # what a function is for, in words
            self.generic_visit(node)

    def visit_Assert(self, node: ast.Assert) -> None:
        self._asserted = True
        self.visit(node.test)
        self._asserted = False

    def visit_UnaryOp(self, node: ast.UnaryOp) -> None:
        asserted = self._asserted
        self._asserted = asserted and not isinstance(node.op, ast.Not)  # the other way round: then no limit is allowed
        self.generic_visit(node)
        self._asserted = asserted

    def visit_Lambda(self, node: ast.Lambda) -> None:
        asserted, self._asserted = self._asserted, False
        self.generic_visit(node)
        self._asserted = asserted

    def visit_Compare(self, node: ast.Compare) -> None:
        self.generic_visit(node)
        sides = [node.left, *node.comparators]
        for left, how, right in zip(sides, node.ops, sides[1:], strict=False):
            if isinstance(how, ast.Is | ast.IsNot | ast.In | ast.NotIn):
                continue
            gone = self._gone(left) | self._gone(right)
            if not self._asserted:
                if gone or self._end(left) or self._end(right):
                    self._say(node, "the clock decides what happens next")
                continue
            if isinstance(how, ast.Eq | ast.NotEq):
                if gone:
                    self._say(node, "a time that went by is never exactly known")
                continue
            small, large = (left, right) if isinstance(how, ast.Lt | ast.LtE) else (right, left)
            if 1 in self._gone(small) or -1 in self._gone(large) or (self._moment(small) and self._end(large)):
                self._say(node, "a slow computer takes longer than this")

    def visit_For(self, node: ast.For) -> None:
        """One that does something else, too, only gives way: to `sleep(0)`. Every other sleep is found by itself."""
        sleeps = (one.value.value if isinstance(one.value, ast.Await) else one.value
                  for one in node.body if isinstance(one, ast.Expr))  # fmt: skip
        if _called(node.iter) == "range" and sum(_called(one) == "sleep" for one in sleeps) == len(node.body):
            self._say(node, "a wait counted in turns")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for one in node.names:
            if node.module in ("time", "asyncio") and one.asname and one.name in CLOCKS | {"sleep"}:
                self._say(node, "the clock under another name")

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr in AGAIN and ast.unparse(node.value).endswith("mark"):
            self._say(node, "a mark that repeats a test or limits its time")
        self.generic_visit(node)

    def visit_arguments(self, node: ast.arguments) -> None:
        names = [*node.posonlyargs, *node.args][-len(node.defaults) :] if node.defaults else []
        pairs = [*zip(names, node.defaults, strict=True), *zip(node.kwonlyargs, node.kw_defaults, strict=True)]
        for name, value in pairs:
            if value and "timeout" in name.arg and not self._may(value):
                self._say(name, "a limit of its own")
        self.generic_visit(node)

    @staticmethod
    def _may(value: ast.expr) -> bool:
        """HANG, no limit at all, or no wait at all."""
        if isinstance(value, ast.Constant):
            return value.value is None or value.value == 0
        return ast.unparse(value).rpartition(".")[2] == "HANG"

    def visit_Call(self, node: ast.Call) -> None:
        name = _called(node)
        if name == "sleep" and not (node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == 0):
            self._say(node, "a fixed sleep")
        if name in TIMERS:
            self._say(node, "a timer")
        for keyword in node.keywords:
            if (
                keyword.arg
                and "timeout" in keyword.arg
                and keyword.arg not in NO_LIMIT
                and not self._may(keyword.value)
            ):
                self._say(node, "a limit of its own")
        words = {keyword.arg for keyword in node.keywords}
        http = name in HTTP and ast.unparse(node.func).startswith("httpx.")
        needs = HIDDEN.get("httpx" if http else name, ())
        other = name == "connect" and not (words and isinstance(node.func, ast.Name))  # of a socket, or a helper's
        if not other and any(word not in words for word in needs):
            self._say(node, "a hidden limit of its own")
        place = LIMITS.get(name)
        if name == "wait" and len(node.args) > 1:
            place = 1
        if place is not None and len(node.args) > place and not isinstance(node.args[place], ast.Starred):
            value = node.args[place]
            # "".join(words), asyncio.wait(tasks) and condition.wait(...) take other things than seconds.
            if (place or name in ("settimeout", "timeout", "timeout_at") or _seconds(value)) and not self._may(value):
                self._say(node, "a limit of its own")
        self.generic_visit(node)


def wrong(text: str) -> list[tuple[int, str, str]]:
    """Line, place and reason of each finding."""
    steady = _Steady()
    steady.visit(ast.parse(text))
    return sorted(set(steady.found))


def files() -> Iterator[Path]:
    for folder in ("tests", "client/tests", *(f"ros/{one.parent.name}/test" for one in (TREE / "ros").glob("*/test"))):
        yield from sorted((TREE / folder).rglob("*.py"))
    if (TREE / "ros/simulated.py").exists():
        yield TREE / "ros/simulated.py"


def excepted(place: str) -> str:
    """The entry that lets this place be: of its file, its folder, or a function around it."""
    return next((one for one in EXCEPTIONS if place == one or place.startswith((one + ".", one + "::", one + "/"))), "")


@pytest.mark.parametrize("line", [
    "assert time.monotonic() - begun < 1.5",
    "assert 0.5 < clock.now() - begun < 1.5",
    "assert 2 * 3 > time.time() - begun",
    "assert not time.monotonic() - begun > 2",
    "begun = time.monotonic()\npassed = time.monotonic() - begun\nassert passed < limit",
    "passed = clock.now() - begun\nassert count / passed > 25",
    "passed = clock.now() - begun\nrate = count / passed\nassert 20 < rate",
    "assert count > 9 * (time.monotonic() - begun)",
    "assert abs(stamp - time.time()) < 30",
    "assert time.monotonic() - begun == pytest.approx(1, abs=0.1)",
    "begun = time.monotonic()\nassert time.monotonic() < begun + 5",
    "end = time.monotonic() + 5\nassert time.monotonic() < end",
    "end = time.monotonic() + 5\nwhile time.monotonic() < end: step()",
    "begun = time.monotonic()\nif time.monotonic() - begun > 5: pytest.fail()",
    "begun = time.monotonic()\nquick = time.monotonic() - begun < 5",
    "until(lambda: time.monotonic() - begun > 3)",
    "time.sleep(0.1)",
    "await asyncio.sleep(pause)",
    "from time import sleep\nsleep(1)",
    "from time import sleep as rest",
    "threading.Timer(0.3, stop).start()",
    "loop.call_later(0.1, stop)",
    "for _ in range(5):\n    await asyncio.sleep(0)",
    "process.wait(5)",
    "process.wait(timeout=5)",
    "thread.join(10)",
    "event.wait(2 * HANG)",
    "subprocess.run(command, timeout=120)",
    "sock.settimeout(0.5)",
    "async with asyncio.timeout(20): pass",
    "await asyncio.wait_for(event.wait(), 5)",
    "program.wait(future, 30)",
    "event.wait(seconds)",
    "socket.create_connection(address, 1)",
    "select.select([sock], [], [], 0.5)",
    "def ask(question, timeout=5): pass",
    "httpx.get(address)",
    "with httpx.Client(base_url=address) as page: pass",
    "connect(address, additional_headers=key)",
    "@pytest.mark.flaky(reruns=3)\ndef test_it(): pass",
    "@pytest.mark.timeout(5)\ndef test_it(): pass",
    "PROGRAM = '''\nimport time\ntime.sleep(3)\n'''",
    "time.sleep(0.1)  # noqa  # type: ignore",
])  # fmt: skip
def test_it_finds(line: str) -> None:
    assert wrong(line)


@pytest.mark.parametrize("line", [
    "assert time.monotonic() - begun > 0.5",
    "passed = time.monotonic() - begun\nassert passed >= 0.5",
    "assert way < 0.1 * (time.monotonic() - begun)",
    "begun = time.monotonic()\nassert keeps < 2 + (time.monotonic() - begun) / 0.1",
    "begun = time.monotonic()\nassert keeps / (time.monotonic() - begun) < 12",
    "before = clock.now()\nassert before <= stamp <= clock.now()",
    "assert picture.taken > paused",
    "await asyncio.sleep(0)",
    "for letter in range(9):\n    sock.send(b' ')\n    await asyncio.sleep(0)",
    "until(lambda: robot.round > begun + 30)",
    "process.wait()",
    "process.wait(HANG)",
    "subprocess.run(command, timeout=patience.HANG)",
    "','.join(words)",
    "await asyncio.wait(tasks)",
    "sock.settimeout(HANG)",
    "select.select([sock], [], [], 0)",
    "connect(address, open_timeout=HANG, ping_interval=None, close_timeout=0.2)",
    "sock.connect(path)",
    "robot.connect(key=KEY)",
    "httpx.get(address, timeout=HANG)",
    "'''It sleeps: time.sleep(3)'''",
])  # fmt: skip
def test_it_lets_be(line: str) -> None:
    assert not wrong(line)


def test_no_test_decides_by_the_clock() -> None:
    found: dict[str, list[str]] = {}
    for file in files():
        name = str(file.relative_to(TREE))
        for line, where, why in wrong(file.read_text(encoding="utf-8")):
            place = excepted(f"{name}::{where}")
            found.setdefault(place, []).append(f"{name}:{line} {where}: {why}")
    new = found.pop("", [])
    assert not new, 'see CONTRIBUTING.md, "Tests do not measure the computer":\n' + "\n".join(new)
    assert found.keys() == EXCEPTIONS.keys(), "an exception that nothing needs"


def test_one_limit_ends_a_hang() -> None:
    told = {str(file.relative_to(TREE)) for file in files() if re.search(r"^HANG\b.*=", file.read_text("utf-8"), re.M)}
    told = {name for name in told if excepted(name) != "tests/power"}
    assert told == {"client/tests/patience.py"}
