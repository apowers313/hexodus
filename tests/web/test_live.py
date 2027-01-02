"""The WebSockets `live` and `sensors/{name}`, over real connections."""

import asyncio
import json
from contextlib import suppress
from itertools import pairwise
from socket import SO_SNDBUF, SOL_SOCKET
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from tests.web.fakes import ASSISTANT, KEY, PASSWORD, ROUND, Robot, hear, say, until
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed, InvalidStatus

from hexodus.wire import clock
from hexodus.wire.messages import parse
from hexodus_robot.web import __main__, live, meters
from hexodus_robot.web.connections import Who
from patience import HANG

LEASE = "7f3a91"


async def _closed(socket: ClientConnection) -> dict[str, Any]:
    """The last line before the robot closed the connection."""
    last: dict[str, Any] = {}
    async with asyncio.timeout(HANG):
        try:
            while True:
                last = json.loads(await socket.recv())
        except ConnectionClosed:
            return last


async def _hello(socket: ClientConnection, **fields: Any) -> dict[str, Any]:
    await say(socket, "hello", **fields)
    return await hear(socket, "hello")


async def test_hello_says_who_and_what(robot: Robot) -> None:
    page = await robot.page("Laptop")
    async with (
        robot.connect(page=page) as a,
        robot.connect(key=KEY) as b,
        robot.connect(key=KEY) as c,
        robot.connect(key=ASSISTANT) as d,
    ):
        found = [await _hello(a), await _hello(b, name="walk.py"), await _hello(c), await _hello(d, name="Owner")]
    assert [(f["kind"], f["name"]) for f in found] == [
        ("page", "Laptop"), ("program", "walk.py"), ("program", "program"), ("assistant", "Assistant"),
    ]  # fmt: skip
    assert len({f["client"] for f in found}) == 4
    assert found[0]["interface"] == "1.0" and found[0]["joints"] == robot.guard.joints


@pytest.mark.parametrize("rate", [0, 10, 30])
async def test_rate_of_states(robot: Robot, rate: int) -> None:
    """While the client hears of thirty rounds."""
    found: dict[str, list[float]] = {"round": [], "state": []}
    async with robot.connect(key=KEY) as socket:
        await _hello(socket, rate=rate)
        while len(found["round"]) < 30:
            message = json.loads(await socket.recv())
            found[message["t"]].append(message["now"])
    states = found["state"]
    assert bool(states) == bool(rate)
    assert all(b - a > 1 / rate - ROUND * 0.6 for a, b in pairwise(states)), states


@pytest.mark.parametrize("rate", [10, 30])
def test_as_many_states_as_asked_for(rate: int) -> None:
    client = live.Client(Who("program", "x"), 1, 1 / rate)
    sent: list[str] = []
    client.outbox.renew = lambda kind, line: sent.append(line)
    for i in range(300):
        late = 0.01 * (i % 3 == 0)  # a guard whose rounds do not begin on time
        client.offer_state(i * ROUND + late, "state", ROUND / 2)
    assert len(sent) == pytest.approx(10 * rate, abs=1)


async def test_commands_reach_the_guard_as_they_are(robot: Robot) -> None:
    robot.guard.answers = {
        "take": {"lease": LEASE},
        "wish": {"velocity": [0.1, 0, 0]},
        "arm": {"ok": False, "error": "part_missing"},
        "stand": {"ok": False, "error": "held_by_other", "holder": {
            "kind": "page", "name": "Desktop", "client": 9, "since": 1.0}},
    }  # fmt: skip
    wish = {"lease": LEASE, "seen": 5, "velocity": [0.1, 0, 0], "joints": {"gripper": 0.1}, "within": 0.2}
    async with robot.connect(key=KEY) as socket:
        await _hello(socket)
        await say(socket, "take", id=1, seen=5)
        assert (await hear(socket, "result", id=1))["lease"] == LEASE
        await say(socket, "wish", id=2, **wish)
        assert (await hear(socket, "result", id=2))["velocity"] == [0.1, 0, 0]
        await say(socket, "arm", id=3, lease=LEASE, seen=5)
        refused = await hear(socket, "result", id=3)
        assert refused["error"] == "part_missing" and "not responding" in refused["message"]
        await say(socket, "stand", id=4, lease=LEASE, seen=5)
        assert (await hear(socket, "result", id=4))["message"] == "Desktop is in control."
    assert [kind for kind, _ in robot.guard.got] == ["program"] * 4
    assert robot.guard.of("wish") == [{"t": "wish", "v": 1, "id": 2} | wish]
    assert robot.guard.of("take") == [{"t": "take", "v": 1, "id": 1, "seen": 5}]


