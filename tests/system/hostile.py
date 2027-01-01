"""Random and hostile clients at every door, in a process of its own: python hostile.py COMMANDS SEED

As many commands as the guard takes: 18 a round on each connection, sometimes more, in all states of the robot. Most are
wishes in the right form with values from sensible to absurd; the others are any command, and damaged lines.
Prints how many commands went through which door.
"""

import asyncio
import json
import math
import random
import re
import sys
from collections import Counter
from collections.abc import Awaitable, Callable
from os import environ
from pathlib import Path
from typing import Any

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from rospider_os import robotfile
from rospider_os.transport import Lines, LineTooLong

sys.path.insert(0, str(Path(__file__).parents[2] / "client/tests"))
from patience import HANG

A_ROUND, A_ROUND_OF_LIVE = 18, 7
FIELD = re.compile(rb'"(round|lease|client)":\s*"?([0-9a-f]+)')
WHOM = [
    ("page", 4),
    ("program", 1),
    ("assistant", 1),
    (None, 1),
]  # kind and number at web.sock; web has some too

type Say = Callable[[bytes], Awaitable[None]]
type Hear = Callable[[], Awaitable[bytes | None]]


class Hostile:
    def __init__(self, commands: int, seed: int) -> None:
        self.left, self.random = commands, random.Random(seed)
        self.sent = Counter[str]()
        robot = robotfile.load_robot("rospider")
        self.joints = {joint.name: joint.limits for joint in robot.joint}
        self.run = Path(environ["HEXODUS_RUN"])
        self.leases = ["7f3a91"]  # all that anybody ever heard
        self.seen = 0

    def number(self, low: float, high: float) -> Any:
        pick = self.random
        match pick.randrange(20):
            case 0:
                return pick.choice([1e308, -1e308, 1e-320, -0.0, 10**30, True, None, "1", [], math.nan, math.inf])
            case 1 | 2 | 3:
                return pick.uniform(-10, 10) * max(abs(low), abs(high))
            case 4 | 5:
                return pick.choice([low, high, math.nextafter(high, 9), math.nextafter(low, -9)])
            case _:
                return pick.uniform(low, high)

    def wish(self) -> dict[str, Any]:
        pick, wish = self.random, dict[str, Any](t="wish")
        if pick.random() < 0.6:
            wish["velocity"] = [self.number(-0.15, 0.15), self.number(-0.1, 0.1), self.number(-0.5, 0.5)]
        if pick.random() < 0.3:
            wish["pose"] = {
                "height": self.number(0.06, 0.125), "roll": self.number(-0.15, 0.15), "pitch": self.number(-0.15, 0.15)
            }  # fmt: skip
        if pick.random() < 0.4:
            names = pick.sample(list(self.joints), pick.randrange(1, 4))
            if pick.random() < 0.9:  # those that a wish may name
                names = [name for name in names if name.startswith(("limb", "gripper"))]
            wish["joints"] = {name: self.number(*self.joints[name]) for name in names}
        if pick.random() < 0.3:
            wish["within"] = self.number(0.033, 0.5)
        return wish

    def command(self) -> dict[str, Any]:
        pick = self.random
        if pick.random() < 0.7:
            return self.wish()
        rare = [
            {"t": "stop", "reason": "hostile"}, {"t": "release"}, {"t": "take", "from_other": True},
            {"t": "allow_assistant", "client": pick.randrange(1, 40)}, {"t": "end_permission"}, {"t": "lie_down"},
            {"t": "motors_off"}, {"t": "lock"}, {"t": "show", "text": "x" * pick.randrange(30)}, {"t": "hello"},
            {"t": "round", "round": 1},
            {"t": "motors_off", "joints": ["lf_hip"], "code": "0123abcd"}, self.plan(),
        ]  # fmt: skip
        often = [{"t": "take"}, {"t": "arm"}, {"t": "stand"}, {"t": "clear_stop"}]
        return pick.choice(rare) if pick.random() < 0.003 else pick.choice([*often, {"t": "keep"}])

    def plan(self) -> dict[str, Any]:
        targets = [self.number(*limits) for limits in self.joints.values()]
        ending = [{"s": self.number(0, 0.9), "q": targets} for _ in range(self.random.randrange(1, 5))]
        plan = {"t": "plan", "for": 1, "q1": targets, "q2": targets, "ending": ending, "done": False}
        return plan | {"velocity_estimate": [0.0, 0.0, 0.0]}

    def line(self, seen: int, lease: str) -> bytes:
        pick, message = self.random, self.command() | {"v": 1}
        if message["t"] == "plan":
            message["for"] = seen + 1
        elif message["t"] not in ("stop", "release", "show", "hello", "end_permission", "lock"):
            message["seen"] = seen if pick.random() < 0.95 else pick.randrange(-9, seen + 99)
        if message["t"] in ("wish", "keep", "arm", "stand", "release", "plan"):
            message["lease"] = lease if pick.random() < 0.95 else pick.choice(self.leases)
        if pick.random() < 0.3:
            message["id"] = pick.randrange(1000)
        text = json.dumps(message).encode()
        if pick.random() < 0.05:  # damaged on the way
            at = pick.randrange(len(text))
            text = text[:at] + pick.randbytes(pick.randrange(4)) + text[at + pick.randrange(9) :]
        return text.replace(b"\n", b" ") + b"\n"

    async def attack(self, name: str, a_round: int, say: Say, hear: Hear) -> None:
        """One connection, until it is closed."""
        seen, lease, before = 0, "7f3a91", 0
        while self.left > 0 and (line := await hear()) is not None:
            for field, value in FIELD.findall(line):
                if field == b"round":
                    seen = self.seen = int(value)
                elif field == b"lease":
                    lease = value.decode()
                    self.leases = [*self.leases[-9:], lease]
            if seen == before:
                continue
            before = seen
            many = a_round if self.random.random() < 0.999 else 40  # too many: the guard hangs up
            await say(b"".join(self.line(seen, lease) for _ in range(many)))
            self.sent[name] += many
            self.left -= many

    async def no_rounds(self) -> bytes:
        """That socket tells no rounds; this one listens to the others."""
        await asyncio.sleep(1 / 30)
        return b'"round":%d' % self.seen

    async def at_the_guard(self, door: str, hello: dict[str, Any]) -> None:
        state = {} if door == "service" else {"state": False}
        while self.left > 0:
            try:
                lines = await Lines.connect(self.run / f"guard/{door}.sock")
            except OSError:
                await asyncio.sleep(0.05)
                continue
            try:
                await lines.send(json.dumps({"t": "hello", "v": 1} | hello | state).encode() + b"\n")
                await self.attack(door, A_ROUND, lines.send, self.no_rounds if door == "service" else lines.read)
            except (OSError, LineTooLong):
                pass
            finally:
                await lines.close()
            await asyncio.sleep(0.02)

    async def at_live(self) -> None:
        address = environ["HEXODUS_ADDRESS"].replace("http", "ws") + "/api/v1/live"
        headers = {"Authorization": f"Bearer {environ['HEXODUS_KEY']}"}
        while self.left > 0:
            try:
                async with connect(
                    address, additional_headers=headers, open_timeout=HANG, ping_interval=None
                ) as socket:

                    async def say(many: bytes) -> None:
                        for line in many.splitlines():
                            await socket.send(line.decode(errors="replace"))

                    async def hear() -> bytes:
                        return await socket.recv(decode=False)

                    await socket.send('{"t":"hello","v":1}')
                    await self.attack("live", A_ROUND_OF_LIVE, say, hear)
            except (OSError, WebSocketException):
                await asyncio.sleep(0.05)

    async def all(self) -> None:
        web = [{"kind": kind, "name": "x"} if kind else {} for kind, number in WHOM for _ in range(number)]
        doors = [self.at_the_guard("web", hello) for hello in web]
        doors += [self.at_the_guard("ros", {}), *(self.at_the_guard("watch", {}) for _ in range(2))]
        doors += [self.at_the_guard("service", {}), self.at_the_guard("motion", {})]
        await asyncio.gather(*doors, *(self.at_live() for _ in range(3)))


if __name__ == "__main__":
    hostile = Hostile(int(sys.argv[1]), int(sys.argv[2]))
    asyncio.run(hostile.all())
    print(json.dumps(hostile.sent))
