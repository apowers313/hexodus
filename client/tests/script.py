"""The other end of a connection that says what a real robot seldom or never says: it plays a script.

Every command gets what `answers` holds for it, every path what `pages` holds, and the state is what the test puts into
`state`. It knows one rule of a robot: who asked for control has it, in the state, until it gives it back. All is
checked against the contract before it leaves.
"""

import asyncio
import contextlib
import json
import threading
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect

from hexodus.codes import ERRORS
from hexodus.wire.messages import parse
from hexodus_robot import settings
from hexodus_robot.robotfile import load_robot, urdf_text
from hexodus_robot.settings import CalibrationFile
from hexodus_robot.settings.about import about
from hexodus_robot.settings.model import OwnerFile
from patience import HANG, until

KEY = "program-key-of-the-script"
ROUND = 1 / 30
LEASE = "abc123"


class Script:
    def __init__(self, *, ahead: float = 0.0) -> None:
        """ahead: seconds by which the robot's clock differs from that of this computer."""
        robot = load_robot("rospider")
        owner = OwnerFile.model_validate({"format": 1, "robot": "rospider", "board": "laptop", "power": "lipo-3s"})
        joined = settings.combine(robot, owner, CalibrationFile(format=1))
        told = about(joined, robot, settings.description(joined), "laptop")
        self.names, n = [joint.name for joint in robot.joint], len(robot.joint)
        self.ahead, self.round = ahead, 0
        self.pages: dict[str, Any] = {
            "robot": told.robot.model_dump(mode="json", by_alias=True, exclude_none=True),
            "robot/urdf": urdf_text("rospider").encode(),
            "stop": b"",
        }
        self.hello: dict[str, Any] = {
            "v": 1, "boot": "0b0c5c1e-3f0a-4a58-9a4e-1f6f3f0f7d11", "round_seconds": ROUND, "release": "0.1.0",
            "robot": "rospider", "client": 1, "joints": self.names, "offsets": [0] * n, "kind": "program",
            "name": "program", "interface": "1.0",
        }  # fmt: skip
        self.state: dict[str, Any] = {
            "status": "ready", "force": "holding", "posture": "standing", "supply": "on", "warnings": [], "cannot": {},
            "battery": {"voltage": 11.4}, "imu": [], "moved": [0.0, 0.0, 0.0], "gripped": False,
            "commanded": [0.0] * n, "measured": [0.0] * n, "taken": [None] * n, "temperature": [40.0] * n,
            "voltage": [11.0] * n, "health_taken": [None] * n, "holding": [True] * n, "counters": {},
        }  # fmt: skip
        self.answers: dict[str, dict[str, Any] | None] = {"take": {"lease": LEASE}, "wish": {"velocity": [0.1, 0, 0]}}
        self.when_answered: dict[str, Callable[[], object]] = {}  # command -> what happens as its answer leaves
        self.sensors: Sequence[str | bytes] = []  # the answer to every question for a sensor
        self.sensor_at_once = False  # it comes before the question, and ends the connection
        self.received: list[dict[str, Any]] = []
        self.asked: list[tuple[str, Any]] = []  # path and body of what came over HTTP
        self.sensor_connections = 0
        self._out: list[asyncio.Queue[str | None]] = []

    # ------------------------------------------------------------ what a test says

    def now(self) -> float:
        return time.monotonic() + self.ahead

    def call(self, function: Callable[[], object]) -> None:
        """Does it between two rounds, and waits for it."""
        done = threading.Event()
        self._loop.call_soon_threadsafe(lambda: (function(), done.set()))
        assert done.wait(HANG)

    @property
    def connections(self) -> int:
        return len(self._out)

    def later(self, seconds: float, function: Callable[[], object]) -> None:
        """From within `call`."""
        self._loop.call_later(seconds, function)

    def tell(self, t: str, **fields: Any) -> None:
        """One line to everybody. For `call`, or as part of an answer."""
        line = json.dumps({"t": t, "now": self.now()} | fields)
        parse("live.out", line)
        for out in self._out:
            out.put_nowait(line)

    def event(self, what: str, **more: Any) -> None:
        self.tell("event", round=self.round, what=what, **more)

    def hang_up(self, **last: Any) -> None:
        """last: the fields of the last line, which says why."""
        if last:
            self.tell("result", ok=False, **last)
        for out in self._out:
            out.put_nowait(None)

    def commands(self, kind: str) -> list[dict[str, Any]]:
        return [message for message in self.received if message["t"] == kind]

    # ------------------------------------------------------------ playing it

    @contextlib.contextmanager
    def serve(self, socket: Path | None = None, tls: tuple[Path, Path] | None = None) -> Generator[str]:
        """Runs in a thread; gives the address."""
        options: dict[str, Any] = {"uds": str(socket)} if socket else {"host": "127.0.0.1", "port": 0}
        if tls:
            options |= {"ssl_certfile": str(tls[0]), "ssl_keyfile": str(tls[1])}
        app = FastAPI()
        app.add_route("/api/v1/{path:path}", self._page, methods=["GET", "POST"])
        app.add_api_websocket_route("/api/v1/live", self._live)
        app.add_api_websocket_route("/api/v1/sensors/{name}", self._sensor)
        config = uvicorn.Config(app, log_level="critical", lifespan="off", ws="websockets-sansio", **options)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=lambda: asyncio.run(self._run(server)), daemon=True)
        thread.start()
        until(lambda: server.started)
        try:
            number = 0 if socket else server.servers[0].sockets[0].getsockname()[1]
            yield str(socket) if socket else f"http{'s' if tls else ''}://127.0.0.1:{number}"
        finally:
            server.should_exit = server.force_exit = True
            self.call(self.hang_up)
            thread.join()

    async def _run(self, server: uvicorn.Server) -> None:
        self._loop = asyncio.get_running_loop()
        rounds = asyncio.create_task(self._rounds())
        await server.serve()
        rounds.cancel()

    async def _rounds(self) -> None:
        while True:
            self.round += 1
            self.state["round"] = self.round
            self.tell("state", **self.state)
            await asyncio.sleep(ROUND)

    def _knows(self, headers: Mapping[str, str]) -> bool:
        return headers.get("authorization") == f"Bearer {KEY}"

    async def _page(self, request: Request) -> Response:
        path, body = request.url.path.removeprefix("/api/v1/"), await request.body()
        self.asked.append((path, json.loads(body) if body else None))
        code, found = None, self.pages.get(path)
        if not self._knows(request.headers):
            code = "not_signed_in"
        elif found is None:
            code = "not_found"
        elif isinstance(found, str):
            code = found
        if code:
            error = {"error": {"code": code, "message": ERRORS[code].text}}
            return Response(json.dumps(error), ERRORS[code].http, media_type="application/json")
        return Response(found if isinstance(found, bytes) else json.dumps(found))

    async def _live(self, socket: WebSocket) -> None:
        await socket.accept()
        await socket.receive_text()
        out = asyncio.Queue[str | None]()
        hello = {"t": "hello", "now": self.now(), "round": self.round} | self.hello
        await socket.send_text(json.dumps(hello))
        self._out.append(out)
        writer = asyncio.create_task(self._write(socket, out))
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            while True:
                self._answer(out, await socket.receive_text())
        writer.cancel()
        self._out.remove(out)

    async def _write(self, socket: WebSocket, out: asyncio.Queue[str | None]) -> None:
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            while (line := await out.get()) is not None:
                await socket.send_text(line)
            await socket.close()

    def _answer(self, out: asyncio.Queue[str | None], line: str) -> None:
        parse("live.in", line)
        message = json.loads(line)
        self.received.append(message)
        fields = self.answers.get(message["t"], {})
        if fields is None:
            return
        if message["t"] == "take" and "error" not in fields:
            self.state["holder"] = {"kind": "program", "name": message["name"], "client": 1, "since": self.now()}
        elif message["t"] == "release":
            self.state.pop("holder", None)
        if "id" in message:
            result = {"t": "result", "now": self.now(), "id": message["id"], "ok": "error" not in fields} | fields
            parse("live.out", json.dumps(result))
            out.put_nowait(json.dumps(result))
        self.when_answered.get(message["t"], lambda: None)()

    async def _sensor(self, socket: WebSocket) -> None:
        await socket.accept()
        self.sensor_connections += 1
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            while True:
                if not self.sensor_at_once:
                    await socket.receive_text()
                for part in self.sensors:
                    await (socket.send_text(part) if isinstance(part, str) else socket.send_bytes(part))
                if self.sensor_at_once:
                    await socket.close()
                    break
        self.sensor_connections -= 1
