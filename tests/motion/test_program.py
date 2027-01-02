"""The walking program as it is started: against a guard made of a few lines, and against the real one."""

import contextlib
import json
import math
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from tests.robots.block import hand_over

from hexodus import ControlLost, Moved, Robot, Stopped
from hexodus.order import seen_from
from hexodus.wire.messages import parse
from hexodus_robot import paths, settings
from hexodus_robot.motion.rules import Rules
from hexodus_robot.motion.trial import robot_for
from hexodus_robot.sim import Simulation
from hexodus_robot.sim.world import World
from patience import HANG, meanwhile, pause, until

ROBOT, _, STANDING = robot_for("rospider")
NAMES = list(ROBOT.joints)
LEASE = "0123456789abcdef"


class Guard:
    """The other end of motion.sock."""

    def __init__(self, listener: socket.socket) -> None:
        self._socket, _ = listener.accept()
        self._socket.settimeout(HANG)
        self._lines = self._socket.makefile("rb")
        self.round, self.commanded = 100, STANDING.tolist()
        assert json.loads(self._lines.readline())["t"] == "hello"

    def hello(self, joints: list[str] = NAMES) -> None:
        self.send(
            {"t": "hello", "v": 1, "boot": "0" * 36, "round": self.round, "round_seconds": ROBOT.round_seconds}
            | {"release": "x", "robot": "rospider", "client": 1, "joints": joints, "offsets": [None] * len(joints)}
        )

    def send(self, message: dict[str, Any]) -> None:
        line = json.dumps(message | {"now": time.monotonic()})
        parse("motion.sock.out", line, exact=True)
        self._socket.sendall(line.encode() + b"\n")

    def ask(self, plans: bool = True, **more: Any) -> None:
        self.round += 1
        n = len(NAMES)
        message: dict[str, Any] = {
            "t": "round",
            "round": self.round,
            "plans": plans,
            "imu": [],
            "last_plan": {"used": "first"},
        }
        message |= {"commanded": self.commanded, "measured": [None] * n, "taken": [None] * n}
        if plans:
            wish: dict[str, Any] = {"velocity": [0.1, 0, 0], "pose": {}, "joints": {}, "within": 0.1}
            message |= {"lease": LEASE, "wish": wish}
        self.send(message | more)

    def plan(self) -> Any:
        return parse("motion.sock.in", self._lines.readline(), exact=True)

    def close(self) -> None:
        self._lines.close()
        self._socket.close()


@pytest.fixture
def folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("RUN", "ETC", "VAR"):
        (tmp_path / name).mkdir()
        monkeypatch.setenv(f"HEXODUS_{name}", str(tmp_path / name))
    settings.join_and_store()
    return tmp_path


@contextlib.contextmanager
def program(**more: Any) -> Generator[subprocess.Popen[str]]:
    command = [sys.executable, "-m", "hexodus_robot.motion"]
    with subprocess.Popen(command, stderr=subprocess.PIPE, text=True, **more) as process:
        try:
            yield process
        finally:
            process.kill()


@pytest.fixture
def listener(folders: Path) -> Iterator[socket.socket]:
    with socket.socket(socket.AF_UNIX) as listening:
        door = folders / "RUN/guard/motion.sock"
        door.parent.mkdir()
        listening.bind(str(door))
        listening.listen()
        listening.settimeout(HANG)
        yield listening


