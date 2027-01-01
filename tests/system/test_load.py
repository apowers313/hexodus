"""Everything at once and for long: memory, hostile clients, weak networks: Q2, Q4, Q22 to Q25.

Times that a computer must keep are those of the robot and are measured there: tests/board/check.py (Q20, Q21).

For a long night: HEXODUS_MINUTES=30 lengthens the run of test_random_use. HEXODUS_SEED repeats one that failed.
"""

import asyncio
import contextlib
import json
import os
import re
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from jsonschema import Draft202012Validator
from mcap.reader import make_reader
from tests.guard.test_program import Page
from tests.system.weak import weak_network
from tests.web.fakes import until
from tests.web.test_with_guard import Client
from websockets.asyncio.client import connect

from patience import HANG, pause
from rospider_os import paths
from rospider_os.sim import Simulation
from rospider_os.sim.world import World

HERE = Path(__file__).parent
MIB = 1 << 20
SENSORS = "camera", "scan"
MINUTES = float(os.environ.get("HEXODUS_MINUTES", "2"))
BOARDS = [tomllib.loads(b.read_text()).get("run", {}).get("memory_mib") for b in paths.TREE.glob("boards/*/board.toml")]
# MiB, the lowest of all boards. The guard has none
CEILINGS = {n: min(b[n] for b in BOARDS if b) for n in ("motion", "web", "camera", "lidar", "recorder", "mcp")}


def _built() -> bool:
    try:
        return paths.guard_program().is_file()
    except FileNotFoundError:
        return False


pytestmark = pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")


class Use(NamedTuple):
    """Of a program and of those that it started: one limit holds for all of them."""

    memory: int  # bytes of their own, without the files of the libraries
    files: int
    seconds: float  # of a processor


def use(process: int) -> Use:
    about = Path(f"/proc/{process}")
    # Its own memory. The pages of library files count for its limit too, but the system takes them back when short.
    # How many of them are present differs from computer to computer.
    lines = dict(line.split(":", 1) for line in (about / "status").read_text().splitlines())
    own = sum(int(lines[kind].split()[0]) * 1024 for kind in ("RssAnon", "RssShmem"))
    times = (about / "stat").read_text().rpartition(")")[2].split()
    busy = (int(times[11]) + int(times[12])) / os.sysconf("SC_CLK_TCK")
    all_of_it = [Use(own, len(list((about / "fd").iterdir())), busy)]
    for started in {child for thread in (about / "task").glob("*/children") for child in thread.read_text().split()}:
        with contextlib.suppress(FileNotFoundError, ProcessLookupError):  # it has ended meanwhile
            all_of_it.append(use(int(started)))
    return Use(*map(sum, zip(*all_of_it, strict=True)))


class Records:
    """What every program needed, looked at once a second."""

    def __init__(self, robot: Simulation) -> None:
        self.robot = robot
        self.of: dict[str, list[Use]] = {name: [] for name in robot.programs}
        self.oldest = 0.0  # seconds: the oldest temperature that the guard ever knew while the board answered
        self._first = robot.witness.state

    def look(self) -> None:
        for name, program in self.robot.programs.items():
            assert program.pid, self.robot.last_words([program])
            self.of[name].append(use(program.pid))
        state = self.robot.witness.state
        # Without the seconds that the guard itself was late since the beginning: temperatures are read in its rounds.
        late = state["now"] - self._first["now"] - (state["round"] - self._first["round"]) / 30
        self.oldest = max(self.oldest, state["now"] - min(state["health_taken"]) - max(0, late))

    def check(self) -> None:
        for name in self.of.keys() & CEILINGS.keys():
            most = CEILINGS[name]
            held = max(u.memory for u in self.of[name]) / MIB
            assert held < 0.75 * most, f"{name} holds {held:.0f} MiB of {most}"  # the rest is for its libraries
        for name, uses in self.of.items():
            assert self.robot.programs[name].starts == 1, name
            third = len(uses) // 3
            before, after = uses[third : 2 * third], uses[2 * third :]
            grown = (max(u.memory for u in after) - max(u.memory for u in before)) / MIB
            # Of the camera's sets of pictures, 1.5 MiB each, a reader that is late may hold two more than before.
            assert grown < 1.5 + 3 * (name == "camera"), f"{name} grew by {grown:.1f} MiB"
            assert max(u.files for u in after) <= max(u.files for u in before) + 3, name
        assert self.oldest < 5  # Q4