async def test_it_says_with_what_the_robot_is_busy(robot: Robot) -> None:
    robot.guard.answers = {"take": {"ok": False, "error": "busy"}}
    async with robot.connect(key=KEY) as socket:
        await _hello(socket)
        for number, (status, words) in enumerate([("watching", "The robot is busy"), ("lying_down", "lying down")]):
            robot.guard.fields = {"status": status}
            await until(lambda status=status: robot.web.shared.status == status)
            await say(socket, "take", id=number, seen=5)
            assert words in (await hear(socket, "result", id=number))["message"]


async def test_a_message_that_is_wrong(robot: Robot) -> None:
    async with robot.connect(key=KEY) as socket:
        await _hello(socket)
        for text, number, code in [
            ('{"t":"wish","v":1,"id":7,"lease":"7f3a91"}', 7, "bad_message"),
            ("nonsense", None, "bad_message"),
            ('{"t":"end_permission","v":1,"id":8}', 8, "not_allowed"),
            ('{"t":"hello","v":1,"id":9}', 9, "bad_message"),
            ('{"t":"visible","v":1,"id":10,"visible":true}', 10, "not_allowed"),
            ('{"t":"ask","v":1,"id":11,"reason":"x"}', 11, "not_allowed"),
        ]:
            await socket.send(text)
            answer = await hear(socket, "result")
            assert (answer.get("id"), answer["error"], answer["ok"]) == (number, code, False)
        await socket.send("x" * 5000)
        assert (await _closed(socket))["error"] == "bad_message"
    assert not robot.guard.got


async def test_stop_before_hello(robot: Robot) -> None:
    async with robot.connect(key=KEY) as socket:
        await say(socket, "stop", id=1, reason="Too close")
        assert (await hear(socket, "result", id=1))["ok"]
        await _hello(socket)
    assert robot.guard.of("stop")[0]["by"] == {"kind": "program", "name": "program"}


async def test_no_hello(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live, "HELLO_WITHIN", 0.1)
    async with robot.connect(key=KEY) as socket:
        assert (await _closed(socket))["error"] == "bad_message"
    async with robot.connect(key=KEY) as socket:
        await say(socket, "take", seen=5)
        assert (await _closed(socket))["error"] == "bad_message"


async def test_who_may_connect(robot: Robot) -> None:
    page = await robot.page()
    for place in ("live", "sensors/camera"):
        async with robot.connect(place) as socket:
            assert (await _closed(socket))["error"] == "not_signed_in"
        with pytest.raises(InvalidStatus) as refused:
            await robot.connect(place, page=page, headers={"Origin": "http://evil.example"})
        assert refused.value.response.status_code == 403
        cookie = "; ".join(f"{name}={value}" for name, value in page.cookies.items())
        async with robot.connect(place, headers={"Cookie": cookie}) as socket:
            assert (await _closed(socket))["error"] == "not_allowed"
    async with robot.connect("sensors/nose", key=KEY) as socket:
        assert (await _closed(socket))["error"] == "not_supported"


@pytest.mark.parametrize(
    ("place", "key", "most"), [("live", KEY, 4), ("live", ASSISTANT, 2), ("sensors/camera", KEY, 4)]
)
async def test_most_connections(robot: Robot, place: str, key: str, most: int) -> None:
    page = await robot.page()
    sockets = [await robot.connect(place, key=key) for _ in range(most)]
    async with robot.connect(place, key=key) as late:
        assert (await _closed(late))["error"] == "busy"
    async with robot.connect(page=page) as mine:
        await _hello(mine)
    await sockets.pop().close()
    async with asyncio.timeout(HANG):
        while True:  # the robot needs a moment to see that one has gone
            # the robot may refuse and close before our message is sent
            with suppress(ConnectionClosed):
                async with robot.connect(place, key=key) as again:
                    await again.send(
                        '{"t":"hello","v":1}' if place == "live" else '{"want":{"color":"raw"},"wait_ms":0}'
                    )
                    if json.loads(await again.recv()).get("error") != "busy":
                        break
    for socket in sockets:
        await socket.close()


