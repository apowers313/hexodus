"""The library without the web server: a program on the robot speaks to the safety program itself, without a key."""

import asyncio
import json
import os
import signal
import socket
import threading
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

import pytest
from tests.system.driving import by_hand

from hexodus import (
    ConnectionLost,
    Control,
    ControlLost,
    Event,
    HeldByOther,
    NotArmed,
    NotSignedIn,
    OutOfLimits,
    Party,
    Refused,
    Robot,
    Stopped,
    aio,
)
from hexodus.link import _program  # pyright: ignore[reportPrivateUsage]
from hexodus.wire import clock
from hexodus.wire.lines import Lines
from hexodus_robot import paths
from hexodus_robot.sim import Simulation
from hexodus_robot.transport import LineServer
from patience import HANG, happens, meanwhile, until


def _built() -> bool:
    try:
        return paths.guard_program().is_file()
    except FileNotFoundError:
        return False


pytestmark = pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")


@pytest.fixture
def no_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("HEXODUS_ADDRESS", "HEXODUS_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))


@pytest.fixture
def sim(no_key: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[Simulation]:
    with Simulation(physics=False, programs={"guard", "motion"}) as robot:
        monkeypatch.setenv("HEXODUS_RUN", str(robot.run))
        until(lambda: "motion_missing" not in {w["code"] for w in robot.witness.state["warnings"]})
        yield robot


def test_a_walk_from_lying_to_lying(sim: Simulation) -> None:
    with Robot() as robot:
        assert robot.description.max_speed and robot.description.urdf.count("<joint")
        with robot.control("first walk") as c:
            with pytest.raises(NotArmed, match="Arm the robot first"):
                c.stand()
            c.arm()
            c.stand()
            assert robot.state().holder == Party("program", "first walk")
            assert c.walk(forward=0.1, seconds=1).commanded[0] == pytest.approx(0.1, abs=0.02)
            assert c.walk(forward=0.1, meters=0.05).estimated[0] == pytest.approx(0.05, abs=0.02)
            with pytest.raises(OutOfLimits) as limits:
                c.pose(height=0.5)
            assert limits.value.joint == "height"
            with Robot() as other, pytest.raises(HeldByOther, match="Program first walk is in control"):
                other.control("mine")
            c.lie_down()
        assert robot.state().force == "limp"


type Call = Callable[[Control, Robot], object]
ENDED_BY_CTRL_C: dict[str, Call] = {
    "walk": lambda c, robot: c.walk(forward=0.1, seconds=600),
    "walk so far": lambda c, robot: c.walk(forward=0.1, meters=50),
    "move_joints": lambda c, robot: c.move_joints({"limb_yaw": 1.0}, seconds=60),
    "follow": lambda c, robot: c.follow([(60.0, {"limb_yaw": 1.0}), (120.0, {"limb_yaw": 0.0})]),
}


@pytest.mark.parametrize("name", ENDED_BY_CTRL_C)
def test_ctrl_c_in_the_middle_of_a_movement(sim: Simulation, name: str) -> None:
    with Robot() as robot, robot.control("interrupted") as c:
        c.arm()
        c.stand()
        before = robot.state()

        def begun() -> bool:
            now = sim.witness.state
            turned = max(abs(a - b) for a, b in zip(now["commanded"], before.joints.commanded, strict=True))
            return bool(now["status"] == "moving" and turned > 0.01)

        _interrupt(sim, begun, lambda: ENDED_BY_CTRL_C[name](c, robot))
        state = robot.state()
        assert (state.status, state.posture, state.holder) == ("ready", "standing", Party("program", "interrupted"))
        rest = state.joints.commanded
        assert c.walk(forward=0.1, seconds=0.5).commanded[0] > 0.02, "nothing of the movement before is left"
        yaw = list(robot.description.joints).index("limb_yaw")
        # Had the arm gone on, it would be 0.01 further. The last digit of a state may still change after "ready".
        assert robot.state().joints.commanded[yaw] == pytest.approx(rest[yaw], abs=0.001)


def test_ctrl_c_while_it_stands_up_changes_its_body_or_lies_down(sim: Simulation) -> None:
    with Robot() as robot, robot.control("interrupted") as c:
        c.arm()
        _interrupt(sim, lambda: sim.witness.state["status"] == "moving", c.stand)
        until(lambda: robot.state().status == "ready")
        assert robot.state().posture in ("lying", "other"), "it holds where it is"
        c.stand()
        _interrupt(sim, lambda: sim.witness.state["status"] == "moving", lambda: c.pose(height=0.09))
        bent = robot.state()
        assert bent.status == "ready"
        c.pose(height=0.09)
        assert robot.state().joints.commanded == pytest.approx(bent.joints.commanded, abs=0.001), "it was finished"
        _interrupt(sim, lambda: sim.witness.state["status"] == "lying_down", c.lie_down)
        assert robot.state().force == "limp"


def _interrupt(sim: Simulation, begun: Callable[[], bool], call: Callable[[], object]) -> None:
    """Ctrl-C for this thread, once the robot moves. A call that failed before gets none: it would end all tests."""
    over, now = threading.Event(), clock.now()

    def press() -> None:
        try:  # the state before may tell of the movement before
            until(lambda: over.is_set() or (sim.witness.state["now"] > now and begun()))
        finally:
            if not over.is_set():
                signal.raise_signal(signal.SIGINT)

    pressing = threading.Thread(target=press)
    pressing.start()
    try:
        with pytest.raises(KeyboardInterrupt):
            call()
    finally:
        over.set()
        pressing.join()


def test_a_path_from_a_shoulder_outside_its_range(sim: Simulation, monkeypatch: pytest.MonkeyPatch) -> None:
    """The robot folds the arm first. The path then begins where the arm is, and ends at its goal; a walk goes after."""
    with Robot() as robot, robot.control("outside") as c:
        i = list(robot.description.joints).index("limb_shoulder")
        most = robot.description.joints["limb_shoulder"].limits[1]
        by_hand(sim, {"limb_shoulder": most + 0.15})
        until(lambda: (robot.state().joints.measured[i] or 0) > most + 0.1)
        c.arm()
        seen: list[dict[str, Any]] = []
        take = sim.witness._take  # pyright: ignore[reportPrivateUsage]

        def remember(message: dict[str, Any]) -> None:
            take(message)
            seen.append(message)

        monkeypatch.setattr(sim.witness, "_take", remember)
        c.follow([(1.0, {"limb_shoulder": 1.3}), (2.0, {"limb_shoulder": 1.2, "limb_elbow": -1.6})])
        folding = [message["commanded"][i] for message in seen if message.get("playing") == "rest_limb"]
        assert folding and folding[-1] < most - 0.1
        last = max(n for n, message in enumerate(seen) if message.get("playing") == "rest_limb")
        after = [message["commanded"][i] for message in seen[last:] if message["t"] == "state"]
        assert max(after) == pytest.approx(folding[-1], abs=0.01), "it does not go back to where the hand had left it"
        state = robot.state()
        assert (state.status, state.joints.commanded[i]) == ("ready", pytest.approx(1.2, abs=0.01))
        c.stand()
        assert c.walk(forward=0.1, seconds=1).commanded[0] == pytest.approx(0.1, abs=0.02)


async def test_the_form_to_await(sim: Simulation) -> None:
    async with aio.Robot() as robot, await robot.control("first walk") as c:
        await c.arm()
        await c.stand()
        assert (await c.walk(forward=0.1, seconds=1)).commanded[0] == pytest.approx(0.1, abs=0.02)
        walk = asyncio.create_task(c.walk(forward=0.1, seconds=600))
        await happens(lambda: walk.done() or sim.witness.state["status"] == "moving")
        walk.cancel()
        with pytest.raises(asyncio.CancelledError):
            await walk
        assert (await robot.state()).status == "ready"
        await c.lie_down()
        assert (await robot.state()).force == "limp"


def test_a_loop_without_a_pause_keeps_its_connection_and_a_stop_ends_it(sim: Simulation) -> None:
    """The safety program throws out who sends more than 20 messages in a round."""
    with Robot() as robot, robot.control("fast") as c:
        c.arm()
        c.stand()
        begun, count = robot.state().round, 0
        while robot.state().round < begun + 30:
            count += 1
            c.drive(forward=0.02)
        assert count >= 30
        here = robot.state().round

        def stop_soon() -> None:
            until(lambda: robot.state().round > here + 3)
            robot.stop("too close")

        with meanwhile(stop_soon), pytest.raises(Stopped) as stop:
            while True:
                c.drive(forward=0.02)
        assert (stop.value.reason, stop.value.by) == ("too close", Party("program", "fast"))


@pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning")  # httpx leaves a failed socket open
def test_what_only_the_web_server_has_says_so(sim: Simulation) -> None:
    with Robot() as robot, pytest.raises(NotSignedIn, match="No application key"):
        robot.meters()
    with Robot(key="any") as robot:
        with pytest.raises(ConnectionLost, match="web server"):
            robot.media()
        assert robot.state().status == "watching"  # and everything else goes on


def test_the_thirteenth_program(sim: Simulation) -> None:
    robots = [Robot() for _ in range(12)]
    with pytest.raises(Refused, match="Close each Robot") as full:
        Robot()
    assert full.value.code == "busy"
    for robot in robots:
        robot.close()
    until(_opens)


def _opens() -> bool:
    try:
        Robot().close()
    except Refused:
        return False
    return True


def test_a_safety_program_that_hangs_and_one_that_ends(sim: Simulation) -> None:
    with Robot() as robot:
        guard = sim.programs["guard"].pid
        assert guard
        os.kill(guard, signal.SIGSTOP)
        try:
            with pytest.raises(ConnectionLost):
                robot.stop("nobody hears it in time")
            with pytest.raises(ConnectionLost):
                robot.state()
        finally:
            os.kill(guard, signal.SIGCONT)
        robot.stop("heard")  # over a new connection, because the first one counts as lost
    with Robot() as robot:
        stop = robot.state().last_stop
        assert stop and (stop.reason, stop.by) == ("heard", Party("program", _program()))
        sim.kill("guard")
        with pytest.raises(ConnectionLost):
            for _ in robot.states():
                pass


def test_a_stop_while_nobody_takes_up_new_connections(sim: Simulation) -> None:
    """Tries that gave up stay in the queue of a safety program that hangs, until it is full."""
    with Robot() as robot:
        guard = sim.programs["guard"].pid
        assert guard
        os.kill(guard, signal.SIGSTOP)
        try:
            with pytest.raises(ConnectionLost):
                robot.stop("the connection is lost then")
            with suppress(BlockingIOError):
                while True:
                    with socket.socket(socket.AF_UNIX) as one:
                        one.setblocking(False)
                        one.connect(str(sim.run / "guard/ros.sock"))
            with pytest.raises(ConnectionLost, match="may still be moving"):
                robot.stop("it must say so, and not wait for ever")
            with pytest.raises(ConnectionLost, match="does not answer"):
                Robot()
        finally:
            os.kill(guard, signal.SIGCONT)


STOOD_STILL = 2.5  # seconds: longer than the silence after which a connection counts as lost


async def test_a_program_that_stood_still_itself_keeps_its_connection(sim: Simulation) -> None:
    """The robot sent states all the time, and they are read first."""
    async with aio.Robot() as robot:
        before = (await robot.state()).round
        time.sleep(STOOD_STILL)  # noqa: ASYNC251  a calculation without await
        async for state in robot.states():
            if state.round > before + 2 * STOOD_STILL / robot.description.round_seconds:
                break
        async with await robot.control("late") as c:
            await c.arm()
            await c.stand()
            walk = asyncio.create_task(c.walk(forward=0.1, seconds=600))
            await happens(
                lambda: walk.done() or sim.witness.state.get("walking")
            )  # "moving" is also the end of standing up
            time.sleep(STOOD_STILL)  # noqa: ASYNC251
            with pytest.raises(ControlLost) as lost:
                await walk
            assert lost.value.reason == "silent"
        async for state in robot.states():  # those of before are read in turn
            if state.holder is None:
                break


async def test_a_program_that_stood_still_before_its_walk_walks(sim: Simulation) -> None:
    """A robot at rest waits longer. The first wishes after that are made from old states, but sent just now."""
    async with aio.Robot() as robot, await robot.control("late") as c:
        await c.arm()
        await c.stand()
        walk = asyncio.create_task(c.walk(forward=0.1, seconds=1))
        time.sleep(STOOD_STILL)  # noqa: ASYNC251
        await walk
        assert (await robot.state()).holder is not None


@pytest.mark.parametrize("turns", [1, 3])
async def test_lying_down_is_finished_also_when_canceled_before_its_answer(sim: Simulation, turns: int) -> None:
    async with aio.Robot() as robot, await robot.control("canceled") as c:
        await c.arm()
        await c.stand()
        call = asyncio.create_task(c.lie_down())
        for _ in range(turns):  # of the loop: the command leaves, and nothing has come back
            await asyncio.sleep(0)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        assert (await robot.state()).force == "limp"


def test_nobody_there_and_no_permission(no_key: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HEXODUS_RUN", str(tmp_path / "none"))
    with pytest.raises(ConnectionLost, match="give the address of the robot"):
        Robot()
    if os.geteuid() == 0:
        pytest.skip("root may open everything")
    monkeypatch.setenv("HEXODUS_RUN", str(tmp_path))
    (tmp_path / "guard").mkdir()
    (tmp_path / "guard").chmod(0)
    with pytest.raises(ConnectionLost, match="hexodus-ros and hexodus-sensors"):
        Robot()
    (tmp_path / "guard").chmod(0o700)


# What a later release may put into a state and into the answer to a wish, beside what this one knows.
PARTY = {"kind": "gamepad", "name": "pad"}
LATER_FIELDS: dict[str, Any] = {
    "supply": "solar",
    "wheels": [1],
    "last_stop": {"round": 1, "now": 1.0, "by": PARTY, "reason": "asked", "new": 1},
    "last_end": {"now": 1.0, "who": PARTY, "reason": "closed", "new": 1},
    "gamepad": {"new": 1},
    "permission": {"new": 1},
}


def _later(message: dict[str, Any], words: dict[str, str]) -> dict[str, Any]:
    message["new"] = 1
    if message["t"] == "state":
        message |= LATER_FIELDS | words
        for name in ("walked", "walking", "holder", "battery"):
            if name in message:
                message[name]["new"] = 1
        if wish := message.get("wish"):
            wish["pose"]["yaw"], wish["until"] = 0.0, {"number": 3, "unit": "seconds", "amount": 2.0, "new": 1}
    elif message["t"] == "result":
        message["by"] = PARTY
    return message


@contextmanager
def _later_release(sim: Simulation, run: Path, words: dict[str, str]) -> Generator[None]:
    """The real robot, with something new in each line that it says."""
    (run / "settings").mkdir(parents=True)
    (run / "guard").mkdir()
    about = json.loads((sim.run / "settings/about.json").read_text())
    about["robot"]["new"] = about["new"] = {"of": "later"}
    (run / "settings/about.json").write_text(json.dumps(about))

    async def talk(program: Lines) -> None:
        guard = await Lines.connect(sim.run / "guard/ros.sock")

        async def back() -> None:
            while (line := await guard.read()) is not None:
                later = json.dumps(_later(json.loads(line), words)).encode()
                await program.send(later + b"\n", b'{"t":"news","now":1.0}\n')

        answering = asyncio.create_task(back())
        try:
            while (line := await program.read()) is not None:
                await guard.send(line + b"\n")
        finally:
            answering.cancel()
            await asyncio.wait([answering])
            await guard.close()

    ready, over = threading.Event(), threading.Event()

    async def serve() -> None:
        made = LineServer(run / "guard/ros.sock", talk, 4096)
        await made.start()
        ready.set()
        await asyncio.to_thread(over.wait)
        await made.close()

    serving = threading.Thread(target=lambda: asyncio.run(serve()))
    serving.start()
    assert ready.wait(HANG)
    try:
        yield
    finally:
        over.set()
        serving.join()


def test_a_robot_of_a_later_release(sim: Simulation, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An installed library cannot be repaired: words and fields that it does not know must not end it."""
    words = {"status": "charging", "posture": "sitting", "playing": "wave"}
    with _later_release(sim, tmp_path / "run", words):
        monkeypatch.setenv("HEXODUS_RUN", str(tmp_path / "run"))
        with Robot() as robot:
            state = robot.state()
            assert (state.status, state.posture, state.supply) == ("not_known",) * 3


def test_a_robot_of_a_later_release_moves(sim: Simulation, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _later_release(sim, tmp_path / "run", {}):
        monkeypatch.setenv("HEXODUS_RUN", str(tmp_path / "run"))
        with Robot() as robot, robot.control("old") as c:
            c.arm()
            c.stand()
            assert c.walk(forward=0.1, seconds=0.5).commanded[0] > 0.02
            assert c.walk(forward=0.1, meters=0.05).estimated[0] == pytest.approx(0.05, abs=0.02)
            c.pose(height=0.09)
            c.move_joints({"limb_yaw": 0.2}, seconds=0.5)
            c.follow([(0.5, {"limb_yaw": 0.0})])
            c.gripper(0.5)
            with pytest.raises(OutOfLimits):
                c.pose(height=0.5)
            assert robot.state().last_stop == Event(1, 1.0, "stopped", "asked", Party("gamepad", "pad"), None, None)
            c.lie_down()