def test_rounds_and_plans(listener: socket.socket) -> None:
    rules = Rules(ROBOT)
    with program() as process:
        guard = Guard(listener)
        guard.hello()
        guard.ask(plans=False)
        speed = 0.0
        for _ in range(60):
            guard.ask()
            plan = guard.plan()
            assert (plan.for_, plan.lease) == (guard.round + 1, LEASE)
            rows = np.array([plan.q1, plan.q2, *(point.q for point in plan.ending)])
            assert rules.broken(np.array(guard.commanded), rows, [point.s for point in plan.ending]) is None
            guard.commanded, speed = plan.q1, plan.velocity_estimate[0]
        assert speed > 0.05
        [locked] = [line for line in Path(f"/proc/{process.pid}/status").read_text().splitlines() if "VmLck" in line]
        # Two rounds at once: only the newest is answered.
        guard.ask()
        guard.ask()
        while (plan := guard.plan()).for_ != guard.round + 1:
            assert plan.for_ == guard.round
        # A new time of plans begins at rest, though the round without plans was read together with the next.
        guard.commanded = STANDING.tolist()
        guard.ask(plans=False)
        guard.ask(wish={"velocity": [0, 0, 0], "pose": {}, "joints": {}, "within": 0.1})
        plan = guard.plan()
        assert plan.done
        assert np.array(plan.q1) == pytest.approx(STANDING, abs=1e-4)
        # A guard that starts again is found again.
        guard.close()
        guard = Guard(listener)
        guard.hello()
        guard.ask()
        assert guard.plan().for_ == guard.round + 1
        process.send_signal(signal.SIGTERM)
        assert process.wait(HANG) == 0
        assert process.stderr is not None
        # A page from the card would make a plan late. Where the memory may not be locked, as here perhaps, it says so.
        assert int(locked.split()[1]) or "The memory is not locked" in process.stderr.read()
        guard.close()


def test_it_ends_when_the_guard_has_other_joints(listener: socket.socket) -> None:
    with program() as process:
        guard = Guard(listener)
        guard.hello(NAMES[::-1])
        assert process.wait(HANG) == 1
        assert process.stderr is not None
        assert "other joints" in process.stderr.read()
        guard.close()


def test_a_robot_that_does_not_walk(folders: Path) -> None:
    (folders / "ETC/robot.toml").write_text('format = 1\nrobot = "small"\n')
    settings.join_and_store()
    with program() as process:
        assert process.stderr is not None
        assert "does not walk" in process.stderr.readline()
        process.send_signal(signal.SIGTERM)
        assert process.wait(HANG) == 0


def test_a_gait_that_refuses_the_robot_is_told_once(folders: Path) -> None:
    """An end would only make systemd start it again, every second without end."""
    own = folders / "ETC/gaits/picky"
    own.mkdir(parents=True)
    (own / "__init__.py").write_text(
        "class Body:\n    def __init__(self, *_):\n        raise ValueError('needs three legs')\n"
    )
    owner = 'format = 1\nrobot = "rospider"\nboard = "laptop"\npower = "lipo-3s"\n[motion]\nprogram = "picky"\n'
    (folders / "ETC/robot.toml").write_text(owner)
    settings.join_and_store()
    with program() as process:
        assert process.stderr is not None
        assert process.stderr.readline() == "motion: needs three legs\n"
        process.send_signal(signal.SIGTERM)
        assert process.wait(HANG) == 0


def _built() -> bool:
    try:
        return paths.guard_program().is_file()
    except FileNotFoundError:
        return False


@pytest.mark.slow
@pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")
def test_it_walks_and_stops_on_the_simulated_robot() -> None:
    with Simulation() as robot, Robot(robot.address, robot.key) as client:
        world = robot.hardware.body
        assert isinstance(world, World)

        def place() -> tuple[float, float, float, float]:
            with robot.hardware.lock:
                (x, y, z), _, _, turned = world.place()
            return float(x), float(y), float(z), float(turned)

        with client.control("test") as control:
            control.arm()
            control.stand()
            for velocity in ((0.15, 0.0, 0.0), (0.0, 0.1, 0.0), (0.0, 0.0, 0.5)):
                x, y, _, turned = place()
                moved = control.walk(*velocity, seconds=4)
                x1, y1, z1, turned1 = place()
                i = velocity.index(max(velocity))
                went = (np.hypot(x1 - x, y1 - y), np.hypot(x1 - x, y1 - y), abs(turned1 - turned))[i]
                assert went == pytest.approx(4 * velocity[i], rel=0.2), (velocity, moved)
                assert z1 == pytest.approx(0.092, abs=0.01)
            for pose in ((0.06, 0.0, 0.0), (0.12, 0.1, -0.05), (0.06, 0.15, 0.15), (0.09, 0.0, 0.0)):
                control.pose(*pose)
                assert place()[2] == pytest.approx(pose[0], abs=0.01)
            _stopped(client, 1.3, lambda: control.walk(0.15, seconds=4), robot)


