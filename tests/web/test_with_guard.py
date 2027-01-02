"""The web program between a real browser's messages and the real guard, with the simulated control board."""

import asyncio
import hashlib
import json
import os
import signal
import sys
from collections.abc import AsyncIterator
from contextlib import suppress
from typing import Any, ClassVar, Self

import httpx
import pytest
from tests.web.fakes import ASSISTANT, until
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed

from hexodus.wire import clock
from hexodus.wire.connection import Connection
from hexodus.wire.messages import Refusal
from hexodus.wire.messages.guard import WebHello
from hexodus_robot import paths
from hexodus_robot.sim import Simulation
from patience import HANG, passed


def _built() -> bool:
    try:
        return paths.guard_program().is_file()
    except FileNotFoundError:
        return False


pytestmark = pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")


class Client:
    """Reads all the time, as every real client does, and sends `keep` while it is in control."""

    def __init__(self, socket: ClientConnection) -> None:
        self._socket = socket
        self._ids = 0
        self._results: dict[int, dict[str, Any]] = {}
        self.state: dict[str, Any] = {}
        self.events: list[dict[str, Any]] = []
        self.last: dict[str, Any] = {}
        self.seen, self.lease = 0, ""
        self._tasks = [asyncio.create_task(self._read()), asyncio.create_task(self._keep())]

    async def _read(self) -> None:
        async for text in self._socket:
            self.last = message = json.loads(text)
            self.seen = max(self.seen, message.get("round", 0))
            match message["t"]:
                case "state":
                    self.state = message
                case "event":
                    self.events.append(message)
                case "result" if "id" in message:
                    self._results[message["id"]] = message
                case _:
                    pass

    async def _keep(self) -> None:
        while True:
            if self.lease:
                await self.send("keep", lease=self.lease, seen=self.seen)
            await asyncio.sleep(0.1)

    async def send(self, t: str, **fields: Any) -> None:
        await self._socket.send(json.dumps({"t": t, "v": 1} | fields))

    async def ask(self, t: str, **fields: Any) -> dict[str, Any]:
        self._ids += 1
        await self.send(t, id=self._ids, seen=self.seen, **fields)
        await until(lambda: self._ids in self._results)
        return self._results.pop(self._ids)

    async def becomes(self, **fields: Any) -> None:
        await until(lambda: all(self.state.get(key) == value for key, value in fields.items()))

    async def close(self) -> None:
        for task in self._tasks:
            task.cancel()
            with suppress(asyncio.CancelledError, ConnectionClosed):
                await task
        await self._socket.close()


class Page:
    all: ClassVar[list[Self]] = []  # to close them in the end

    def __init__(self, robot: Simulation) -> None:
        self.all.append(self)
        self._robot = robot
        self.http = httpx.AsyncClient(
            base_url=f"{robot.address}/api/v1/", headers={"Origin": robot.address}, timeout=HANG
        )

    async def cookie(self, name: str) -> dict[str, str]:
        answer = await self.http.post("login", json={"password": self._robot.password, "name": name})
        assert answer.status_code == 204, answer.text
        cookie = "; ".join(f"{key}={value}" for key, value in self.http.cookies.items())
        return {"Cookie": cookie, "Origin": self._robot.address}

    async def open(self, name: str) -> Client:
        return await _client(self._robot, await self.cookie(name))


async def _client(robot: Simulation, headers: dict[str, str]) -> Client:
    socket = await connect(
        robot.address.replace("http", "ws") + "/api/v1/live",
        additional_headers=headers,
        open_timeout=HANG,
        ping_interval=None,
    )
    client = Client(socket)
    await client.send("hello")
    await until(lambda: client.state)
    return client


@pytest.fixture
async def robot() -> AsyncIterator[Simulation]:
    robot = Simulation(physics=False, programs={"guard", "motion", "web"})
    (robot.folder / "etc/secrets/web/assistant-key").write_text(hashlib.sha256(ASSISTANT.encode()).hexdigest() + "\n")
    await asyncio.to_thread(robot.__enter__)
    try:
        yield robot
    finally:
        for page in Page.all:
            await page.http.aclose()
        Page.all.clear()
        await asyncio.to_thread(robot.close)