def undisturbed(robot: Simulation) -> None:
    counters = robot.witness.state["counters"]
    assert counters["plans_refused"] == 0, counters
    assert "stopped" not in {event["what"] for event in robot.witness.events}, robot.witness.events[-20:]


def saw(seen: dict[str, int], name: str) -> float:
    """The share of the pictures or scans made that a viewer got."""
    return seen[f"{name} ok"] / seen[f"{name} of"]


def all_came(seen: dict[str, int], found: dict[str, int]) -> None:
    """The page (user.py waits until it has some of each) got no errors, and the recorder about all that was made."""
    fine = {"hello", "event", "round", "state"} | {f"{s} {what}" for s in SENSORS for what in ("ok", "of", "no_data")}
    assert not seen.keys() - fine, seen
    assert (
        found["/hello"] == found["files"]
        and found["/state"] > seen["round"] / 2
        and found["/scan"] > seen["scan of"] / 2
    ), found


def recorded(folder: Path) -> dict[str, int]:
    """Reads every recording as a viewer does; each message must fit the schema that its file names.

    But null may stand for a value that is not known: JSON has no other word, and viewers know none for the schema."""
    found: dict[str, int] = {}
    judges: dict[bytes, Any] = {}
    for path in sorted(folder.glob("*.mcap")):
        with path.open("rb") as file:
            reader = make_reader(file, validate_crcs=True)
            summary = reader.get_summary()
            assert summary and summary.chunk_indexes, path
            for schema, channel, message in reader.iter_messages():
                assert schema and schema.encoding == "jsonschema"
                if schema.data not in judges:
                    simple = re.sub(rb'"type": ("(?:number|integer|boolean)")', rb'"type": [\1, "null"]', schema.data)
                    judges[schema.data] = Draft202012Validator(json.loads(simple))
                found[channel.topic] = found.get(channel.topic, 0) + 1
                if found[channel.topic] % 20 == 1:
                    judges[schema.data].validate(json.loads(message.data))
        found["files"] = found.get("files", 0) + 1
    return found