@pytest.mark.parametrize("deleted", [True, False])
async def test_a_key_that_is_gone_ends_its_connections_and_no_others(robot: Robot, deleted: bool) -> None:
    page = await robot.page()
    other = (await page.post("application-keys", json={"name": "Other"})).json()["key"]
    at = f"application-keys/{(await page.get('application-keys')).json()['keys'][0]['id']}"
    async with (
        robot.connect(key=KEY) as program,
        robot.connect("sensors/camera", key=KEY) as pictures,
        robot.connect(page=page) as own,
        robot.connect(key=other) as stays,
    ):
        for socket in (program, own, stays):
            await _hello(socket)
        assert (await page.request("DELETE" if deleted else "POST", at)).is_success
        last = await _closed(program)
        assert (last["ok"], last["error"], last["reason"]) == (False, "not_signed_in", "new_key")
        assert (await _closed(pictures))["error"] == "not_signed_in"
        await until(lambda: len(robot.guard.open) == 3)  # the shared one, the page and the other program
        await hear(own, "state")
        await hear(stays, "state")


async def test_a_new_password_ends_the_pages_of_the_others(robot: Robot) -> None:
    mine, other = await robot.page(), await robot.page("Laptop")
    async with robot.connect(page=mine) as a, robot.connect(page=other) as b, robot.connect(key=KEY) as c:
        for socket in (a, b, c):
            await _hello(socket)
        body = {"current": PASSWORD, "new": "another long password"}
        assert (await mine.post("password", json=body)).status_code == 204
        assert (await _closed(b))["reason"] == "new_key"
        await hear(a, "state")
        await hear(c, "state")
        assert (await mine.post("logout")).status_code == 204
        assert (await _closed(a))["error"] == "not_signed_in"


async def test_when_a_client_goes_its_guard_connection_closes(robot: Robot) -> None:
    socket = await robot.connect(key=KEY)
    await _hello(socket)
    assert len(robot.guard.open) == 2
    socket.transport.abort()  # as when a program is killed
    await until(lambda: len(robot.guard.open) == 1)


async def test_when_the_guard_ends_every_client_is_told(robot: Robot) -> None:
    async with robot.connect(key=KEY) as socket:
        await _hello(socket)
        await robot.guard.close()
        assert (await _closed(socket))["error"] == "guard_silent"
    async with robot.connect(key=KEY) as socket:
        await say(socket, "hello")
        assert (await _closed(socket))["error"] == "guard_silent"
    await robot.guard.start()
    async with robot.connect(key=KEY) as socket:
        await _hello(socket)
        await hear(socket, "state")


async def test_a_bundle_after_a_gap_is_passed_on_slowly(robot: Robot) -> None:
    """The guard disconnects a client with more than 20 messages in a round."""
    async with robot.connect(key=KEY) as socket:
        await _hello(socket)
        start = clock.now()
        for number in range(60):
            await say(socket, "keep", id=number, lease=LEASE, seen=5)
        await until(lambda: len(robot.guard.of("keep")) == 60)
        assert [m["id"] for m in robot.guard.of("keep")] == list(range(60))
        assert clock.now() - start >= 4 * ROUND


@pytest.mark.parametrize(
    "said", [{"reason": "x" * 201}, {"reason": "a\nb"}, {"reason": None}, {"why": 1}, {"reason": "x" * 5000}]
)
async def test_a_stop_is_obeyed_whatever_its_message_holds(robot: Robot, said: dict[str, Any]) -> None:
    async with robot.connect(key=KEY) as socket:
        await say(socket, "stop", id=1, **said)
        assert (await hear(socket, "result", id=1))["ok"], "before hello"
        await _hello(socket)
        await say(socket, "stop", id=2, **said)
        assert (await hear(socket, "result", id=2))["ok"]
    assert len(robot.guard.of("stop")) == 2