def _seen(start: tuple[float, float, float], end: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, turned = seen_from(start, end)
    return x, y, math.remainder(turned, 2 * math.pi)


@pytest.mark.slow
@pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")
@pytest.mark.parametrize("carpet", [False, True])
def test_walks_that_end_by_themselves_on_the_simulated_robot(carpet: bool) -> None:
    """Measured with the lidar. By steps the body comes 0 to 7 % less far, on the carpet a quarter or more."""
    with Simulation() as robot, Robot(robot.address, robot.key) as client:
        world = robot.hardware.body
        assert isinstance(world, World)

        def place() -> tuple[float, float, float]:
            with robot.hardware.lock:
                (x, y, _), _, _, turned = world.place()
            return float(x), float(y), float(turned)

        def walk(velocity: tuple[float, float, float], **end: Any) -> Moved:
            before = place()
            moved = control.walk(*velocity, **end)
            assert client.state().status == "ready"
            went = _seen(before, place())
            print(velocity, end, "said", moved.estimated, "simulated", went)
            if "steps" not in end:
                assert moved.by == "lidar"
                assert went[:2] == pytest.approx(moved.estimated[:2], abs=0.03)
            assert went[2] == pytest.approx(moved.estimated[2], abs=0.12)
            return moved

        with client.control("test") as control:
            control.arm()
            control.stand()
            if carpet:
                robot.hardware.fault("carpet")
            fast = 0.06 if carpet else 0.15  # faster, the feet lift less, and on the carpet it comes half its way
            aside = 0.04 if carpet else 0.1
            for velocity, meters in (
                ((fast, 0.0, 0.0), 0.5), ((-fast, 0.0, 0.0), 0.5), ((0.05, 0.0, 0.0), 0.2), ((0.0, aside, 0.0), 0.3),
                ((0.0, -aside, 0.0), 0.3), ((aside, aside / 2, 0.0), 0.3),
                *([] if carpet else [((0.1, 0.0, 0.3), 0.4)]),
            ):  # fmt: skip
                moved = walk(velocity, meters=meters)
                ordered, came = np.array(moved.commanded[:2]), np.array(moved.estimated[:2])
                along = ordered / np.hypot(*ordered)
                # It ends in the round nearest to the goal: 5 mm of way at 0.15 m/s, and as much again for what the
                # lidar measures wrong. To the side nothing steers it, on the carpet the feet slide 22 mm.
                assert came @ along == pytest.approx(ordered @ along, abs=0.01)
                assert along[0] * came[1] - along[1] * came[0] == pytest.approx(0, abs=0.03)
            for turn in (0.5, -0.5):
                moved = walk((0.0, 0.0, turn), radians=math.pi / 2)
                # One round at 0.5 rad/s is 0.017 rad.
                assert moved.estimated == pytest.approx((0, 0, math.copysign(math.pi / 2, turn)), abs=0.017)
            for steps in (1, 2, 5):
                lengths = walk((0.15, 0.0, 0.0), steps=steps).estimated[0]
                assert robot.witness.state["walked"]["gone"] == steps
                assert 0.05 * steps < lengths < 0.15 * steps
        assert robot.witness.state["counters"]["plans_refused"] == 0


@pytest.mark.slow
@pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")
@pytest.mark.parametrize("why", ["stop", "control given back", "program closed"])
def test_a_walk_of_a_distance_that_ends_in_the_middle(why: str) -> None:
    with Simulation() as robot, Robot(robot.address, robot.key) as client, client.control("test") as control:
        world = robot.hardware.body
        assert isinstance(world, World)
        control.arm()
        control.stand()

        def interrupt() -> None:
            until(lambda: robot.witness.state.get("walked", {}).get("gone", 0) > 0.1)
            if why == "stop":
                client.stop("a cat")
            elif why == "control given back":
                control.release()
            else:
                client.close()

        with robot.hardware.lock:
            before = world.place()[0][0]
        meddler = threading.Thread(target=interrupt)
        meddler.start()
        with pytest.raises(
            Stopped if why == "stop" else ControlLost, match="of 3 meters far, measured with the lidar"
        ) as ended:
            control.walk(forward=0.15, meters=3)
        meddler.join()
        until(lambda: robot.witness.state["status"] in ("stopped", "watching"))
        assert ended.value.moved is not None
        assert 0.09 < ended.value.moved[0] < 2.9
        with robot.hardware.lock:
            went = world.place()[0][0] - before
        assert went == pytest.approx(robot.witness.state["moved"][0], abs=0.05)
        # What was told is a little less: it does not hold the way of coming to rest.
        assert -0.005 < robot.witness.state["moved"][0] - ended.value.moved[0] < 0.06


def _stopped(client: Robot, seconds: float, moves: Callable[[], object], robot: Simulation) -> None:
    def stop() -> None:
        until(lambda: robot.witness.state["status"] == "moving")
        pause(robot.witness, seconds)
        client.stop()

    with meanwhile(stop), pytest.raises(Stopped):
        moves()
    until(lambda: robot.witness.state["status"] == "stopped")
    assert robot.witness.state["counters"]["plans_refused"] == 0


@pytest.mark.slow
@pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")
@pytest.mark.parametrize("what", ["limb", "pose", "gripper"])
def test_a_stop_while_it_stands_and_moves(what: str) -> None:
    with Simulation() as robot, Robot(robot.address, robot.key) as client, client.control("test") as control:
        control.arm()
        control.stand()
        control.gripper(1.0)
        moves: dict[str, Callable[[], object]] = {
            "limb": lambda: control.move_joints({"limb_yaw": 0.8}, seconds=3),
            "pose": lambda: control.pose(0.06, 0.1, 0.1),
            "gripper": lambda: control.gripper(0.0),
        }
        _stopped(client, 0.4, moves[what], robot)


@pytest.mark.slow
@pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")
@pytest.mark.parametrize("stop", [True, False])
def test_the_gripper_and_a_block(stop: bool) -> None:
    """A Stop when it has just touched the block; and a block that is taken away while it is held."""
    gripper = NAMES.index("gripper")
    with Simulation() as robot, Robot(robot.address, robot.key) as client, client.control("test") as control:
        world = robot.hardware.body
        assert isinstance(world, World)
        control.arm()
        control.stand()
        control.move_joints({"limb_shoulder": 0.4, "limb_elbow": -0.4, "limb_wrist": 0.0, "gripper": 0.6}, seconds=2)
        pause(robot.witness, 0.5)
        with robot.hardware.lock:
            hand_over(world)
        if stop:
            _stopped(client, 0.85, lambda: control.gripper(0.0), robot)
            held = robot.witness.state["commanded"][gripper]
            assert abs(held - robot.witness.state["measured"][gripper]) < 0.087
            pause(robot.witness, 3)  # as long as the guard needs to call a joint blocked
            assert robot.witness.state["commanded"][gripper] == held
            return
        assert control.gripper(0.0)
        with robot.hardware.lock:
            world.data.joint("block").qpos[:3] = [2, 2, 0.1]
        assert not control.gripper(0.0)
        closed = ROBOT.joints["gripper"].limits[0] + 0.01
        until(lambda: robot.witness.state["commanded"][gripper] <= closed)
        assert not robot.witness.state["gripped"]