@contextlib.contextmanager
def user(robot: Simulation, *words: object) -> Generator[Callable[[], dict[str, int]]]:
    """Somebody of user.py. The function waits for the end and gives what was counted."""
    command = [sys.executable, str(HERE / "user.py"), *map(str, words)]
    process = subprocess.Popen(command, env=robot.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def end() -> dict[str, int]:
        out, wrong = process.communicate(timeout=HANG)
        assert process.returncode == 0, wrong
        return json.loads(out)

    try:
        yield end
    finally:
        process.kill()
        process.communicate()


def test_what_a_program_started_counts_for_it() -> None:
    """One limit holds for both, as for the walking program and the one that measures its way."""
    holds = "x = bytearray(50 << 20); print(len(x), flush=True); input()"
    starts = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {holds!r}])"
    with subprocess.Popen([sys.executable, "-c", starts], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as program:
        assert program.stdout
        program.stdout.readline()
        found = use(program.pid)
        program.communicate(b"\n")
    assert found.memory > 50 * MIB


def test_everything_at_once_stays_below_its_ceilings() -> None:
    with Simulation() as robot:
        with user(robot, "watch", 0, robot.password) as end:
            end()  # every program has taken the memory it needs: what comes from now on is growth
        _everything_at_once(robot)


def _everything_at_once(robot: Simulation) -> None:
    with contextlib.closing(Page(robot)) as page, user(robot, "watch", 4, robot.password) as end:
        records = Records(robot)
        page.until(lambda: page.state)
        page.lease = page.ask("take")["lease"]
        assert page.ask("arm")["ok"]
        for _ in range(8):
            page.rest(0.5)
            records.look()
        seen = end()
        records.check()
        folder, extra = robot.folder / "var/recordings", robot.programs["recorder"]
        extra.end(HANG)
        all_came(seen, recorded(folder))


@pytest.mark.slow
def test_random_use() -> None:
    """Stands, walks everywhere, takes poses, moves limb and gripper, lies down, again and again; a page looks on."""
    seconds, seed = MINUTES * 60, int(os.environ.get("HEXODUS_SEED") or time.time())
    print("seed", seed)
    with (
        Simulation() as robot,
        user(robot, "drive", seconds, seed) as driven,
        user(robot, "watch", seconds, robot.password) as watched,
    ):
        records, world = Records(robot), robot.hardware.body
        assert isinstance(world, World)
        with robot.hardware.lock:  # it walks half a meter from the middle, and the block would lie there under its feet
            world.data.joint("block").qpos[:2] = -1.8, -1.3
        touched: dict[str, tuple[float, float]] = {}  # with which force, and when last
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            for _ in range(10):
                time.sleep(0.1)
                with robot.hardware.lock:
                    touched |= {what: (force, time.monotonic()) for what, force in world.touches().items()}
            records.look()
            if "stopped" in {e["what"] for e in robot.witness.events}:
                lately = {what: (f, time.monotonic() - when) for what, (f, when) in touched.items()}
                pytest.fail(f"{robot.witness.events[-20:]}\nat {world.place()}\ntouched (N, seconds ago): {lately}")
            if robot.witness.state["force"] == "limp":  # somebody carries it back, away from the walls
                with robot.hardware.lock:
                    world.data.joint("root").qpos[:2] = 0
        did, seen = driven(), watched()
        undisturbed(robot)
        records.check()
        robot.programs["recorder"].end(HANG)
        found = recorded(robot.folder / "var/recordings")
        for name in robot.programs:
            assert "Traceback" not in (robot.logs / f"{name}.log").read_text(), name
        busy = {name: 100 * (u[-1].seconds - u[0].seconds) / len(u) for name, u in records.of.items()}
        print(did, seen, found, busy, {n: max(u.memory for u in us) // MIB for n, us in records.of.items()})
        all_came(seen, found)
    assert did["lie_down"] >= 1 and did["walk"] > 2, did


@pytest.mark.parametrize("commands", [30_000, pytest.param(1_000_000, marks=pytest.mark.slow)])
def test_hostile_commands_at_every_door(commands: int) -> None:
    """Q2. The simulated board fails the run for a target outside the limits, a jump, and a target for a limp servo."""
    with Simulation(physics=False, programs={"guard", "motion", "web"}) as robot:
        seed = int(time.time())
        print("seed", seed)
        guard, statuses = robot.programs["guard"], set[str]()
        assert guard.pid
        before = use(guard.pid)
        with subprocess.Popen(
            [sys.executable, HERE / "hostile.py", str(commands), str(seed)],
            env=robot.env, stdout=subprocess.PIPE, text=True,
        ) as hostile:  # fmt: skip
            while hostile.poll() is None:
                statuses.add(robot.witness.state["status"])
                time.sleep(0.02)
            assert hostile.stdout
            sent = json.loads(hostile.stdout.read())
        assert hostile.returncode == 0
        assert sum(sent.values()) >= commands and set(sent) >= {"web", "ros", "watch", "service", "live"}, sent
        assert guard.starts == 1, robot.last_words([guard])
        assert (use(guard.pid).memory - before.memory) / MIB < 3
        for name in robot.programs:
            assert "Traceback" not in (robot.logs / f"{name}.log").read_text(), name
        assert "last check had to change" not in guard.last_words()
        with contextlib.closing(Page(robot)) as page:  # and after all that a Stop still stops
            page.until(lambda: page.state)
            assert page.ask("stop")["ok"]
            page.until(lambda: page.state["status"] == "stopped")
        print(sent, statuses, robot.witness.state["counters"], len(robot.witness.events))
    assert {"moving", "ready"} <= statuses, statuses


def test_it_walks_beside_a_busy_core() -> None:
    """Guard and motion share their core with programs that never rest. On the robot their priority is higher still."""
    with Simulation(physics=False, programs={"guard", "motion"}) as robot, contextlib.closing(Page(robot)) as page:
        core = {max(os.sched_getaffinity(0))}
        busy = [subprocess.Popen([sys.executable, "-c", "import os\nos.nice(19)\nwhile True: pass"]) for _ in range(3)]
        try:
            for process in (*busy, robot.programs["guard"], robot.programs["motion"]):
                assert process.pid
                os.sched_setaffinity(process.pid, core)
            page.stand_up()
            page.walk(2)
            assert page.state["status"] == "moving"
            undisturbed(robot)
        finally:
            for process in busy:
                process.kill()
                process.wait()


def _woke(process: int) -> int:
    """How many times its threads have gone to sleep."""
    texts = [path.read_text() for path in Path(f"/proc/{process}/task").glob("*/status")]
    return sum(int(text.partition("\nvoluntary_ctxt_switches:")[2].split()[0]) for text in texts)


def test_without_a_viewer_no_picture_is_made() -> None:
    """Q23. The camera's program is not even connected to the camera."""
    with Simulation(programs={"guard", "web", "camera"}) as robot:
        camera = robot.programs["camera"]
        assert camera.pid
        before, begun, used = _woke(camera.pid), time.monotonic(), use(camera.pid).seconds
        pause(robot.witness, 3)
        woke, used, passed = _woke(camera.pid) - before, use(camera.pid).seconds - used, time.monotonic() - begun
        assert woke < 15 * passed and used < passed / 2, (woke, used, passed)
        assert "is started" not in camera.log.read_text()


@pytest.mark.slow
def test_an_assistant_stays_below_its_ceiling() -> None:
    with Simulation() as robot:
        command = [sys.executable, "-m", "rospider_os.mcp"]
        with subprocess.Popen(
            command, env=robot.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        ) as session:
            assert session.stdin and session.stdout
            hello = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "x", "version": "1"}}
            calls = [("initialize", hello)]
            for _ in range(20):
                calls += [("tools/call", {"name": n, "arguments": {}}) for n in ("get_state", "take_picture")]
            for number, (method, more) in enumerate(calls):
                session.stdin.write(
                    json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": more}) + "\n"
                )
                session.stdin.flush()
                while (answer := json.loads(session.stdout.readline())).get("id") != number:
                    pass
                assert "result" in answer and not answer["result"].get("isError"), answer
                if number == 0:
                    session.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            held = use(session.pid).memory / MIB
            session.stdin.close()
        assert held < CEILINGS["mcp"], held


@pytest.mark.slow
async def test_bad_viewers_take_nothing_from_a_good_one() -> None:
    """Q24: one on a weak network, and one that asks for pictures and scans and never reads an answer."""

    async def good() -> dict[str, int]:
        with user(robot, "watch", 5, robot.password) as end:
            return await asyncio.to_thread(end)

    async def weak() -> list[int]:
        numbers, more = list[int](), dict[str, int]()
        address = f"ws://127.0.0.1:{port}/api/v1/sensors/camera"
        async with connect(
            address, additional_headers=key, max_queue=1, open_timeout=HANG, ping_interval=None
        ) as socket:
            while True:
                await socket.send(json.dumps({"want": {"color": "jpeg"}, "wait_ms": 5000} | more))
                answer = json.loads(await socket.recv())
                if "number" in answer:
                    await socket.recv()
                    numbers.append(answer["number"])
                    more = {"after": answer["number"]}
                    slow.append(answer["number"])

    async def deaf(name: str, want: dict[str, str]) -> None:
        address = robot.address.replace("http", "ws") + f"/api/v1/sensors/{name}"
        async with connect(
            address, additional_headers=key, max_queue=1, close_timeout=0.1, open_timeout=HANG, ping_interval=None
        ) as socket:
            socket.transport.pause_reading()
            for _ in range(20):
                await socket.send(json.dumps({"want": want, "wait_ms": 5000}))
            await asyncio.Event().wait()

    robot, slow = Simulation(), list[int]()
    await asyncio.to_thread(robot.__enter__)
    try:
        key = {"Authorization": f"Bearer {robot.key}"}
        web = robot.programs["web"]
        assert web.pid
        alone = await good()
        before = use(web.pid).memory / MIB
        async with weak_network(robot.port, 10_000) as port:
            others = [
                asyncio.create_task(work)
                for work in (weak(), deaf("camera", {"color": "raw", "depth": "raw"}), deaf("scan", {"scan": "raw"}))
            ]
            seen = await good()
            await until(lambda: len(slow) >= 3)
            assert not [task for task in others if task.done()]
            for task in others:
                task.cancel()
            await asyncio.gather(*others, return_exceptions=True)
        for name in SENSORS:  # shares of what was made: a slow computer makes less, alone and together
            assert saw(seen, name) > saw(alone, name) / 2, (alone, seen)
        assert saw(seen, "camera") > 2 * (len(slow) - 1) / (slow[-1] - slow[0]), (seen, slow)  # the weak one lost some
        held = use(web.pid).memory / MIB
        # What the bad ones cost, measured 19 MiB; what the program needs without them grows with the project.
        assert held - before < CEILINGS["web"] / 4, (before, held)
        assert held < CEILINGS["web"] * 3 / 4, held
        undisturbed(robot)
    finally:
        await asyncio.to_thread(robot.close)


@pytest.mark.slow
async def test_each_key_press_soon_moves_the_servos() -> None:
    """Q25, in rounds of the guard. The seconds are measured on the robot: tests/robot/key_to_servo.py."""
    robot = Simulation(physics=False, programs={"guard", "motion", "web"})
    await asyncio.to_thread(robot.__enter__)
    moved, ways = list[int](), list[int]()
    move = robot.judge.move

    def moves(t: float, wanted: Any, seconds: float) -> None:
        before = list(robot.judge.targets)
        move(t, wanted, seconds)
        if any(b is not None and a != b for a, b in zip(robot.judge.targets, before, strict=True)):
            moved.append(robot.witness.state["round"])

    robot.judge.move = moves  # type: ignore[method-assign]
    address = robot.address.replace("http", "ws") + "/api/v1/live"
    try:
        page = Client(
            await connect(
                address,
                additional_headers={"Authorization": f"Bearer {robot.key}"},
                open_timeout=HANG,
                ping_interval=None,
            )
        )
        await page.send("hello", rate=30)
        await until(lambda: page.state)
        page.lease = (await page.ask("take"))["lease"]
        for t in ("arm", "stand"):
            assert (await page.ask(t, lease=page.lease))["ok"]
        await page.becomes(status="ready", posture="standing")
        for i in range(20):
            await asyncio.sleep(0.1 + i * 0.0137)  # at every moment of a round
            moved.clear()
            missed = robot.witness.state["counters"]["plans_missed"]
            await page.ask("wish", lease=page.lease, velocity=[0.1, 0.0, 0.0])
            taken = robot.witness.state["round"]
            await until(lambda: moved)
            missed = robot.witness.state["counters"]["plans_missed"] - missed
            ways.append(moved[0] - taken - missed)
            seen = page.seen
            while page.state["round"] <= seen or page.state["status"] != "ready":  # an empty wish brings it to rest
                told = page.state["round"]
                await page.ask("wish", lease=page.lease)
                await until(lambda told=told: page.state["round"] > told)
        await page.close()
    finally:
        await asyncio.to_thread(robot.close)
    assert max(ways) <= 3, ways
