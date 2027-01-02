"""The one thing that the simulator has of the host's update service: shutting down. It asks the guard as a real one
does, and then only says so. Nothing here turns a computer off; who runs the simulator ends it
(`python -m hexodus_robot.sim`)."""

import json
import socket
import threading
from pathlib import Path

from hexodus.wire.lines import BlockingLines
from hexodus.wire.messages import parse
from hexodus_robot.messages.update import UpdateResult


class Host(threading.Thread):
    def __init__(self, run: Path) -> None:
        super().__init__(daemon=True)
        self.off = threading.Event()  # it was told to shut down
        self._guard, self._lock = run / "guard/service.sock", list[BlockingLines]()
        self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._socket.bind(str(run / "update.sock"))
        self._socket.listen()

    def run(self) -> None:
        while True:
            try:
                connection, _ = self._socket.accept()
            except OSError:  # closed
                return
            with connection, connection.makefile("rb") as lines:
                answer = self._answer(lines.readline(200))
                connection.sendall(answer.to_line())
                if answer.ok:
                    self.off.set()

    def _answer(self, line: bytes) -> UpdateResult:
        if parse("update.sock.in", line).t != "power_off":
            return UpdateResult(t="result", ok=False, error="not_supported", message="The simulator cannot do that.")
        try:
            error = self._lock_guard()
        except OSError:
            error = "guard_silent"
        return UpdateResult(t="result", ok=not error, error=error or None)

    def _lock_guard(self) -> str:
        """Only the guard knows whether a servo holds. Nobody can arm the robot until `start_again`."""
        self.start_again()
        guard = BlockingLines(self._guard)
        self._lock.append(guard)
        guard.send(b'{"t":"hello","v":1,"name":"update service","state":false}\n{"t":"lock","v":1,"id":1}\n')
        while lines := guard.wait(5):
            for answer in map(json.loads, lines):
                if answer["t"] == "result":
                    return "" if answer["ok"] else answer.get("error", "motors_on")
        return "guard_silent"

    def start_again(self) -> None:
        """As if somebody had turned it off and on."""
        self.off.clear()
        while self._lock:
            self._lock.pop().close()

    def close(self) -> None:
        self._socket.shutdown(socket.SHUT_RDWR)
        self._socket.close()
        self.start_again()
