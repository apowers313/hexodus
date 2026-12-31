"""A robot made of a few rules, behind the real web interface: HTTP, `live` and `sensors`.

It checks every message it gets and sends with the models of rospider_os.messages, so the client is tested against the
contract. It keeps the rules of sections 10.1 and 11.4 a client can notice: lease, freshness, silence, settling, limits.
Faults are switched on by the test. The real guard and web program are tested elsewhere.
"""

import asyncio
import contextlib
import io
import json
import math
import threading
import time
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import numpy as np
import uvicorn
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from PIL import Image

from rospider_os.errors import ERRORS
from rospider_os.messages import Refusal, parse
from rospider_os.messages.http import RobotInfo
from rospider_os.messages.sensors import SensorError, SensorItem
from rospider_os.robotfile import load_robot, urdf_text

KEY, ASSISTANT_KEY = "program-key-of-the-test", "assistant-key-of-the-test"
ROUND = 1 / 30
BOOT = "0b0c5c1e-3f0a-4a58-9a4e-1f6f3f0f7d11"
WIDTH, HEIGHT = 640, 400
LENS = {"fx": 450.0, "fy": 450.0, "cx": 320.0, "cy": 200.0, "distortion": [0.0] * 5}


class Client:
    """One open `live` connection."""

    def __init__(self, socket: WebSocket, number: int, kind: str) -> None:
        self.socket, self.number, self.party = socket, number, {"kind": kind, "name": kind}
        self.rate = 10
        self.out: asyncio.Queue[str | None] = asyncio.Queue()


