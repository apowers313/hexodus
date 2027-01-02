"""The way to the robot on the robot itself: its own sockets, without the web server, and so without a key.

Who may open them, two groups of the system say. The safety program checks what comes here like all else. Another
computer can use this way too when SSH forwards the sockets, as it does for ROS.
"""

import contextlib
import errno
import json
import os
import socket
import time
from collections.abc import Generator
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hexodus.errors import ConnectionLost, Refused, RobotError, from_answer
from hexodus.wire.connection import Connection
from hexodus.wire.lines import BlockingLines, LineTooLong
from hexodus.wire.messages import Refusal
from hexodus.wire.messages.guard import RosHello, Stop

if TYPE_CHECKING:
    from hexodus.remote import Web

CONNECTING = 5.0  # seconds


def run_dir() -> Path:
    return Path(os.environ.get("HEXODUS_RUN") or "/run/rospider")


def _no_way(path: Path, error: OSError) -> ConnectionLost:
    if isinstance(error, PermissionError):
        return ConnectionLost(
            f"This account may not open {path}. An administrator of the robot can put it into the groups rospider-ros "
            "and rospider-sensors; that counts from its next sign-in on."
        )
    if error.errno in (errno.EAGAIN, errno.ENOTCONN):  # its queue of new connections is full
        return ConnectionLost("The robot does not answer. It may still be moving")
    hint = "" if path.parent.exists() else " On another computer, give the address of the robot."
    return ConnectionLost(f"No connection to the robot at {path}: {error.strerror or error}.{hint}")


class Local:
    """The robot of this computer, or a simulated one whose folder HEXODUS_RUN names."""

    def __init__(self, run: Path, key: str | None) -> None:
        self._run, self._key = run, key
        self._guard = run / "guard/ros.sock"  # ROS and programs share it; `kind` tells them apart
        self._sockets: dict[str, str] = {}
        self._web: Web | None = None
        self._name = ""

    @property
    def web(self) -> "Web":
        """For what only the web server has. Raises NotSignedIn without a key."""
        from hexodus.remote import Web, find_address, find_key

        if self._web is None:
            self._web = Web(find_address(str(self._run / "web/api.sock")), find_key(self._key))
        return self._web

    def close(self) -> None:
        if self._web:
            self._web.close()

    async def open(self, name: str) -> Connection:
        """Raises RobotError."""
        self._name = name
        try:
            return await Connection.open(self._guard, _hello(name))
        except Refusal as refusal:
            if isinstance(refusal.__cause__, OSError) and not isinstance(refusal.__cause__, TimeoutError):
                raise _no_way(self._guard, refusal.__cause__) from refusal
            if refusal.code == "busy":
                text = "Too many programs are connected to the robot. Close each Robot that is no longer used."
                raise Refused(text, "busy") from refusal
            if refusal.code == "bad_message":
                text = f"The robot speaks another version of the messages. {refusal.text}. "
                text += "Install the hexodus that fits the robot's release."
                raise Refused(text, "not_supported") from refusal
            raise from_answer({"error": refusal.code, "message": refusal.text}) from refusal

    def about(self) -> tuple[dict[str, Any], str]:
        """What the robot is, and its drawing."""
        path = self._run / "settings/about.json"
        try:
            found = json.loads(path.read_bytes())
        except OSError as error:
            raise _no_way(path, error) from error
        self._sockets = found["sockets"]
        return found["robot"], found["urdf"]

    @contextlib.contextmanager
    def sensor(self, name: str) -> Generator["SensorSocket"]:
        file = self._sockets[name]
        path = self._run / "sensors" / Path(file).stem / file
        try:
            found = SensorSocket(path)
        except PermissionError as error:
            raise _no_way(path, error) from error
        except OSError as error:
            raise _not_running() from error
        with contextlib.closing(found):
            yield found

    def stop(self, reason: str, seconds: float) -> None:
        """On a connection of its own."""
        until = time.monotonic() + seconds
        try:
            with contextlib.closing(BlockingLines(self._guard, connecting=seconds)) as lines:
                lines.send(_hello(self._name).to_line() + Stop(t="stop", v=1, id=1, reason=reason).to_line())
                while (rest := until - time.monotonic()) > 0:
                    for line in map(json.loads, lines.wait(rest)):
                        if line["t"] == "result" and line.get("id") == 1:
                            return  # it refuses none
        except (OSError, LineTooLong) as error:
            raise _no_way(self._guard, error) if isinstance(error, OSError) else ConnectionLost(str(error)) from error
        raise ConnectionLost(f"No answer within {seconds:.2g} s. The robot may still be moving")


def _hello(name: str) -> RosHello:
    return RosHello(t="hello", v=1, kind="program", name=name)


def _not_running() -> RobotError:
    text = "The program of this sensor does not answer. If it has ended, it starts again by itself."
    return Refused(text, "sensor_missing")


class SensorSocket:
    """A sensor's own socket, read like the WebSocket of the web server: a line, then the bytes of each of its parts."""

    def __init__(self, path: Path) -> None:
        self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self._socket.settimeout(CONNECTING)
            self._socket.connect(str(path))
        except OSError:
            self._socket.close()
            raise
        self._file = self._socket.makefile("rb")
        self._due: list[int] = []  # bytes of the parts that follow

    def send(self, text: str) -> None:
        self._socket.sendall(text.encode() + b"\n")

    def recv(self, timeout: float | None = None) -> str | bytes:
        self._socket.settimeout(timeout)
        if self._due:
            count = self._due.pop(0)
            data = self._file.read(count)
            if len(data) < count:
                raise _not_running()
            return data
        line = self._file.readline()
        if not line.endswith(b"\n"):
            raise _not_running()
        self._due = [part["bytes"] for part in json.loads(line).get("parts", ())]
        return line.decode()

    def close(self) -> None:
        self._file.close()
        self._socket.close()
