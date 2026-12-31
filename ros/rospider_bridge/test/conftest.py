"""Fixtures: joined settings in a folder of their own, a fake robot, the launched bridge, a ROS program that watches."""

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

from fake_robot import FakeRobot
from rospider_os import settings

HANG = 60.0  # seconds after which a test that waits has failed. It only ends a hang, however slow the computer is.
ROBOTS = {
    "rospider": 'format = 1\nrobot = "rospider"\nboard = "laptop"\npower = "lipo-3s"\n',
    "small": 'format = 1\nrobot = "small"\nboard = "laptop"\npower = "bench-supply"\n',
}


def make_run_folder(folder: Path, robot: str = "rospider", more: str = "") -> Path:
    """Joined settings as `python -m rospider_os.settings join` writes them."""
    for name in ("run", "etc", "var"):
        (folder / name).mkdir()
        os.environ[f"ROSPIDER_{name.upper()}"] = str(folder / name)
    (folder / "etc/robot.toml").write_text(ROBOTS[robot] + more, encoding="utf-8")
    assert not settings.join_and_store().refused
    return folder / "run"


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
        wait_until(lambda: buffer.can_transform(frame, link, latest))
        listener.unregister()
        return buffer.lookup_transform(frame, link, latest).transform

    @staticmethod
    def wait(future: Any, seconds: float = HANG) -> Any:
        wait_until(future.done, seconds)
        return future.result()

    def now(self, ago: float = 0.0) -> Any:
        nanoseconds = time.time_ns() - int(ago * 1e9)
        return Time(nanoseconds=nanoseconds).to_msg()


def wait_until(ready: Callable[[], Any], seconds: float = HANG) -> Any:
    end = time.monotonic() + seconds
    while not (value := ready()):
        assert time.monotonic() < end, "it did not happen"
        time.sleep(0.01)
    return value


class Launched:
    """`ros2 launch rospider_bridge FILE ARGUMENTS`, in a process group of its own."""

    def __init__(self, log: Path, *arguments: str) -> None:
        self._log = log
        with log.open("w", encoding="utf-8") as out:
            self.process = subprocess.Popen(
                ["ros2", "launch", "rospider_bridge", *arguments],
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
def run_folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_run_folder(tmp_path_factory.mktemp("robot"))


@pytest.fixture(scope="module")
def robot(run_folder: Path) -> Iterator[FakeRobot]:
    with FakeRobot(run_folder) as robot:
        yield robot
