"""Fixtures: joined settings in a folder of their own, the simulated robot, the launched bridge, a ROS program
that watches."""

import contextlib
import os
import re
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import rclpy
from rclpy.action import ActionClient
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.time import Time
from tf2_ros import Buffer, TransformListener

from hexodus_robot import settings
from patience import HANG
from patience import until as wait_until
from simulated import SimulatedRobot

TREE = Path(__file__).parents[3]
ENDED = ("lay_down", "released")  # control, by the program itself
SMALL = TREE / "tests/robots/small/robot.toml"


def make_run_folder(folder: Path, more: str = "") -> Path:
    """Joined settings as `python -m hexodus_robot.settings join` writes them, for a robot that does not run."""
    for name in ("run", "etc", "var"):
        (folder / name).mkdir()
        os.environ[f"HEXODUS_{name.upper()}"] = str(folder / name)
    text = 'format = 1\nrobot = "rospider"\nboard = "laptop"\npower = "lipo-3s"\n'
    (folder / "etc/robot.toml").write_text(text + more, encoding="utf-8")
    assert not settings.join_and_store().refused
    return folder / "run"


@contextlib.contextmanager
def simulated(robot: str | Path = "rospider") -> Iterator[SimulatedRobot]:
    """Real safety program, real walking program; the bridge that is launched next finds them. No web program: what it
    needs is not installed for ROS."""
    with SimulatedRobot(robot, web=False) as found:
        os.environ |= {name: value for name, value in found.sim.env.items() if name.startswith("HEXODUS_")}
        yield found


class Program:
    """A ROS program. It keeps the messages of every topic it listens to."""

    def __init__(self) -> None:
        rclpy.init()
        self.node = Node("watcher")
        self._executor = SingleThreadedExecutor()
        self._executor.add_node(self.node)
        self._thread = threading.Thread(target=self._executor.spin)
        self._thread.start()
        self.got: dict[str, list[Any]] = {}
        self._actions: dict[str, Any] = {}
        self.driven: list[Any] = []  # the states of a robot that must neither stop nor get out of control

    def close(self) -> None:
        self._executor.shutdown()
        self._thread.join()
        self.node.destroy_node()
        rclpy.shutdown()

    def listen(self, topic: str, kind: Any, *, kept: bool = False) -> list[Any]:
        got = self.got[topic] = []
        durability = DurabilityPolicy.TRANSIENT_LOCAL if kept else DurabilityPolicy.VOLATILE
        self.node.create_subscription(kind, topic, got.append, QoSProfile(depth=50, durability=durability))
        return got

    def forget(self, destroy: Callable[..., Any], *what: Any) -> None:
        """In the thread that waits for messages. What another thread destroys under its hands ends that thread, and
        no later call is ever answered."""
        self.wait(self._executor.create_task(destroy, *what))

    def call(self, kind: Any, service: str, **fields: Any) -> Any:
        client = self.node.create_client(kind, service)
        assert client.wait_for_service(HANG), f"no service {service}"
        return self.wait(client.call_async(kind.Request(**fields)))

    def send_goal(self, kind: Any, name: str, goal: Any, feedback: Any = None) -> Any:
        client = self._actions.get(name) or self._actions.setdefault(name, ActionClient(self.node, kind, name))
        assert client.wait_for_server(HANG), f"no action {name}"
        return self.wait(client.send_goal_async(goal, feedback_callback=feedback))

    def transform(self, frame: str, link: str) -> Any:
        """Where a link is now."""
        buffer = Buffer()
        listener = TransformListener(buffer, self.node)
        latest = Time()  # of those that arrive from now on
        self.until(lambda: buffer.can_transform(frame, link, latest))
        self.forget(listener.unregister)
        return buffer.lookup_transform(frame, link, latest).transform

    def wait(self, future: Any) -> Any:
        self.until(future.done)
        return future.result()

    def until(self, done: Callable[[], object]) -> Any:
        """`wait_until`, which fails at once when `driven` has stopped or is out of control: what the test waits for
        then never comes."""

        def found() -> object:
            if result := done():
                return result
            assert not (why := self._lost()), f"it cannot happen any more: {why}"
            return None

        return wait_until(found)

    def _lost(self) -> str:
        if not self.driven:
            return ""
        last = self.driven[-1]
        if last.status == "stopped":
            return f"the robot was stopped, {last.last_stop_reason}, by {last.last_stop_kind} {last.last_stop_name}"
        had = not last.in_control and any(state.in_control for state in self.driven)
        return f"control was lost, {last.last_end_reason}" if had and last.last_end_reason not in ENDED else ""

    def now(self, ago: float = 0.0) -> Any:
        nanoseconds = time.time_ns() - int(ago * 1e9)
        return Time(nanoseconds=nanoseconds).to_msg()


class Repeated:
    """Publishes the same message 20 times a second, with a fresh time, until it ends."""

    def __init__(self, program: Program, publisher: Any, message: Any, ago: float = 0.0) -> None:
        self._end = threading.Event()

        def loop() -> None:
            while not self._end.wait(0.05):
                message.header.stamp = program.now(ago)
                publisher.publish(message)

        self._thread = threading.Thread(target=loop)

    def __enter__(self) -> None:
        self._thread.start()

    def __exit__(self, *_: object) -> None:
        self._end.set()
        self._thread.join()


def speed(first: Any, last: Any) -> float:
    """Forward, in meters a second, by the times that two messages of `odom` carry."""
    times = [Time.from_msg(message.header.stamp).nanoseconds * 1e-9 for message in (first, last)]
    return (last.pose.pose.position.x - first.pose.pose.position.x) / (times[1] - times[0])


class Launched:
    """`ros2 launch hexodus_bridge FILE ARGUMENTS`, in a process group of its own."""

    def __init__(self, log: Path, *arguments: str) -> None:
        self._log = log
        with log.open("w", encoding="utf-8") as out:
            self.process = subprocess.Popen(
                ["ros2", "launch", "hexodus_bridge", *arguments],
                stdout=out, stderr=subprocess.STDOUT, start_new_session=True,
            )  # fmt: skip

    @property
    def log(self) -> str:
        return self._log.read_text(encoding="utf-8")

    def kill(self, program: str) -> None:
        """One of the programs it has started, the newest of that name."""
        pid = re.findall(rf"\[{program}-\d+\]: process started with pid \[(\d+)\]", self.log)[-1]
        os.kill(int(pid), signal.SIGKILL)

    def close(self) -> int:
        """Ends it as Ctrl-C does, and gives the exit code."""
        if self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGINT)
        try:
            return self.process.wait(HANG)
        except subprocess.TimeoutExpired:
            os.killpg(self.process.pid, signal.SIGKILL)
            raise


@pytest.fixture(scope="module")
def program() -> Iterator[Program]:
    program = Program()
    yield program
    program.close()


@pytest.fixture(scope="module")
def robot(program: Program) -> Iterator[SimulatedRobot]:
    """After `program`: while Zenoh starts, no other thread of this process runs, and the board would be silent."""
    with simulated() as robot:
        yield robot


@pytest.fixture(autouse=True)
def _left(request: pytest.FixtureRequest) -> None:
    """What one test did to the robot does not reach the next, nor its own repetition on a late computer."""
    if "robot" in request.fixturenames:
        request.getfixturevalue("robot").leave()