class FakeRobot:
    def __init__(self, robot: str = "rospider", *, ahead: float = 0.0) -> None:
        """ahead: seconds by which the robot's clock differs from this computer's."""
        file = load_robot(robot)
        self.joint = {j.name: j for j in file.joint}
        self.names = list(self.joint)
        self.gripper = next((j for j in file.joint if j.gripper), None)
        self.sensors = {"camera": ["color", "depth", "gray", "features"], "scan": ["scan"], "gas": ["gas"]}
        if robot == "small":
            self.sensors = {}
        self.file, self.ahead = file, ahead
        self.frames = {s.name: s.frame for s in file.sensor}
        self.urdf = urdf_text(robot)
        # faults and knobs
        self.answers = True  # False: commands get no answer
        self.events_late = 0.0  # seconds by which the states overtake the events
        self.when_answered: dict[str, Callable[[], object]] = {}  # command -> what happens as its answer leaves
        self.held: set[str] = set()  # sensors that send nothing
        self.missing: dict[str, str] = {}  # sensor -> error
        self.full = False  # refuse further sensor connections
        self.refuse: dict[str, dict[str, Any]] = {}  # command -> fields of its refusal
        self.interface = "1.0"
        self.max_speed = 0.15
        self.near: tuple[float, float] | None = None  # angle and distance of one more thing that the lidar sees
        self.holds_something = False
        self.owner_says: str | None = "allow"  # to the assistant: allow, not_now
        self.owner_thinks = 0.0  # seconds
        # what the robot does
        self.round, self.status, self.posture, self.force = 0, "watching", "lying", "limp"
        self.playing: str | None = None
        self.play_until = 0.0
        self.takes = 0.3  # seconds that standing up and lying down take
        self.last_end = ""  # why control ended last
        self.q = dict.fromkeys(self.names, 0.0)
        self.target = dict(self.q)
        self.pose: dict[str, float] = {}
        self.velocity = [0.0, 0.0, 0.0]
        self.moved = [0.0, 0.0, 0.0]
        self.until: dict[str, Any] | None = None
        self.walked: dict[str, Any] | None = None
        self.gives_up_at = math.inf  # of an order: the gait cannot go on
        self.sound_until = 0.0
        self.lease: str | None = None
        self.holder: Client | None = None
        self.armed = False
        self.wish_until = self.kept = 0.0
        self.last_stop: dict[str, Any] | None = None
        self.leases = 0
        self.clients: list[Client] = []
        self.received: list[dict[str, Any]] = []
        self.stops_by_http: list[str] = []
        self.tilt = [-0.05, 0.1]
        self.displayed: list[tuple[str, float]] = []
        self.sensor_connections = 0
        self.counters: dict[str, int] = {}
        self.media: list[dict[str, Any]] = []
        self.video: dict[str, Any] | None = None
        self._numbers = 0
        self._ready = threading.Event()

    # ------------------------------------------------------------ life

    @contextlib.contextmanager
    def serve(self, socket: Path | None = None, port: int = 0, tls: tuple[Path, Path] | None = None) -> Generator[str]:
        """Runs in a thread; gives the address."""
        options: dict[str, Any] = {"uds": str(socket)} if socket else {"host": "127.0.0.1", "port": port}
        if tls:
            options |= {"ssl_certfile": str(tls[0]), "ssl_keyfile": str(tls[1])}
        config = uvicorn.Config(self._app(), log_level="critical", lifespan="off", ws="websockets-sansio", **options)
        self.server = uvicorn.Server(config)
        thread = threading.Thread(target=lambda: asyncio.run(self._run()), daemon=True)
        thread.start()
        assert self._ready.wait(10)
        while not self.server.started:
            time.sleep(0.005)
        try:
            if socket:
                yield str(socket)
            else:
                number = self.server.servers[0].sockets[0].getsockname()[1]
                yield f"http{'s' if tls else ''}://127.0.0.1:{number}"
        finally:
            self.server.should_exit = self.server.force_exit = True
            self.call(self.hang_up)
            thread.join(10)

    async def _run(self) -> None:
        self.loop = asyncio.get_running_loop()
        rounds = asyncio.create_task(self._rounds())
        self._ready.set()
        await self.server.serve()
        rounds.cancel()

    def call(self, function: Callable[[], object]) -> None:
        """Runs something in the robot's thread and waits for it."""
        done = threading.Event()

        def run() -> None:
            function()
            done.set()

        self.loop.call_soon_threadsafe(run)
        assert done.wait(5)

    def now(self) -> float:
        return time.monotonic() + self.ahead

    # ------------------------------------------------------------ what tests do to it

    def press_stop(self, name: str = "Laptop") -> None:
        self.call(lambda: self._stop({"kind": "page", "name": name}, "stop_button"))

    def stop_told_last(self) -> None:
        """A Stop of which every client gets the state at rest first and the news right behind it."""

        def stop() -> None:
            lines = [(client, client.out) for client in self.clients]
            for client, _ in lines:
                client.out = asyncio.Queue()
            self._stop({"kind": "page", "name": "Laptop"}, "stop_button")
            self._step()
            for client, out in lines:
                out.put_nowait(self._state())
                while not client.out.empty():
                    out.put_nowait(client.out.get_nowait())
                client.out = out

        self.call(stop)

    def take_over(self) -> None:
        self.call(lambda: self._settle("taken_over", {"kind": "page", "name": "Desktop"}))

    def end_permission(self) -> None:
        self.call(lambda: self._settle("permission_ended"))

    def hang_up(self, last: dict[str, Any] | None = None, behind: int = 0) -> None:
        """last: the last line, which says why. behind: so many states come before it, each long to read."""
        self.counters = {f"c{number}": number for number in range(5000)} if behind else {}
        state = self._state()
        for client in self.clients:
            for _ in range(behind):
                self._send(client, state)
            if last:
                self._send(client, self._message("result", ok=False, **last))
            client.out.put_nowait(None)

    def commands(self, kind: str) -> list[dict[str, Any]]:
        return [m for m in self.received if m["t"] == kind]

    # ------------------------------------------------------------ rounds

    async def _rounds(self) -> None:
        begun = self.loop.time()
        while True:
            self.round += 1
            self._step()
            for client in self.clients:
                if client.rate:
                    self._send(client, self._state())
            await asyncio.sleep(max(0.0, begun + self.round * ROUND - self.loop.time()))

    def _step(self) -> None:
        now = self.now()
        if self.holder and self.status == "moving":
            fresh = self.kept if self.playing == "stand" else self.wish_until
            if now > fresh:
                self._settle("silent")
        elif self.holder and self.status == "ready" and now > self.kept + 2.5:
            self._settle("silent")
        if self.playing and now >= self.play_until:
            self._played()
        if self.sound_until and now >= self.sound_until:
            self.sound_until = 0.0
            if self.status == "ready" and now < self.wish_until:
                self.status = "moving"
        if self.status not in ("moving", "settling") or self.playing:
            return
        heading = self.moved[2]
        vx, vy, turn = self.velocity if self.status == "moving" else (0.0, 0.0, 0.0)
        self.moved[0] += (vx * math.cos(heading) - vy * math.sin(heading)) * ROUND
        self.moved[1] += (vx * math.sin(heading) + vy * math.cos(heading)) * ROUND
        self.moved[2] += turn * ROUND
        self._count(vx, vy, turn)
        for name, target in self.target.items():
            step = self.joint[name].speed * ROUND
            self.q[name] += max(-step, min(step, target - self.q[name]))
        still = not any(self.velocity) and all(abs(self.q[n] - t) < 1e-9 for n, t in self.target.items())
        if self.status == "settling":
            self.status = "stopped" if self.last_stop else "watching"
        elif still:
            self.status = "ready"

    def _count(self, vx: float, vy: float, turn: float) -> None:
        if not (self.until and self.walked) or self.walked["done"] or self.status != "moving":
            return
        rates = {"meters": math.hypot(vx, vy), "radians": abs(turn), "steps": 5.0}  # steps a second
        self.walked["gone"] += rates[self.until["unit"]] * ROUND
        reached = self.walked["gone"] >= self.until["amount"]
        if reached or self.walked["gone"] >= self.gives_up_at:
            self.walked |= {"reached": reached, "done": True}
            self.velocity = [0.0, 0.0, 0.0]

    def _played(self) -> None:
        if self.playing == "stand":
            self.posture, self.status = "standing", "ready"
            self.event("stood_up")
        else:
            self.posture, self.force = "lying", "limp"
            self.status = "stopped" if self.last_stop else "watching"
            self.event("lay_down")
            assistant = self.holder and self.holder.party["kind"] == "assistant"
            self._end("permission_ended" if assistant else "lay_down")
        self.playing = None

    def _settle(self, reason: str, by: dict[str, str] | None = None) -> None:
        self._end(reason, by)
        if self.status == "moving":
            self.posture = "other" if self.playing == "stand" else self.posture
            self.status, self.playing = "settling", None
            self.velocity, self.target = [0.0, 0.0, 0.0], dict(self.q)
        elif self.status == "ready":
            self.status = "watching"

    def _end(self, reason: str, by: dict[str, str] | None = None) -> None:
        if holder := self.holder:
            self.holder = self.lease = None
            self.armed, self.last_end = False, reason
            self.event("control_ended", client=holder.number, reason=reason, by=by)

    def _stop(self, by: dict[str, str], reason: str) -> None:
        self.last_stop = {"round": self.round, "now": self.now(), "by": by, "reason": reason}
        self.event("stopped", by=by, reason=reason)
        was = self.status
        self._settle("stopped", by)
        if was not in ("moving", "settling"):
            self.status, self.playing = "stopped", None

    def event(self, what: str, **more: Any) -> None:
        for client in self.clients:
            line = self._message("event", round=self.round, what=what, **more)
            if self.events_late:
                self.loop.call_later(self.events_late, self._send, client, line)
            else:
                self._send(client, line)

    def _message(self, t: str, **fields: Any) -> str:
        """One line to a client, checked against the contract. Fields that are None are left out."""
        line = json.dumps(_given({"t": t, "now": self.now(), **fields}))
        parse("live.out", line, exact=True)
        return line

    def _send(self, client: Client, text: str) -> None:
        client.out.put_nowait(text)

    def _state(self) -> str:
        n = len(self.names)
        now = self.now()
        body = {
            "round": self.round,
            "status": self.status,
            "force": self.force,
            "posture": self.posture,
            "supply": "on",
            "tilt": self.tilt,
            "playing": self.playing,
            "last_stop": self.last_stop,
            "warnings": [{"code": "battery_low"}],
            "cannot": {"stand": "stopped"} if self.last_stop else {},
            "battery": {"voltage": 11.4, "charge": 48},
            "imu": [[now - 0.02, 0.0, 0.1, 0.0, 0.0, 0.0, 9.8], [now - 0.01, 0.0, 0.1, 0.0, 0.0, 0.0, 9.8]],
            "moved": self.moved,
            "walked": self.walked,
            "gripped": self.holds_something,
            "commanded": list(self.q.values()),
            "measured": [None, *list(self.q.values())[1:]],
            "taken": [None, *[now - 0.1] * (n - 1)],
            "temperature": [40.0] * n,
            "voltage": [11.0] * n,
            "health_taken": [now - 1] * n,
            "holding": [self.force == "holding"] * n,
            "counters": self.counters,
        }
        if self.holder:
            body["holder"] = {**self.holder.party, "client": self.holder.number, "since": now - 1}
            body["wish"] = {"velocity": self.velocity, "pose": self.pose, "joints": {}, "within": 0.1}
        return self._message("state", **body)

    # ------------------------------------------------------------ commands

    def _obey(self, client: Client, m: dict[str, Any]) -> dict[str, Any]:
        """Fields of the result. Raises _No."""
        t = m["t"]
        if t in self.refuse:
            raise _No(**self.refuse[t])
        if t == "stop":
            self._stop(client.party, m.get("reason") or "asked")
            return {}
        if "seen" in m and not self.round - 15 <= m["seen"] <= self.round:
            raise _No(error="too_old")
        if t != "ask" and self.last_stop:
            raise _No(error="stopped", reason=self.last_stop["reason"], by=self.last_stop["by"])
        if t == "take":
            if self.holder:
                raise _No(
                    error="held_by_other",
                    holder={**self.holder.party, "client": self.holder.number, "since": self.now()},
                )
            if self.status == "settling":
                raise _No(error="busy")
            if "name" in m:
                client.party = {**client.party, "name": m["name"]}
            return {"lease": self._give(client)}
        if m.get("lease") != self.lease or self.holder is not client:
            raise _No(error="no_lease", reason="silent")
        self.kept = self.now() + 0.5
        if t == "release":
            self._settle("released")
        elif t == "arm":
            self.armed, self.status, self.force = True, "ready", "holding"
        elif t == "wish":
            return self._wish(client, m)
        elif t == "stand":
            if not self.armed:
                raise _No(error="not_armed")
            if self.posture != "standing":
                self._play("stand", "moving")
        elif t == "lie_down":
            self._play("lie_down", "lying_down")
        return {}

    def _give(self, client: Client) -> str:
        self.leases += 1
        self.holder, self.lease = client, f"{0xABC000 + self.leases:x}"
        self.kept = self.now() + 0.5
        return self.lease

    def _play(self, what: str, status: str) -> None:
        self.playing, self.play_until, self.status = what, self.now() + self.takes, status

    def _wish(self, client: Client, m: dict[str, Any]) -> dict[str, Any]:
        if not self.armed:
            raise _No(error="not_armed")
        if self.playing == "stand":
            if set(m) & {"velocity", "pose", "joints"}:
                raise _No(error="busy")
            self.playing, self.posture, self.status = None, "other", "ready"
            return {"velocity": [0.0, 0.0, 0.0]}
        if self.posture != "standing" and (m.get("pose") or any(m.get("velocity", ()))):
            raise _No(error="wrong_posture")
        for name, target in m.get("joints", {}).items():
            if name not in self.joint or not self.joint[name].direct:
                raise _No(error="not_supported", part=name)
            low, high = self.joint[name].limits
            if not low <= target <= high:
                raise _No(error="outside_limits", part=name, allowed=[low, high])
        if m.get("pose", {}).get("height", 0.1) > 0.2:
            raise _No(error="outside_limits", part="height", allowed=[0.05, 0.15])
        velocity = [float(v) for v in m.get("velocity", [0, 0, 0])]
        fast = math.hypot(velocity[0], velocity[1])
        if fast > self.max_speed:
            velocity = [v * self.max_speed / fast for v in velocity]
        until = m.get("until")
        if until and until != self.until:
            self.walked = {"number": until["number"], "gone": 0.0, "reached": False, "done": False}
        self.until = until
        over = until and self.walked and self.walked["done"]
        self.velocity, self.wish_until = [0.0] * 3 if over else velocity, self.now() + 0.45
        if client.party["kind"] == "assistant" and self.status == "ready" and any(velocity):
            self.sound_until = self.sound_until or self.now() + 1  # announced first; the state stays "ready" meanwhile
        else:
            self.status = "moving"
        self.target.update(m.get("joints", {}))
        self.pose.update(m.get("pose", {}))
        return {"velocity": velocity}

    async def _command(self, client: Client, line: str) -> None:
        try:
            message = parse("live.in", line)
        except Refusal as refusal:
            number = json.loads(line).get("id")
            self._send(client, self._message("result", ok=False, id=number, error=refusal.code, message=refusal.text))
            return
        m: dict[str, Any] = json.loads(line)
        self.received.append(m)
        if not self.answers:
            return
        if m["t"] == "ask":
            self.loop.call_later(self.owner_thinks, self._ask, client, m)
            return
        try:
            result: dict[str, Any] = {"ok": True, **self._obey(client, m)}
        except _No as no:
            result = {"ok": False, "message": ERRORS[no.fields["error"]].text, **no.fields}
        assert message.t == m["t"]
        if "id" in m or not result["ok"]:
            self._send(client, self._message("result", id=m.get("id"), **result))
        self.when_answered.get(m["t"], lambda: None)()

    def _ask(self, client: Client, m: dict[str, Any]) -> None:
        if client not in self.clients:
            return  # the question ended with its asker
        if self.owner_says != "allow":
            fields = {"ok": False, "error": "not_allowed", "message": ERRORS["not_allowed"].text}
            self._send(client, self._message("result", id=m["id"], **fields))
            return
        self._send(client, self._message("result", id=m["id"], ok=True))
        self.armed, self.status, self.force = True, "ready", "holding"
        lease = self._give(client)
        by = {"kind": "page", "name": "Desktop"}
        event = {"what": "control_given", "client": client.number, "lease": lease, "by": by}
        self._send(client, self._message("event", round=self.round, **event))

    # ------------------------------------------------------------ the web interface

    def _kind(self, headers: Any) -> str | None:
        given = headers.get("authorization", "")
        return {f"Bearer {KEY}": "program", f"Bearer {ASSISTANT_KEY}": "assistant"}.get(given)

    def _app(self) -> FastAPI:
        app = FastAPI()

        async def answer(request: Request) -> Response:
            path = request.url.path.removeprefix("/api/v1/")
            if not self._kind(request.headers):
                error = {"code": "not_signed_in", "message": "Sign in first."}
                return Response(json.dumps({"error": error}), 401, media_type="application/json")
            if path == "robot":
                return Response(self._info().model_dump_json(), media_type="application/json")
            if path == "robot/urdf":
                return Response(self.urdf, media_type="application/xml")
            if path == "meters":
                meters = {
                    "load": 0.3, "cores": [0.3], "memory": [2e9, 4e9], "gpu": {"load": 0.4, "asleep": False},
                    "programs": {"guard": {"load": 0.05, "memory": 8e6, "runs": 60.0, "restarts": 0}},
                }  # fmt: skip
                return Response(json.dumps(meters), media_type="application/json")
            if path == "computer":
                about: dict[str, Any] = {
                    "title": "Test", "up": 60.0, "clock_set": True, "temperature": 61.0, "load": 0.3,
                    "memory": [2e9, 4e9], "storage": [18e9, 29e9],
                    "network": {"name": "home", "signal": -54, "bars": 4, "addresses": []},
                }  # fmt: skip
                return Response(json.dumps(about), media_type="application/json")
            if path.startswith(("media", "video")):
                return await self._media(path, request)
            body = await request.json()
            if path == "display":
                self.displayed.append((body["text"], body["seconds"]))
                return Response(status_code=204)
            assert path == "stop"
            self.stops_by_http.append(body["reason"])
            self._stop({"kind": "program", "name": "program"}, body["reason"])
            return Response(status_code=204)

        app.add_route("/api/v1/{path:path}", answer, methods=["GET", "POST"])
        app.add_api_websocket_route("/api/v1/live", self._live)
        app.add_api_websocket_route("/api/v1/sensors/{name}", self._sensor)
        return app

    async def _media(self, path: str, request: Request) -> Response:
        def picture() -> dict[str, Any]:
            return {"name": f"picture-{len(self.media) + 1:06}-20261230T211405Z.jpg", "kind": "picture", "bytes": 4}

        if path == "media/picture":
            self.media.insert(0, picture() | {"time": "2026-12-30T21:14:05Z"})
            return Response(json.dumps(self.media[0]), media_type="application/json")
        if path == "media":
            return Response(json.dumps({"files": self.media, "room": 10**9}), media_type="application/json")
        if path == "video":
            if self.video:
                error = {"code": "busy", "message": "A video is being recorded already."}
                return Response(json.dumps({"error": error}), 409, media_type="application/json")
            asked = json.loads(await request.body() or b"{}")
            name = f"video-{len(self.media) + 1:06}-no-date.webm"
            self.video = {"name": name, "seconds": 0, "longest": asked.get("seconds", 1800), "waiting": False}
            return Response(json.dumps({"video": self.video}), media_type="application/json")
        if path == "video/end":
            if self.video:
                self.media.insert(0, {"name": self.video["name"], "kind": "video", "bytes": 4, "seconds": 2.5})
            self.video = None
            return Response("{}", media_type="application/json")
        if path.removeprefix("media/") in {m["name"] for m in self.media}:
            return Response(b"data", media_type="image/jpeg")
        error = {"code": "not_found", "message": "The robot has no picture or video of that name."}
        return Response(json.dumps({"error": error}), 404, media_type="application/json")

    def _info(self) -> RobotInfo:
        body, gripper = self.file.body, self.gripper
        joints = [
            {
                "name": j.name,
                "title": j.title,
                "limits": j.limits,
                "speed": j.speed,
                "group": j.group,
                "direct": j.direct,
                "opening": (j.gripper.closed, j.gripper.open) if j.gripper else None,
            }
            for j in self.file.joint
        ]
        actions = ["stand", "lie_down", *(["walk", "pose", "joints", "gripper"] if gripper else [])]
        info = {
            "name": "robot-7f3a",
            "title": self.file.title,
            "release": "0.1.0",
            "interface": self.interface,
            "board": "laptop",
            "round_seconds": ROUND,
            "max_tilt": 0.6,
            "lie_down_after": 60,
            "max_speed": (self.max_speed, 0.1, 0.5),
            "joints": [_given(j) for j in joints],
            "legs": [],
            "actions": actions,
            "pose_limits": {"height": (0.05, 0.15)} if body.pose else {},
            "poses": {"rest": {"limb_yaw": 0.0}} if gripper else {},
            "pose_titles": {},
            "sensors": [
                {"name": n, "title": n, "kinds": k, "frame": self._frame(n), "rate": 10.0}
                for n, k in self.sensors.items()
            ],
            "outline": [],
            "texts": {},
        }
        return RobotInfo.model_validate_json(json.dumps(info))

    def _frame(self, sensor: str) -> str:
        return self.frames.get(sensor, f"{sensor}_link")

    async def _live(self, socket: WebSocket) -> None:
        await socket.accept()
        kind = self._kind(socket.headers)
        if kind is None:
            refusal = {"error": "not_signed_in", "message": "Sign in first."}
            await socket.send_text(self._message("result", ok=False, **refusal))
            await socket.close()
            return
        self._numbers += 1
        client = Client(socket, self._numbers, kind)
        hello = json.loads(await socket.receive_text())
        parse("live.in", json.dumps(hello))
        assert hello["t"] == "hello"
        client.rate = hello.get("rate", 10)
        if kind == "program":
            client.party["name"] = hello.get("name", "program")
        answer = {
            "v": 1,
            "boot": BOOT,
            "round": self.round,
            "round_seconds": ROUND,
            "release": "0.1.0",
            "robot": self.file.name,
            "client": client.number,
            "joints": self.names,
            "offsets": [0] * len(self.names),
            "kind": kind,
            "name": client.party["name"],
            "interface": self.interface,
        }
        self._send(client, self._message("hello", **answer))
        self.clients.append(client)
        writer = asyncio.create_task(self._write(client))
        try:
            while True:
                await self._command(client, await socket.receive_text())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            writer.cancel()
            self.clients.remove(client)
            if self.holder is client:
                self._settle("closed")

    async def _write(self, client: Client) -> None:
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            while (text := await client.out.get()) is not None:
                await client.socket.send_text(text)
            await client.socket.close()

    # ------------------------------------------------------------ sensors: a new item ten times a second

    async def _sensor(self, socket: WebSocket) -> None:
        await socket.accept()
        name = socket.path_params["name"]
        if self.full:
            await socket.send_text(SensorError(now=self.now(), error="busy").model_dump_json())
            await socket.close()
            return
        self.sensor_connections += 1
        with_lens: set[str] = set()
        try:
            while True:
                request = parse("sensors.in", await socket.receive_text())
                line, data = await self._item(name, request, with_lens)
                await socket.send_text(line)
                for part in data:
                    await socket.send_bytes(part)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            self.sensor_connections -= 1

    async def _item(self, name: str, request: Any, with_lens: set[str]) -> tuple[str, list[bytes]]:
        until = self.now() + request.wait_ms / 1000
        if name in self.missing:
            return SensorError(now=self.now(), error=self.missing[name]).model_dump_json(), []
        if not set(request.want) <= set(self.sensors[name]):
            return SensorError(now=self.now(), error="not_supported").model_dump_json(), []
        while True:
            number = int(self.now() * 10)
            taken = number / 10
            if name not in self.held and number > (request.after or -1) and taken > (request.taken_after or -1.0):
                break
            if self.now() >= until:
                return SensorError(now=self.now(), error="no_data").model_dump_json(), []
            await asyncio.sleep(0.005)
        parts, data = zip(*(self._part(kind, form, with_lens) for kind, form in request.want.items()), strict=True)
        line = {"number": number, "now": self.now(), "taken": taken, "frame": self._frame(name), "parts": parts}
        return SensorItem.model_validate_json(json.dumps(line)).model_dump_json(by_alias=True), list(data)

    def _part(self, kind: str, form: str, with_lens: set[str]) -> tuple[dict[str, Any], bytes]:
        part: dict[str, Any] = {"kind": kind, "as": form}
        if kind == "scan":
            angles = np.arange(360) * math.tau / 360
            # A wall 2 m ahead, 1 m to the left; nothing known behind.
            ranges = np.where(np.cos(angles) > 0.7, 2.0, np.where(np.sin(angles) > 0.7, 1.0, 5.0)).astype("<f4")
            ranges[135:226] = np.nan
            if self.near:
                ranges[round(math.degrees(self.near[0]))] = self.near[1]
            data = ranges.tobytes() + np.ones(360, "<f4").tobytes()
            part |= {"count": 360, "first_angle": 0.0, "step": math.tau / 360, "seconds": 0.1}
        elif form == "table":
            columns = [{"name": "x", "type": "f4"}, {"name": "id", "type": "u1", "count": 4}]
            table = np.zeros(3, [("x", "<f4"), ("id", "u1", (4,))])
            table["x"], table["id"][:, 1] = [1.5, 2.5, 3.5], 7
            data = table.tobytes()
            part |= {"rows": 3, "columns": columns, "by": "cpu"}
        elif kind == "gas":
            data = np.array([0.25, 0.5], "<f4").tobytes()
        else:
            picture = PICTURES[kind]
            data = picture.astype("<u2").tobytes() if kind == "depth" else picture.tobytes()
            if form != "raw":
                file = io.BytesIO()
                Image.fromarray(picture).save(file, form)
                data = file.getvalue()
            part |= {"width": WIDTH, "height": HEIGHT}
            if kind not in with_lens:
                part["lens"] = LENS
                with_lens.add(kind)
        return part | {"bytes": len(data)}, data


class _No(Exception):
    def __init__(self, **fields: Any) -> None:
        super().__init__(fields)
        self.fields = fields


def _given(fields: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in fields.items() if v is not None}


def _pictures() -> dict[str, np.ndarray[Any, Any]]:
    color = np.zeros((HEIGHT, WIDTH, 3), np.uint8)
    color[:, WIDTH // 2 :] = (200, 40, 40)
    gray = np.tile(np.arange(WIDTH, dtype=np.uint16) // 3, (HEIGHT, 1)).astype(np.uint8)
    depth = np.full((HEIGHT, WIDTH), 1234, np.uint16)
    depth[:10] = 0
    return {"color": color, "gray": gray, "depth": depth}


PICTURES = _pictures()
