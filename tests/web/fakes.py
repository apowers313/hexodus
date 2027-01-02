"""Small stand-ins for guard and update service, and clients for the web program."""

import asyncio
import json
from typing import Any

import httpx
from websockets.asyncio.client import ClientConnection, connect, unix_connect

from hexodus.wire import clock
from hexodus.wire.lines import Lines
from hexodus.wire.messages import MAX_TO_GUARD, parse
from hexodus.wire.messages.guard import GuardHello, RoundOnly, State, WebHello
from hexodus_robot import paths
from hexodus_robot.transport import LineServer, SensorServer
from hexodus_robot.web.app import Web
from patience import HANG, happens

PASSWORD = "a long password for tests"
KEY = "program-key-of-the-tests"
ASSISTANT = "assistant-key-of-the-tests"
OWNER_FILE = 'format = 1\nrobot = "rospider"\nboard = "laptop"\npower = "lipo-3s"\n'
ROUND = 1 / 30
until = happens


class Guard:
    """Follows the form of web.sock and none of the rules of motion: `answers` says what a command gets."""

    def __init__(self, joints: list[str]) -> None:
        self.joints = joints
        self.offsets: list[int | None] = [0] * len(joints)
        self.got: list[tuple[str, dict[str, Any]]] = []  # kind of the client, message
        self.answers: dict[str, dict[str, Any]] = {}
        self.fields: dict[str, Any] = {}  # changes to the state
        self.round = 100
        self.open: dict[int, tuple[Lines, WebHello]] = {}
        self.silent = False
        self.hangs = False
        self._count = 0
        self._server: LineServer | None = None
        self._ticks: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self._server = LineServer(paths.guard_socket("web"), self._handle, MAX_TO_GUARD)
        await self._server.start()
        self._ticks = asyncio.create_task(self._run())

    async def close(self) -> None:
        if self._ticks:
            self._ticks.cancel()
        if self._server:
            await self._server.close()

    def of(self, t: str) -> list[dict[str, Any]]:
        return [message for _, message in self.got if message["t"] == t]

    def number(self, kind: str) -> int:
        return next(number for number, (_, hello) in self.open.items() if hello.kind == kind)

    async def tell(self, number: int, **message: Any) -> None:
        await self.open[number][0].send(json.dumps({"now": clock.now()} | message).encode() + b"\n")

    async def _run(self) -> None:
        while True:
            self.round += 1
            for lines, hello in list(self.open.values()):
                if self.hangs:
                    continue
                message = self.state() if hello.state else RoundOnly(t="round", now=clock.now(), round=self.round)
                lines.offer(message.to_line())
            await asyncio.sleep(ROUND)

    def state(self) -> State:
        n = len(self.joints)
        plain: dict[str, Any] = {
            "t": "state", "now": clock.now(), "round": self.round, "status": "watching", "force": "limp",
            "posture": "lying", "supply": "on", "warnings": [], "cannot": {}, "battery": {"voltage": 11.8}, "imu": [],
            "moved": [0, 0, 0], "gripped": False, "commanded": [0.0] * n, "measured": [0.0] * n,
            "taken": [clock.now()] * n, "temperature": [30.0] * n, "voltage": [11.8] * n,
            "health_taken": [clock.now()] * n, "holding": [False] * n, "counters": {},
        }  # fmt: skip
        return State.model_validate_json(json.dumps(plain | self.fields))

    async def _handle(self, lines: Lines) -> None:
        hello = parse("web.sock.in", await lines.read() or b"")
        self._count += 1
        number = self._count
        await lines.send(
            GuardHello(
                t="hello", v=1, now=clock.now(), boot=clock.boot_id(), round=self.round, round_seconds=ROUND,
                release="0.1.0", robot="rospider", client=number, joints=self.joints, offsets=self.offsets,
            ).to_line()
        )  # fmt: skip
        self.open[number] = lines, hello
        try:
            while (line := await lines.read()) is not None:
                parse("web.sock.in", line)  # raises in the test when web sends what the guard would refuse
                message = json.loads(line)
                self.got.append((hello.kind or "", message))
                if not self.silent and ("id" in message or message["t"] in self.answers):
                    answer = {"t": "result", "ok": True} | self.answers.get(message["t"], {})
                    await self.tell(number, **answer, **({"id": message["id"]} if "id" in message else {}))
        finally:
            del self.open[number]