async def test_a_stop_overtakes_a_bundle(robot: Robot) -> None:
    async with robot.connect(key=KEY) as socket:
        await _hello(socket)
        for number in range(300):
            await say(socket, "keep", id=number, lease=LEASE, seen=5)
        await say(socket, "stop", id=999)
        await until(lambda: robot.guard.of("stop"))
        assert len(robot.guard.of("keep")) < 300
        await hear(socket, "result", id=999)
        await until(lambda: len(robot.guard.of("keep")) == 300)


async def test_what_was_sent_before_closing_still_counts(robot: Robot) -> None:
    async with robot.connect(key=KEY) as socket:
        await _hello(socket)
        for number in range(20):
            await say(socket, "keep", id=number, lease=LEASE, seen=5)
        await say(socket, "release", lease=LEASE)
    await until(lambda: robot.guard.of("release"))


async def test_a_slow_viewer_gets_the_newest_state_and_every_event(robot: Robot) -> None:
    async with robot.connect(key=KEY, max_queue=1) as slow, robot.connect(key=KEY) as quick:
        number = (await _hello(slow, rate=30))["client"]
        await _hello(quick, rate=30)
        for i in range(50):
            await robot.guard.tell(number, t="event", round=i, what="warning", warning="servo_warm")
        here = robot.guard.round
        await until(lambda: robot.guard.round > here + 3 / ROUND)
        await hear(quick, "state")
        seen: list[int] = []
        while len(seen) < 50:
            seen.append((await hear(slow, "event"))["round"])
        assert seen == list(range(50))


def test_an_outbox_keeps_only_the_newest_state() -> None:
    box = live.Outbox()
    sent: list[str] = []

    class Socket:
        async def send_text(self, text: str) -> None:
            sent.append(text)

    async def run() -> None:
        for i in range(5):
            box.renew("state", f"state {i}")
            box.renew("round", f"round {i}")
            box.add(f"event {i}")
        task = asyncio.create_task(box.run(Socket()))  # pyright: ignore[reportArgumentType]
        await until(lambda: "round 4" in sent)
        box.add("the last one")
        await until(lambda: "the last one" in sent)
        task.cancel()

    asyncio.run(run())
    assert sent == [*(f"event {i}" for i in range(5)), "state 4", "round 4", "the last one"]


async def test_a_client_that_stops_reading_is_let_go(robot: Robot) -> None:
    async with robot.connect(key=KEY, max_queue=1) as socket:
        number = (await _hello(socket))["client"]
        socket.transport.pause_reading()
        async with asyncio.timeout(HANG):
            with suppress(ConnectionError):  # the end of its connection
                while number in robot.guard.open:
                    await robot.guard.tell(number, t="event", round=1, what="warning", reason="x" * 200)
                    await asyncio.sleep(0)
        await until(lambda: number not in robot.guard.open)


@pytest.fixture
def quick_pings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(__main__, "PING_SECONDS", 1)
    monkeypatch.setattr(__main__, "PONG_SECONDS", 1)


@pytest.mark.usefixtures("quick_pings")  # before the robot, which begins with them
@pytest.mark.parametrize("place", ["live", "sensors/camera"])
async def test_a_client_that_stands_still_gives_its_place_back(robot: Robot, place: str) -> None:
    """A frozen tab, or a program at a breakpoint: what waits for it does not leave, and its connection stays open."""
    robot.camera.publish(bytes(1_000_000), clock.now())
    async with robot.connect(place, page=await robot.page(), max_queue=1, ping_interval=None) as socket:
        if place == "live":
            await _hello(socket, rate=30)
        else:
            await socket.send('{"want":{"color":"raw"},"wait_ms":0}')
        socket.transport.pause_reading()
        for guest in robot.web.door.guests.values():
            guest.setsockopt(SOL_SOCKET, SO_SNDBUF, 4096)
        assert robot.web.connections.browsers()
        await until(lambda: not robot.web.connections.browsers())
        socket.transport.abort()


# ---------------------------------------------------------------- the assistant's question