async def _stand(page: Client) -> None:
    taken = await page.ask("take")
    assert taken["ok"], taken
    page.lease = taken["lease"]
    for t in ("arm", "stand"):
        answer = await page.ask(t, lease=page.lease)
        assert answer["ok"], answer
    await page.becomes(status="ready", posture="standing")


async def test_stand_walk_stop_turn_off_and_calibrate(robot: Simulation) -> None:
    page = Page(robot)
    live = await page.open("Desktop")
    await _stand(live)
    over = passed(live, 1.5)
    while not over():
        answer = await live.ask("wish", lease=live.lease, velocity=[0.05, 0.0, 0.0])
        assert answer["ok"] and answer["velocity"][0] == pytest.approx(0.05), answer
        await until(passed(live, 0.05))
    assert live.state["status"] == "moving" and live.state["moved"][0] > 0.02
    assert (await page.http.post("stop", json={"reason": "page_stop"})).status_code == 204
    live.lease = ""
    await live.becomes(status="stopped")
    stop = (await page.http.get("stops")).json()["stops"][0]
    assert stop["by"] == {"kind": "page", "name": "Desktop"} and stop["reason"] == "page_stop"
    level = {"tilt": {"acceleration": [0.0, 0.0, 9.81], "turn": [0.0, 0.0, 0.0]}}
    assert (await page.http.post("calibration", json=level)).json()["error"]["code"] == "motors_on"

    question = await live.ask("motors_off")
    assert question["ok"] and question["drops"] and len(question["joints"]) == 24, question
    assert (await live.ask("motors_off", code=question["code"]))["ok"]
    await live.becomes(force="limp")
    assert (await page.http.post("calibration", json=level)).status_code == 204
    report = {item["name"]: item for item in (await page.http.get("check")).json()["items"]}
    for name in ("guard", "board", "supply", "joints", "tilt", "motion", "battery", "settings", "calibration"):
        assert report[name]["ok"], report[name]
    assert "Desktop: page_stop" in (await page.http.get("logs")).text
    cleared = await live.ask("clear_stop")
    assert cleared["ok"] and cleared["lease"], cleared
    await live.close()


async def test_two_clients_want_control(robot: Simulation) -> None:
    one, two = await Page(robot).open("Desktop"), await Page(robot).open("Laptop")
    program = await _client(robot, {"Authorization": f"Bearer {robot.key}"})
    answers = await asyncio.gather(one.ask("take"), two.ask("take"))
    assert sorted(answer["ok"] for answer in answers) == [False, True]
    winner, loser = (one, two) if answers[0]["ok"] else (two, one)
    refused = next(answer for answer in answers if not answer["ok"])
    name = "Desktop" if winner is one else "Laptop"
    assert refused["error"] == "held_by_other" and refused["message"] == f"{name} is in control."
    assert (await program.ask("take"))["error"] == "held_by_other"
    assert (await program.ask("take", from_other=True))["error"] == "not_allowed"
    assert (await program.ask("clear_stop"))["error"] == "not_allowed"
    assert (await loser.ask("take", from_other=True))["ok"]
    await until(lambda: any(e["what"] == "control_ended" and e["reason"] == "taken_over" for e in winner.events))
    for client in (one, two, program):
        await client.close()


async def test_a_page_that_vanishes_in_mid_walk_loses_control(robot: Simulation) -> None:
    driver, watcher = await Page(robot).open("Laptop"), await Page(robot).open("Desktop")
    await _stand(driver)
    for _ in range(20):
        await driver.ask("wish", lease=driver.lease, velocity=[0.05, 0.0, 0.0])
        await until(passed(driver, 0.05))
    assert watcher.state["status"] == "moving"
    driver._socket.transport.abort()  # pyright: ignore[reportPrivateUsage]
    await until(lambda: "holder" not in watcher.state and watcher.state["status"] == "watching")
    end = watcher.state["last_end"]
    assert end["who"] == {"kind": "page", "name": "Laptop"} and end["reason"] == "closed"  # it did not wait for a word
    await driver.close()
    await watcher.close()


