"""The library without the web server: a program on the robot speaks to the safety program itself, without a key."""

import asyncio
import json
import math
import os
import signal
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest

from hexodus import (
    ConnectionLost,
    Control,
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
from hexodus.wire.lines import Lines
from patience import HANG, until
from rospider_os import paths
from rospider_os.sim import Simulation
from rospider_os.transport import LineServer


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
    "move_joints": lambda c, robot: c.move_joints({"limb_yaw": 1.0}, seconds=600),
    "follow": lambda c, robot: c.follow([(300.0, {"limb_yaw": 1.0}), (600.0, {"limb_yaw": 0.0})]),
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

        _interrupt(begun, lambda: ENDED_BY_CTRL_C[name](c, robot))
        state = robot.state()
        assert (state.status, state.posture, state.holder) == ("ready", "standing", Party("program", "interrupted"))
        rest = state.joints.commanded
        assert c.walk(forward=0.1, seconds=0.5).commanded[0] > 0.02, "nothing of the movement before is left"
        yaw = list(robot.description.joints).index("limb_yaw")
        assert robot.state().joints.commanded[yaw] == pytest.approx(rest[yaw])


def test_ctrl_c_while_it_stands_up_changes_its_body_or_lies_down(sim: Simulation) -> None:
    with Robot() as robot, robot.control("interrupted") as c:
        c.arm()
        _interrupt(lambda: sim.witness.state["status"] == "moving", c.stand)
        until(lambda: robot.state().status == "ready")
        assert robot.state().posture in ("lying", "other"), "it holds where it is"
        c.stand()
        _interrupt(lambda: sim.witness.state["status"] == "moving", lambda: c.pose(height=0.09))
        bent = robot.state()
        assert bent.status == "ready"
        c.pose(height=0.09)
        assert robot.state().joints.commanded == pytest.approx(bent.joints.commanded, abs=0.001), "it was finished"
        _interrupt(lambda: sim.witness.state["status"] == "lying_down", c.lie_down)
        assert robot.state().force == "limp"


def _interrupt(begun: Callable[[], bool], call: Callable[[], object]) -> None:
    """Ctrl-C for this thread, once the robot moves."""

    def press() -> None:
        until(begun)
        signal.raise_signal(signal.SIGINT)

    pressing = threading.Thread(target=press)
    pressing.start()
    with pytest.raises(KeyboardInterrupt):
        call()
    pressing.join()


def test_a_path_from_an_elbow_outside_its_range(sim: Simulation) -> None:
    """The robot folds the arm first. The path then begins where the arm is, and ends at its goal; a walk goes after."""
    with Robot() as robot, robot.control("outside") as c:
        servos, i = sim.hardware.body.servos, list(robot.description.joints).index("limb_elbow")
        least = robot.description.joints["limb_elbow"].limits[0]
        with sim.hardware.lock:  # turned by hand
            place = servos.names.index("limb_elbow")
            servos.angle[place] = servos.wanted[place] = least - math.radians(10)
        until(lambda: (robot.state().joints.measured[i] or 0) < least - 0.1)
        c.arm()
        c.follow([(1.0, {"limb_elbow": -1.7}), (2.0, {"limb_elbow": -1.6, "limb_shoulder": 1.2})])
        state = robot.state()
        assert (state.status, state.joints.commanded[i]) == ("ready", pytest.approx(-1.6, abs=0.01))
        c.stand()
        assert c.walk(forward=0.1, seconds=1).commanded[0] == pytest.approx(0.1, abs=0.02)


async def test_the_form_to_await(sim: Simulation) -> None:
    async with aio.Robot() as robot, await robot.control("first walk") as c:
        await c.arm()
        await c.stand()
        assert (await c.walk(forward=0.1, seconds=1)).commanded[0] == pytest.approx(0.1, abs=0.02)
        walk = asyncio.create_task(c.walk(forward=0.1, seconds=600))
        async for state in robot.states():
            if state.status == "moving":
                break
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
        stopping = threading.Timer(0.1, lambda: robot.stop("too close"))
        stopping.start()
        with pytest.raises(Stopped) as stop:
            while True:
                c.drive(forward=0.02)
        stopping.join()
        assert (stop.value.reason, stop.value.by) == ("too close", Party("program", "fast"))


@pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning")  # httpx leaves a failed socket open
def test_what_only_the_web_server_has_says_so(sim: Simulation) -> None:
    with Robot() as robot, pytest.raises(NotSignedIn, match="No program key"):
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
        assert stop and stop.reason == "heard"
        sim.kill("guard")
        with pytest.raises(ConnectionLost):
            for _ in robot.states():
                pass


def test_nobody_there_and_no_permission(no_key: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HEXODUS_RUN", str(tmp_path / "none"))
    with pytest.raises(ConnectionLost, match="give the address of the robot"):
        Robot()
    if os.geteuid() == 0:
        pytest.skip("root may open everything")
    monkeypatch.setenv("HEXODUS_RUN", str(tmp_path))
    (tmp_path / "guard").mkdir()
    (tmp_path / "guard").chmod(0)
    with pytest.raises(ConnectionLost, match="rospider-ros and rospider-sensors"):
        Robot()
    (tmp_path / "guard").chmod(0o700)


def test_a_robot_of_a_later_release(sim: Simulation, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An installed library cannot be repaired: a state with words and fields that it does not know must not end it."""
    future = tmp_path / "run"
    (future / "settings").mkdir(parents=True)
    about = json.loads((sim.run / "settings/about.json").read_text())
    about["robot"]["new"] = about["new"] = {"of": "later"}
    (future / "settings/about.json").write_text(json.dumps(about))
    hello: dict[str, Any] = {}
    with Robot() as robot:
        hello |= robot._robot._link.hello  # pyright: ignore[reportPrivateUsage]
    new = {"status": "charging", "posture": "sitting", "playing": "wave", "supply": "solar", "wheels": [1]}

    async def talk(lines: Lines) -> None:
        with suppress(ConnectionError):
            await lines.read()
            await lines.send(json.dumps(hello | {"new": 1}).encode() + b"\n")
            while True:
                state = sim.witness.state | new | {"now": time.monotonic()}
                await lines.send(b'{"t":"news","now":1.0}\n', json.dumps(state).encode() + b"\n")
                await asyncio.sleep(0.03)

    ready, over = threading.Event(), threading.Event()

    async def serve() -> None:
        made = LineServer(future / "guard/ros.sock", talk, 4096)
        await made.start()
        ready.set()
        await asyncio.to_thread(over.wait)
        await made.close()

    (future / "guard").mkdir()
    serving = threading.Thread(target=lambda: asyncio.run(serve()))
    serving.start()
    assert ready.wait(HANG)
    monkeypatch.setenv("HEXODUS_RUN", str(future))
    try:
        with Robot() as robot:
            state = robot.state()
            assert (state.status, state.posture, state.supply) == ("not_known",) * 3
    finally:
        over.set()
        serving.join()
