"""Somebody who uses the robot, in a process of its own: here it would hold up the simulated hardware.

python user.py drive SECONDS SEED      random but valid use, through the Python client
python user.py watch SECONDS PASSWORD  the page: state, pictures and scans as fast as they come, for so long and until
                                       there were some of each. "camera of": how many the camera made meanwhile
"""

import asyncio
import json
import random
import sys
import time
from math import cos, sin
from os import environ
from pathlib import Path
from typing import Any

import httpx
from websockets.asyncio.client import connect

from hexodus import Refused, Robot
from hexodus.robot import Control

sys.path.insert(0, str(Path(__file__).parents[2] / "client/tests"))
from patience import HANG

SOME = 25  # pictures, scans and states
FAR = 0.5  # meters from where it began: then it walks back


def _walk(robot: Robot, c: Control, pick: random.Random) -> None:
    x, y, turned = robot.state().moved
    if x * x + y * y > FAR * FAR:  # the way to the middle, seen from the robot
        ahead, left = -x * cos(turned) - y * sin(turned), x * sin(turned) - y * cos(turned)
        faster = 0.1 / max(abs(ahead), abs(left))
        c.walk(ahead * faster, left * faster, seconds=3)
        return
    c.walk(pick.uniform(-0.15, 0.15), pick.uniform(-0.1, 0.1), pick.uniform(-0.5, 0.5), seconds=pick.uniform(0.2, 4))


def _hand_is_low(robot: Robot) -> bool:
    """The arm reaches down ahead, between the front legs."""
    about, now = robot.description, robot.state().joints.commanded
    down = about.poses["reach_down"]
    return all(abs(now[list(about.joints).index(name)] - at) < 0.05 for name, at in down.items() if name != "limb_yaw")


def _something(robot: Robot, c: Control, pick: random.Random) -> str:
    about = robot.description
    what = pick.choice(["walk", "walk", "walk", "pose", "limb", "gripper", "all", "rest"])
    match what:
        case "walk":
            _walk(robot, c, pick)
        case "pose":
            c.pose(**{name: pick.uniform(*limits) for name, limits in about.pose_limits.items()})
        case "limb":
            c.move_joints(about.poses[pick.choice(list(about.poses))], seconds=pick.uniform(0, 2))
        case "gripper":
            c.gripper(pick.random())
        case "all":
            low, refused = _hand_is_low(robot), ""
            try:
                for i in range(pick.randrange(20, 60)):  # the arm turns left, by 0.8 radians at least
                    c.drive(0.08, turn=0.2, height=0.09, joints={"limb_yaw": sin(i / 20)})
                    time.sleep(0.05)
            except Refused as error:
                refused = error.code
                if refused != "own_body":
                    raise
            c.walk(seconds=0)
            # Low ahead, the hand would turn into the left front leg, 20 mm deep. So this is refused, and only this.
            assert bool(refused) == low, f"hand low: {low}, refused: {refused or 'no'}"
            return "refused" if refused else what
        case _:
            time.sleep(pick.uniform(0, 3))
    return what


def drive(seconds: float, seed: int) -> dict[str, int]:
    pick, end, done = random.Random(seed), time.monotonic() + seconds, dict[str, int]()
    with Robot() as robot:
        while time.monotonic() < end or done.get("walk", 0) < 3:
            with robot.control("long run") as c:
                c.arm()
                c.stand()
                for _ in range(pick.randrange(4, 20)):
                    what = _something(robot, c, pick)
                    done[what] = done.get(what, 0) + 1
                    if time.monotonic() > end:
                        break
                c.pose(height=0.094)
                c.lie_down()
                done["lie_down"] = done.get("lie_down", 0) + 1
            time.sleep(pick.uniform(0.5, 3))  # it lies: somebody may carry it back
    return done


async def watch(seconds: float, password: str) -> dict[str, int]:
    address, end, seen = environ["HEXODUS_ADDRESS"], time.monotonic() + seconds, dict[str, int]()
    own = {"Origin": address}
    async with httpx.AsyncClient(base_url=address, headers=own, timeout=HANG) as http:
        (await http.post("/api/v1/login", json={"password": password, "name": "Desktop"})).raise_for_status()
        own["Cookie"] = "; ".join(f"{name}={value}" for name, value in http.cookies.items())

    def goes_on() -> bool:
        return time.monotonic() < end or min(seen.get(name, 0) for name in ("camera ok", "scan ok", "state")) < SOME

    async def live() -> None:
        async with connect(
            address.replace("http", "ws") + "/api/v1/live",
            additional_headers=own,
            open_timeout=HANG,
            ping_interval=None,
        ) as socket:
            await socket.send('{"t":"hello","v":1}')
            while goes_on():
                kind = json.loads(await socket.recv())["t"]
                seen[kind] = seen.get(kind, 0) + 1

    async def sensor(name: str, want: dict[str, str]) -> None:
        after: dict[str, Any] = {}
        first = 0
        where = address.replace("http", "ws") + f"/api/v1/sensors/{name}"
        async with connect(
            where, additional_headers=own, max_size=None, open_timeout=HANG, ping_interval=None
        ) as socket:
            while goes_on():
                await socket.send(json.dumps({"want": want, "wait_ms": 2000} | after))
                answer = json.loads(await socket.recv())
                if after or "number" in answer:  # it has begun
                    what = f"{name} {answer.get('error', 'ok')}"
                    seen[what] = seen.get(what, 0) + 1
                if "number" in answer:
                    first = first or answer["number"]
                    seen[f"{name} of"] = answer["number"] - first + 1
                for _ in answer.get("parts", []):
                    await socket.recv()
                after = {"after": answer["number"]} if "number" in answer else after

    await asyncio.gather(
        live(), sensor("camera", {"color": "jpeg", "features": "table"}), sensor("scan", {"scan": "raw"})
    )
    return seen


if __name__ == "__main__":
    what, seconds, more = sys.argv[1:]
    print(json.dumps(drive(float(seconds), int(more)) if what == "drive" else asyncio.run(watch(float(seconds), more))))