# In a process of its own: here it would hold up the simulated control board.
BURST = """
import asyncio, sys
async def stop(port, key):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    head = ["POST /api/v1/stop HTTP/1.1", "Host: robot", f"Authorization: Bearer {key}", "", ""]
    for _ in range(10):
        writer.write("\\r\\n".join(head).encode())
        print((await reader.readuntil(b"\\r\\n\\r\\n")).split()[1].decode())
    writer.close()
async def main():
    await asyncio.gather(*(stop(int(sys.argv[1]), sys.argv[2]) for _ in range(60)))
asyncio.run(main())
"""


async def test_a_burst_of_stops_buries_no_other(robot: Simulation) -> None:
    page = Page(robot)
    live = await page.open("Desktop")
    burst = await asyncio.create_subprocess_exec(
        sys.executable, "-c", BURST, str(robot.port), robot.key, stdout=asyncio.subprocess.PIPE
    )
    said = asyncio.create_task(burst.communicate())
    answered = 0
    while not said.done():
        assert (await page.http.post("stop")).status_code == 204
        answered += not said.done()
    assert answered >= 3  # while each connection of the burst got ten answers, one after the other
    assert (await said)[0].split() == [b"204"] * 600
    stops = (await page.http.get("stops")).json()["stops"]
    assert len([stop for stop in stops if stop["by"]["kind"] in ("page", "program")]) <= 2
    await live.close()


async def test_pages_find_room_beside_every_program(robot: Simulation) -> None:
    key = {"Authorization": f"Bearer {robot.key}"}
    clients = [await _client(robot, key) for _ in range(4)]
    clients += [await _client(robot, {"Authorization": f"Bearer {ASSISTANT}"}) for _ in range(2)]
    page = Page(robot)
    clients += [await page.open("Desktop") for _ in range(9)]
    full = "Too many pages and programs are connected to the robot. Close one of them first."
    with pytest.raises(Refusal, match=full) as refused:
        await Connection.open(robot.run / "guard/web.sock", WebHello(t="hello", v=1))
    assert refused.value.code == "busy"
    address = robot.address.replace("http", "ws") + "/api/v1/live"
    async with connect(
        address, additional_headers=await page.cookie("Laptop"), open_timeout=HANG, ping_interval=None
    ) as late:
        last = json.loads(await late.recv())
        assert last["error"] == "busy" and "already open 9 times" in last["message"]
    assert (await page.http.post("stop")).status_code == 204
    for client in clients:
        await client.close()


async def test_the_assistant_stops_when_the_last_page_vanishes_without_closing(robot: Simulation) -> None:
    page = await Page(robot).open("Desktop")
    assistant = await _client(robot, {"Authorization": f"Bearer {ASSISTANT}"})
    await page.send("visible", visible=True)
    await assistant.send("ask", id=999, reason="Look behind the sofa")
    await until(lambda: any(event["what"] == "asked" for event in page.events))
    number = next(event["client"] for event in page.events if event["what"] == "asked")
    assert (await page.ask("allow_assistant", client=number))["ok"]
    gone = clock.now()  # from here on the page says nothing, and nothing closes its connection
    await until(lambda: "permission" in assistant.state)
    await until(lambda: "permission" not in assistant.state)
    assert clock.now() - gone > 2.5
    await page.close()
    await assistant.close()


async def test_a_stop_that_a_guard_did_not_hear_while_it_hung_is_sent_again(robot: Simulation) -> None:
    page = Page(robot)
    live = await page.open("Desktop")
    guard = robot.programs["guard"].pid
    assert guard
    os.kill(guard, signal.SIGSTOP)
    try:
        await until(lambda: live.last.get("error") == "guard_silent")  # its connection has been given up
        answer = await page.http.post("stop", json={"reason": "heard late"})
        assert answer.json()["error"]["code"] == "guard_silent"
    finally:
        os.kill(guard, signal.SIGCONT)
    await until(lambda: robot.witness.state.get("last_stop", {}).get("reason") == "heard late")
    await live.close()


async def test_the_guard_restarts(robot: Simulation) -> None:
    page = Page(robot)
    live = await page.open("Desktop")
    await asyncio.to_thread(robot.kill, "guard")
    await until(lambda: live.last.get("error") == "guard_silent")
    await live.close()

    async def back() -> bool:
        return (await page.http.get("state")).status_code == 200

    await until(back)
    again = await page.open("Desktop")
    assert again.state["t"] == "state"
    await again.close()