class UpdateService:
    """One request, one answer."""

    def __init__(self) -> None:
        self.got: list[dict[str, Any]] = []
        self.answer: dict[str, Any] = {"t": "result", "ok": True}
        self.log = b""
        self.lines: list[tuple[int, str, str]] = []  # of the log, newest first: microseconds, part, text
        self._server = LineServer(paths.run_dir() / "update.sock", self._handle, 200)

    async def start(self) -> None:
        await self._server.start()

    async def close(self) -> None:
        await self._server.close()

    async def _handle(self, lines: Lines) -> None:
        self.got.append(json.loads(await lines.read() or b"null"))
        if count := self.got[-1].get("lines"):
            older = [line for line in self.lines if line[0] < int(self.got[-1].get("before", 1 << 60))]
            found = older[: int(count)]
            if (
                len(found) == int(count) and found[0][0] == found[-1][0]
            ):  # as the host: what was written at once is whole
                found = [line for line in older if line[0] == found[0][0]]
            fields = [dict(zip(("time", "part", "text"), line, strict=True)) for line in found]
            self.log = b"".join(json.dumps(line).encode() + b"\n" for line in fields)
        more = {"bytes": len(self.log)} if self.got[-1]["t"] == "logs" else {}
        await lines.send(json.dumps(self.answer | more).encode() + b"\n", self.log if more else b"")


class Robot:
    """The web program and everything round it."""

    def __init__(self, web: Web, guard: Guard, updates: UpdateService, camera: SensorServer[bytes]) -> None:
        self.web, self.guard, self.updates, self.camera = web, guard, updates, camera
        self.socket = paths.web_socket()
        self._clients: list[httpx.AsyncClient] = []

    def client(self, key: str | None = None, origin: str | None = "http://robot") -> httpx.AsyncClient:
        headers = ({"Authorization": f"Bearer {key}"} if key else {}) | ({"Origin": origin} if origin else {})
        client = httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(uds=str(self.socket)),
            base_url="http://robot/api/v1/",
            headers=headers,
            timeout=HANG,
        )
        self._clients.append(client)
        return client

    async def page(self, name: str = "Desktop") -> httpx.AsyncClient:
        client = self.client()
        answer = await client.post("login", json={"password": PASSWORD, "name": name})
        assert answer.status_code == 204, answer.text
        return client

    def connect(
        self, place: str = "live", key: str | None = None, page: httpx.AsyncClient | None = None, **more: Any
    ) -> connect:
        headers: dict[str, str] = {}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        if page:
            headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in page.cookies.items())
            headers["Origin"] = "http://robot"
        more = {
            "close_timeout": 0.2,
            "open_timeout": HANG,
            "ping_interval": None,
        } | more  # a test does not read all that was sent
        return unix_connect(
            str(self.socket), f"ws://robot/api/v1/{place}", additional_headers=headers | more.pop("headers", {}), **more
        )

    async def close(self) -> None:
        for client in self._clients:
            await client.aclose()


async def say(socket: ClientConnection, t: str, **fields: Any) -> None:
    await socket.send(json.dumps({"t": t, "v": 1} | fields))


async def hear(socket: ClientConnection, t: str, **fields: Any) -> dict[str, Any]:
    """The next message of that type with those fields."""
    async with asyncio.timeout(HANG):
        while True:
            message = json.loads(await socket.recv())
            parse("live.out", json.dumps(message), exact=True)
            if message["t"] == t and all(message.get(key) == value for key, value in fields.items()):
                return message