class _Scene:
    """Two visible pages and the assistant. `moment`: the time for those who ask whether a page is still there."""

    moment = 1000.0

    def __init__(self, robot: Robot) -> None:
        self.robot, self.number = robot, 0

    def connected(self, one: ClientConnection, two: ClientConnection, assistant: ClientConnection, number: int) -> None:
        self.one, self.two, self.assistant, self.number = one, two, assistant, number

    async def ask(self) -> None:
        await say(self.assistant, "ask", id=1, reason="Look behind the sofa")
        for page in (self.one, self.two):
            asked = await hear(page, "event", what="asked")
            assert (asked["client"], asked["reason"]) == (self.number, "Look behind the sofa")
            assert asked["by"] == {"kind": "assistant", "name": "Assistant"}

    async def ended(self, reason: str) -> None:
        for page in (self.one, self.two):
            assert (await hear(page, "event", what="ask_ended"))["reason"] == reason


@pytest.fixture
async def scene(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> Any:
    here = _Scene(robot)
    monkeypatch.setattr(live, "clock", SimpleNamespace(now=lambda: here.moment))
    pages: list[httpx.AsyncClient] = [await robot.page("Desktop"), await robot.page("Laptop")]
    async with (
        robot.connect(page=pages[0]) as one,
        robot.connect(page=pages[1]) as two,
        robot.connect(key=ASSISTANT) as assistant,
    ):
        for socket in (one, two):
            await _hello(socket)
            await say(socket, "visible", id=1, visible=True)
            await hear(socket, "result", id=1)
        here.connected(one, two, assistant, (await _hello(assistant))["client"])
        yield here


async def test_the_owner_allows_it(scene: _Scene) -> None:
    await scene.ask()
    await say(scene.one, "allow_assistant", id=2, seen=5, client=scene.number)
    await hear(scene.one, "result", id=2)
    await scene.robot.guard.tell(
        scene.number, t="event", round=6, what="control_given", client=scene.number, lease=LEASE
    )
    assert (await hear(scene.assistant, "event", what="control_given"))["lease"] == LEASE
    assert (await hear(scene.assistant, "result", id=1))["ok"]
    await scene.ended("allowed")
    assert scene.robot.guard.of("allow_assistant") == [
        {"t": "allow_assistant", "v": 1, "id": 2, "seen": 5, "client": scene.number}
    ]


async def test_the_owner_says_not_now(scene: _Scene) -> None:
    await scene.ask()
    await say(scene.assistant, "ask", id=9, reason="Again")
    assert (await hear(scene.assistant, "result", id=9))["error"] == "busy"
    await say(scene.two, "not_now", id=2, client=scene.number + 1)  # another question, long over
    assert (await hear(scene.two, "result", id=2))["ok"]
    await say(scene.two, "not_now", id=3, client=scene.number)
    answer = await hear(scene.assistant, "result", id=1)
    assert (answer["error"], answer["reason"]) == ("not_allowed", "not_now")
    await scene.ended("not_now")


async def test_nobody_answers(scene: _Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live, "QUESTION_SECONDS", 0.2)
    await scene.ask()
    answer = await hear(scene.assistant, "result", id=1)
    assert (answer["error"], answer["reason"]) == ("not_allowed", "timeout")
    await scene.ended("timeout")


async def test_the_assistant_goes_and_a_page_comes_late(scene: _Scene) -> None:
    await scene.ask()
    page = await scene.robot.page("Third")
    async with scene.robot.connect(page=page) as late:
        await _hello(late)
        await hear(late, "event", what="asked")
        await scene.assistant.close()
        assert (await hear(late, "event", what="ask_ended"))["reason"] == "gone"
    await scene.ended("gone")


async def test_without_a_visible_page_nobody_is_asked(scene: _Scene) -> None:
    for page in (scene.one, scene.two):
        await say(page, "visible", id=5, visible=False)
        await hear(page, "result", id=5)
    await say(scene.assistant, "ask", id=1, reason="x")
    assert (await hear(scene.assistant, "result", id=1))["error"] == "not_allowed"


async def test_permission_ends_three_seconds_after_the_last_page(scene: _Scene) -> None:
    guard, shared = scene.robot.guard, scene.robot.web.shared
    guard.fields = {"permission": {"client": scene.number, "until": clock.now() + 600}}
    await say(scene.one, "visible", id=5, visible=False)
    await hear(scene.one, "result", id=5)

    async def states() -> None:
        here = guard.round
        await until(lambda: shared.round > here + 2)

    for _ in range(5):
        await say(scene.two, "visible", id=6, visible=True)
        await hear(scene.two, "result", id=6)
        scene.moment += 2.9
        await states()
    assert not guard.of("end_permission"), "one page is still visible"
    await scene.two.close()
    await states()
    assert not guard.of("end_permission"), "it may come back"
    scene.moment += 0.2
    await until(lambda: guard.of("end_permission"))
    guard.fields = {}


async def test_a_hidden_page_that_goes_on_talking_does_not_keep_the_permission(scene: _Scene) -> None:
    """A page that is not in control measures its connection twice a second, also in a tab that nobody sees."""
    guard = scene.robot.guard
    guard.fields = {"permission": {"client": scene.number, "until": clock.now() + 600}}
    await scene.two.close()

    async def ended() -> object:
        await say(scene.one, "visible", id=5, visible=False)
        await hear(scene.one, "result", id=5)
        scene.moment += 0.5
        return guard.of("end_permission")

    await until(ended)


async def test_a_page_that_vanished_without_closing_is_not_visible(scene: _Scene) -> None:
    scene.moment += 3
    guard = scene.robot.guard
    guard.fields = {"permission": {"client": scene.number, "until": clock.now() + 600}}
    await until(lambda: guard.of("end_permission"))  # both are still connected
    await say(scene.assistant, "ask", id=1, reason="x")
    assert (await hear(scene.assistant, "result", id=1))["error"] == "not_allowed"


# ---------------------------------------------------------------- sensors


async def test_who_closes_while_waiting_gives_the_place_back(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[float] = []

    def note(_: meters.Pace, now: float) -> None:
        asked.append(now)

    monkeypatch.setattr(meters.Pace, "asked", note)
    robot.camera.publish(b"one", clock.now())
    for i in range(4):
        async with robot.connect("sensors/camera", key=KEY) as socket:
            await socket.send('{"want":{"color":"raw"},"after":1,"wait_ms":10000}')
            await until(lambda so_many=2 * (i + 1): len(asked) == so_many)  # once to connect, once for the picture

    async def welcome() -> bool:
        with suppress(ConnectionClosed):
            async with robot.connect("sensors/camera", key=KEY) as again:
                await again.send('{"want":{"color":"raw"},"wait_ms":0}')
                return json.loads(await again.recv()).get("error") != "busy"
        return False

    await until(welcome)


async def test_too_many_requests_at_once(robot: Robot) -> None:
    async with robot.connect("sensors/camera", key=KEY) as socket:
        for _ in range(50):
            await socket.send('{"want":{"color":"raw"},"wait_ms":10000}')
        assert (await _closed(socket))["error"] == "busy"


async def test_pictures_one_after_the_other(robot: Robot) -> None:
    robot.camera.publish(b"one", clock.now())
    async with robot.connect("sensors/camera", key=KEY) as socket:
        await socket.send('{"want":{"color":"jpeg","depth":"raw"}}')
        line = parse("sensors.out", await socket.recv(), exact=True)
        assert [await socket.recv(), await socket.recv()] == [b"one color jpeg", b"one depth raw"]
        await socket.send(json.dumps({"want": {"color": "raw"}, "after": line.number, "wait_ms": 50}))
        assert json.loads(await socket.recv())["error"] == "no_data"
        await socket.send('{"want":{}}')
        assert json.loads(await socket.recv())["error"] == "bad_message"
        robot.camera.publish(b"two", clock.now())
        await socket.send(json.dumps({"want": {"color": "raw"}, "after": line.number}))
        assert json.loads(await socket.recv())["number"] == 2
        assert await socket.recv() == b"two color raw"


async def test_the_camera_program_ends_and_comes_back(robot: Robot) -> None:
    robot.camera.publish(b"one", clock.now())
    request = '{"want":{"color":"raw"}}'
    async with robot.connect("sensors/camera", key=KEY) as socket:
        await socket.send(request)
        await socket.recv()
        assert await socket.recv() == b"one color raw"
        await robot.camera.close()
        for _ in range(2):
            await socket.send(request)
            assert json.loads(await socket.recv())["error"] == "sensor_missing"
        await robot.camera.start()
        robot.camera.publish(b"two", clock.now())
        await socket.send(request)
        assert json.loads(await socket.recv())["number"] == 2
        assert await socket.recv() == b"two color raw"
