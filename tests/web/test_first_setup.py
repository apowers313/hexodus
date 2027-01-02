"""First setup in a browser: the web program and the host's real network service, and who tries to misuse them."""

import asyncio
import contextlib
import hashlib
import ipaddress
import json
import logging
import socket
from base64 import b64encode
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.routing import APIRoute
from tests.host import conftest as host_fixtures
from tests.host import test_network
from tests.host.test_network import HOME, PASSWORD, WIFI
from tests.host.test_network import Robot as Host
from tests.web.fakes import ASSISTANT, OWNER_FILE, Guard, until

from hexodus.wire.lines import Lines
from hexodus_host import network, setup
from hexodus_robot import paths, settings
from hexodus_robot.messages.http import ForgetWifi, JoinWifi
from hexodus_robot.messages.network import NetworkTold, WifiNetwork
from hexodus_robot.messages.update import SetupResult
from hexodus_robot.transport import LineServer
from hexodus_robot.web import __main__, display, first_setup
from hexodus_robot.web import app as app_module
from hexodus_robot.web.__main__ import make_server, own_wifi_page
from hexodus_robot.web.access import Access
from hexodus_robot.web.app import Web, create_app
from hexodus_robot.web.computer import addresses, interface_has
from hexodus_robot.web.door import Listener, network_listener
from patience import HANG

computer, host = host_fixtures.computer, test_network.robot
ON = SetupResult(format=1, page=True, ok=True)


def free_port() -> int:
    for port in range(9500, 9700):
        with contextlib.suppress(OSError), socket.create_server(("127.0.0.1", port)):
            return port
    raise AssertionError("no free port")


def routes(page: "Page") -> Iterator[tuple[str, str]]:
    for route in create_app(page.web).routes:
        if isinstance(route, APIRoute) and route.path.startswith("/api/v1"):
            yield from ((method, route.path.removeprefix("/api/v1")) for method in route.methods or ())


class Page:
    """The web program on a network, and browsers that ask it."""

    def __init__(self, web: Web, port: int) -> None:
        self.web, self.port = web, port
        self._clients: list[httpx.AsyncClient] = []

    def browser(self, port: int = 0, headers: dict[str, str] | None = None) -> httpx.AsyncClient:
        port = port or self.port
        client = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}/api/v1/",
            headers={"Origin": f"http://127.0.0.1:{port}"} | (headers or {}),
            timeout=HANG,
        )
        self._clients.append(client)
        return client

    async def close(self) -> None:
        for client in self._clients:
            await client.aclose()


@pytest.fixture
async def page(host: Host, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Page]:
    root = host.computer.root
    for name, folder in {"RUN": "run/hexodus", "ETC": "etc/hexodus", "VAR": "var/lib/hexodus"}.items():
        (root / folder).mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(f"HEXODUS_{name}", str(root / folder))
    (root / "etc/hexodus/robot.toml").write_text(OWNER_FILE)
    web = Web(settings.join_and_store(), ON)
    port = free_port()
    server = make_server(web)
    task = asyncio.create_task(server.serve([network_listener("127.0.0.1", port, web.door)]))
    await asyncio.wait_for(server.open.wait(), HANG)
    found = Page(web, port)
    yield found
    await found.close()
    server.should_exit = True
    await task
    await asyncio.to_thread(host.off)


def _text(answer: httpx.Response) -> tuple[str, str]:
    error = answer.json()["error"]
    return error["code"], error["message"]


# ---------------------------------------------------------------- on a network


async def test_the_code_and_a_password_sign_in(host: Host, page: Page, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    (host.air / "cable").touch()
    host.on()
    code = host.told.code
    browser = page.browser()
    told = await browser.get("session")
    assert told.json() == {"name": page.web.info.name, "signed_in": False, "setup": "code"}
    assert code not in told.text
    wrong = await browser.post("setup", json={"code": "aaaa-aaaa", "password": PASSWORD})
    assert _text(wrong) == ("not_signed_in", "That is not the code on the display.")
    short = await browser.post("setup", json={"code": code, "password": "too short"})
    assert _text(short) == ("bad_message", "The robot's password has fewer than 15 characters.")
    assert not host.password()
    typed = f" {code.upper().replace('-', ' ')} "
    done = await browser.post("setup", json={"code": typed, "password": PASSWORD, "name": "Desktop"})
    assert done.status_code == 204, done.text
    session = (await browser.get("session")).json()
    assert (session["signed_in"], session["computer"]) == (True, "Desktop") and "setup" not in session
    other = page.browser()
    assert (await other.post("login", json={"password": PASSWORD, "name": "x"})).status_code == 204
    said = caplog.text + repr(caplog.records)
    assert not any(secret in said for secret in (code, typed.strip(), PASSWORD))


async def test_before_that_nothing_else_answers(host: Host, page: Page) -> None:
    """Not even to the assistant, whose key the setup file may have given."""
    folder = host.place.secrets / "web"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "assistant-key").write_text(hashlib.sha256(ASSISTANT.encode()).hexdigest())
    page.web.access = Access(folder)
    (host.air / "cable").touch()
    host.on()
    clients = [page.browser(), page.browser(headers={"Authorization": f"Bearer {ASSISTANT}"})]
    seen = 0
    for method, path in routes(page):
        if f"{method} {path}" in ("GET /session", "POST /setup"):
            continue
        address = path[1:].format(name="camera", kind="color", action="restart", key="0" * 16)
        for client in clients:
            answer = await client.request(method, address, json={"password": "x", "name": "x"})
            assert answer.status_code in (401, 400), (method, path)
            seen += 1
    assert seen > 40


async def test_a_code_cannot_be_guessed(host: Host, page: Page) -> None:
    (host.air / "cable").touch()
    host.on()
    code = host.told.code
    browser = page.browser()
    answers = [await browser.post("setup", json={"code": f"{i}", "password": PASSWORD}) for i in range(12)]
    assert [_text(a)[0] for a in answers] == ["not_signed_in"] * 10 + ["busy"] * 2
    right = await browser.post("setup", json={"code": code, "password": PASSWORD})
    assert _text(right)[0] == "busy", "after ten tries not even the right one, for a minute"
    assert host.told.code == code, "tries of a stranger do not change what the owner reads"


async def test_a_foreign_page_cannot_send_the_form(host: Host, page: Page) -> None:
    (host.air / "cable").touch()
    host.on()
    body: Any = {"code": host.told.code, "password": PASSWORD}
    for headers in (
        {"Origin": "http://evil.example"},
        {"Origin": "null"},
        {"Host": "evil.example", "Origin": "http://evil.example"},  # its name was made to lead to the robot
        {"Host": f"192.0.2.1:{page.port}", "Origin": f"http://192.0.2.1:{page.port}"},
        {"Host": "", "Origin": "http://"},
    ):
        answer = await page.browser(headers=headers).post("setup", json=body)
        assert _text(answer)[0] == "not_allowed", headers
    assert not host.password()
    (paths.run_dir() / "name-in-network").write_text(f's "{page.web.info.name}-2"\n')  # another robot had the name
    name = f"{page.web.info.name}-2.local"
    named = page.browser(headers={"Host": name, "Origin": f"http://{name}"})
    assert (await named.post("setup", json=body)).status_code == 204


async def test_the_second_of_two_computers_is_told(
    host: Host,
    page: Page,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(network, "IDLE", HANG)
    (host.air / "cable").touch()
    host.on()
    body = {"code": host.told.code}
    answers = await asyncio.gather(
        *(page.browser().post("setup", json=body | {"password": f"{PASSWORD} {i}"}) for i in range(2))
    )
    good = [answer for answer in answers if answer.status_code == 204]
    assert len(good) == 1
    (bad,) = [answer for answer in answers if answer not in good]
    assert _text(bad) == ("not_allowed", "This robot has a password now. Sign in with it.")
    assert "set-cookie" not in bad.headers


async def test_after_the_hour_and_with_an_older_host(host: Host, page: Page) -> None:
    browser = page.browser()
    assert (await browser.get("session")).json() == {"name": page.web.info.name, "signed_in": False}
    (host.place.run / "network.json").write_text('{"format":1,"closed":true}')
    assert (await browser.get("session")).json()["setup"] == "closed"
    answer = await browser.post("setup", json={"code": "aaaa-aaaa", "password": PASSWORD})
    assert _text(answer) == ("not_allowed", "Setup is closed. Switch the robot off and on.")
    (host.place.run / "network.json").write_text('{"format":1,"code":"k7m2-9xpw","until":0.1}')
    assert (await browser.get("session")).json()["setup"] == "closed"
    setup.store_password(host.place, "x")
    assert "setup" not in (await browser.get("session")).json()


# ---------------------------------------------------------------- on the robot's own Wi-Fi


@pytest.fixture
async def plain(host: Host, page: Page, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[int]:
    port = free_port()
    monkeypatch.setattr(first_setup, "OWN_ADDRESS", "127.0.0.1")
    monkeypatch.setattr(first_setup, "OWN_PORT", port)
    monkeypatch.setattr(__main__, "OWN_WIFI_SECONDS", 0.02)

    def on_loopback(address: str, port: int, door: Any, interface: str) -> Listener:
        assert interface == "wlan0"
        return network_listener(address, port, door, "lo")

    monkeypatch.setattr(__main__, "network_listener", on_loopback)
    task = asyncio.create_task(own_wifi_page(page.web))
    yield port
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def _reached(port: int) -> bool:
    with contextlib.suppress(OSError):
        _, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.close()
        return True
    return False


HERE = {"Host": "127.0.0.1", "Origin": "http://127.0.0.1"}


async def _wait(port: int, *, open_: bool = True) -> None:
    async def so() -> bool:
        return await _reached(port) == open_

    await until(so)


async def test_password_and_wifi_on_the_robots_own_wifi(host: Host, page: Page, plain: int) -> None:
    assert not await _reached(plain)
    host.on()
    await _wait(plain)
    here = page.browser(plain, HERE)
    assert (await here.get("session")).json()["setup"] == "own_wifi"
    told = (await here.get("setup")).json()
    assert told["code"] == host.told.wifi_code and told["networks"][0]["name"] == "home"
    wrong = await here.post("setup", json={"password": PASSWORD, "network": "home", "wifi_password": "wrong one"})
    assert wrong.status_code == 204, wrong.text
    await until(lambda: host.told.failed == "wrong_password" and host.told.own_wifi == "open")
    await _wait(plain)
    again = (await page.browser(plain, HERE).get("setup")).json()
    assert (again["failed"], again["network"], again["password_kept"]) == ("wrong_password", "home", True)
    done = await page.browser(plain, HERE).post(
        "setup", json={"password": "", "network": "home", "wifi_password": WIFI}
    )
    assert done.status_code == 204, done.text
    await until(host.password)
    await _wait(plain, open_=False)
    signed = page.browser()
    assert (await signed.post("login", json={"password": PASSWORD, "name": "x"})).status_code == 204


async def test_the_plain_page_knows_nothing_but_the_setup(host: Host, page: Page, plain: int) -> None:
    host.on()
    await _wait(plain)
    here = page.browser(plain, HERE)
    for method, path in routes(page):
        if path in ("/session", "/setup"):
            continue
        address = path[1:].format(name="camera", kind="color", action="restart", key="0" * 16)
        assert (await here.request(method, address)).status_code in (404, 405), path
    body = {"password": PASSWORD, "network": "home", "wifi_password": WIFI}
    for headers in (
        {"Host": "evil.example", "Origin": "http://evil.example"},
        {"Host": "127.0.0.1", "Origin": "http://evil.example"},
        {"Host": "127.0.0.1", "Origin": ""},
        {"Host": "127.0.0.1", "Origin": "https://127.0.0.1"},
    ):
        assert _text(await page.browser(plain, headers).post("setup", json=body))[0] == "not_allowed", headers
    forged = page.browser(plain, {"Host": "evil.example"})
    assert _text(await forged.get("setup"))[0] == "not_allowed", "the code is told to this page alone"
    alone = await here.post("setup", json={"password": PASSWORD})
    assert _text(alone) == ("bad_message", "Choose a Wi-Fi.")
    assert not host.password()


# ---------------------------------------------------------------- a Wi-Fi later


async def test_wifi_later_needs_a_signed_in_page(host: Host, page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(network, "IDLE", HANG)
    (host.air / "cable").touch()
    host.networks(HOME | {"School": {"password": "", "flags": "[WPA2-EAP-CCMP][ESS]"}})
    test_network.guard(host, {"ok": True})
    host.on()
    code = host.told.code
    browser = page.browser()
    assert (await browser.post("setup", json={"code": code, "password": PASSWORD})).status_code == 204
    found = (await browser.get("wifi")).json()
    assert found["card"] and [(n["name"], n["kind"]) for n in found["networks"]] == [
        ("home", "password"),
        ("School", "user_name"),
    ]
    wrong = await browser.post("wifi", json={"network": "home", "password": "not that"})
    assert _text(wrong) == (
        "wifi_wrong_password",
        "The robot couldn't join: wrong Wi-Fi password.",
    )
    assert (await browser.post("wifi", json={"network": "home", "password": WIFI})).status_code == 204
    stranger = page.browser()
    assert _text(await stranger.post("wifi", json={"network": "home", "password": WIFI}))[0] == "not_signed_in"
    assert _text(await stranger.get("wifi"))[0] == "not_signed_in"


async def test_a_later_wifi_is_kept_once_a_signed_in_page_came_through_it(
    host: Host, page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(network, "IDLE", HANG)
    (host.air / "cable").touch()
    test_network.guard(host, {"ok": True})
    host.on()
    browser, stranger = page.browser(), page.browser()
    body = {"code": host.told.code, "password": PASSWORD}
    assert (await browser.post("setup", json=body)).status_code == 204
    assert (await browser.post("wifi", json={"network": "home", "password": WIFI})).status_code == 204
    asked = list[tuple[str, str]]()

    def through(answer: bool) -> None:
        def look(interface: str, address: str) -> bool:
            asked.append((interface, address))
            return answer

        monkeypatch.setattr(app_module, "interface_has", look)

    through(False)  # over the cable
    assert (await browser.get("session")).json()["signed_in"]
    assert asked == [("wlan0", "127.0.0.1")]
    through(True)
    assert not (await stranger.get("session")).json()["signed_in"]
    assert len(asked) == 1 and host.told.to_keep and not setup.networks(host.place)
    assert (await browser.get("session")).json()["signed_in"]
    await until(lambda: "home" in setup.networks(host.place) and not host.told.to_keep)


async def test_taking_a_wifi_away(host: Host, page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(network, "IDLE", HANG)
    (host.air / "cable").touch()
    test_network.guard(host, {"ok": True})
    host.on()
    browser = page.browser()
    assert (await browser.post("setup", json={"code": host.told.code, "password": PASSWORD})).status_code == 204
    assert (await browser.get("wifi")).json()["known"] == []
    setup.save(host.place, "", setup.Wifi("home", WIFI, ""))
    assert (await browser.get("wifi")).json()["known"] == [{"name": "home", "in_use": False}]
    stranger = await page.browser().post("wifi/forget", json={"network": "home"})
    assert _text(stranger)[0] == "not_signed_in"
    assert _text(await browser.post("wifi/forget", json={"network": "x"}))[0] == "not_found"
    code, text = _text(await browser.post("wifi/forget", json={"network": "home"}))
    assert code == "wifi_last" and "network cable" in text
    assert (await browser.post("wifi/forget", json={"network": "home", "confirmed": code})).status_code == 204
    assert not setup.networks(host.place)


def test_an_address_belongs_to_one_interface() -> None:
    six = [line.split() for line in Path("/proc/net/if_inet6").read_text().splitlines()]
    known = {(words[-1], str(ipaddress.IPv6Address(int(words[0], 16)))) for words in six} | {*addresses().items()}
    if not known:
        pytest.skip("this computer has no network")
    for interface, address in known:
        assert interface_has(interface, address) and interface_has(interface, f"{address}%{interface}")
        assert not interface_has("wlan-not-here", address)
    assert not interface_has(next(iter(known))[0], "192.0.2.1")
    assert not interface_has(next(iter(known))[0], "2001:db8::1")


async def test_an_older_host_joins_without_a_trial_and_takes_nothing_away(folders: Path) -> None:
    """It does not know `try`, and says so without a word."""
    asked = list[str]()

    async def service(lines: Lines) -> None:
        kind = json.loads(await lines.read() or b"")["t"]
        asked.append(kind)
        answer = {"ok": True} if kind == "join" else {"ok": False, "error": "bad_message"}
        await lines.send(json.dumps({"t": "result"} | answer).encode() + b"\n")

    server = LineServer(folders / "run/network.sock", service, 1000)
    await server.start()
    await first_setup.join(folders / "run/network.sock", JoinWifi(network="Home", password="example-only"))
    assert asked == ["try", "join"]
    with pytest.raises(first_setup.Refused, match="Update it first"):
        await first_setup.forget(folders / "run/network.sock", ForgetWifi(network="Home"))
    await server.close()


async def test_only_a_few_wait_for_the_network_service(folders: Path) -> None:
    """On the robot's own Wi-Fi the form needs no sign-in, and a request goes on when whoever sent it has gone."""
    asked, answer = list[Lines](), asyncio.Event()

    async def service(lines: Lines) -> None:
        asked.append(lines)
        await answer.wait()
        await lines.send(b'{"t":"result","ok":true}\n')

    server = LineServer(folders / "run/network.sock", service, 1000)
    await server.start()
    tries = [asyncio.create_task(first_setup.ask(folders / "run/network.sock", t="networks")) for _ in range(10)]
    await until(lambda: len(asked) == 4 and sum(one.done() for one in tries) == 6)
    answer.set()
    found = await asyncio.gather(*tries, return_exceptions=True)
    assert [one.code for one in found if isinstance(one, first_setup.Refused)] == ["busy"] * 6
    await server.close()


async def test_an_older_host_says_what_to_do(page: Page, host: Host) -> None:
    setup.store_password(host.place, "x")
    with pytest.raises(first_setup.Refused, match="Update it first"):
        await first_setup.wifi_list(page.web.network_socket)


# ---------------------------------------------------------------- the display


def told(**fields: Any) -> NetworkTold:
    return NetworkTold.model_validate({"format": 1} | fields)


CODES = {"code": "k7m2-9xpw", "wifi_code": "k7m2-9xpw-hd4c", "until": 1e9}
SHOWN: list[tuple[str, list[str], NetworkTold, bool, list[str]]] = [
    (
        "no password, on a network", ["192.0.2.57"], told(**CODES), True,
        ["Open in a browser:", "robot-7f3a.local", "port 8443", "or 192.0.2.57:8443", "code k7m2-9xpw"],
    ),
    (
        "no password, no network", [], told(**CODES, own_wifi="open"), True,
        ["Join the Wi-Fi", "robot-7f3a", "Wi-Fi password:", "k7m2-9xpw-hd4c", "k7m2-9xpw-hd4c"],
    ),
    (
        "a computer has joined", [], told(**CODES, own_wifi="joined"), True,
        ["Open in a browser:", "192.168.7.1"],
    ),
    ("trying", [], told(**CODES, own_wifi="joining", failed="not_found"), True, ["Joining Wi-Fi..."]),
    (
        "could not join", [], told(**CODES, own_wifi="open", failed="wrong_password"), True,
        ["Wi-Fi failed:", "wrong password?", "Join the Wi-Fi", "robot-7f3a", "Wi-Fi password:", "k7m2-9xpw-hd4c",
         "k7m2-9xpw-hd4c"],
    ),
    ("after the hour", ["192.0.2.57"], told(closed=True), True, ["Setup closed.", "Switch off and on"]),
    ("has a password", ["192.0.2.57"], told(), False, ["robot-7f3a", "192.0.2.57:8443"]),
    ("older host", ["192.0.2.57"], told(), True, ["robot-7f3a", "192.0.2.57:8443"]),
]  # fmt: skip


@pytest.mark.parametrize(
    ("addresses", "seen", "locked", "wanted"), [row[1:] for row in SHOWN], ids=[r[0] for r in SHOWN]
)
def test_what_the_display_shows(addresses: list[str], seen: NetworkTold, locked: bool, wanted: list[str]) -> None:
    assert display.lines("robot-7f3a", addresses, ON, seen, locked=locked) == wanted
    long = display.lines("r" * 32, addresses, ON, seen, locked=locked)
    assert all(len(text) <= display.WIDTH for text in long)


def test_the_display_with_the_short_address_and_a_name_used_twice() -> None:
    def shown(renamed: str) -> list[str]:
        return display.lines("robot-7f3a", ["192.0.2.57"], ON, told(**CODES), locked=True, short=True, renamed=renamed)

    assert shown("") == ["Open in a browser:", "robot-7f3a.local", "or 192.0.2.57", "code k7m2-9xpw"]
    assert shown("robot-7f3a-2")[1] == "robot-7f3a-2.local"


def test_the_display_without_a_network_card_and_with_a_mistake() -> None:
    assert display.lines("robot-7f3a", [], ON, told(**CODES), locked=True, wifi=False) == [
        "No network.",
        "Plug in a cable",
    ]
    wrong = SetupResult(format=1, page=False, ok=False, message="line 4: x has", short="password too short")
    assert display.lines("robot-7f3a", [], wrong)[:2] == ["Setup file line 4", "password too short"]
    assert max(map(len, display.WHY.values())) <= display.WIDTH


async def test_the_display_changes_at_once(host: Host, page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(__main__, "DISPLAY_SECONDS", 0.05)
    monkeypatch.setattr(__main__, "has_wifi", lambda: True)
    monkeypatch.setattr(__main__, "addresses", dict)
    guard = Guard(list(page.web.joined.joint))
    await guard.start()
    tasks = [asyncio.create_task(page.web.shared.run()), asyncio.create_task(__main__.show_address(page.web))]
    (host.place.run / "network.json").write_text(told(**CODES, own_wifi="open").model_dump_json())
    shown = lambda: [m["text"] for m in guard.of("show")]  # noqa: E731
    await until(lambda: "k7m2-9xpw-hd4c" in shown())
    (host.place.run / "network.json").write_text(told(**CODES, own_wifi="joining").model_dump_json())
    await until(lambda: shown()[-1] == "Joining Wi-Fi...")
    guard.fields = {}
    assert "k7m2" not in guard.state().model_dump_json(), "what the display shows is in no state, so in no recording"
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await guard.close()


# ---------------------------------------------------------------- small readers


def test_codes_are_compared_as_people_type_them() -> None:
    for typed in ("k7m2-9xpw", "K7M29XPW", " k7m2 9xpw ", "k7mz-qxpw", "k7m2--9xpw"):
        assert first_setup.same_code(typed, "k7m2-9xpw"), typed
    for typed in ("", "-", "k7m2-9xp", "k7m2-9xpww", "k7m2-9xpv", "\u212a7m2-9xpw\u0301"):
        assert not first_setup.same_code(typed, "k7m2-9xpw") or typed.startswith("\u212a"), typed
    assert not first_setup.same_code("", "")
    assert not set(first_setup.LOOK_ALIKES) & set(map(ord, network.SIGNS))
    assert set(first_setup.LOOK_ALIKES.values()) <= set(map(ord, network.SIGNS))


def test_both_sides_mean_the_same_address() -> None:
    assert (first_setup.OWN_ADDRESS, first_setup.OWN_PORT) == (network.OWN_ADDRESS, network.OWN_PORT)
    assert network.WHY.keys() == display.WHY.keys()
    assert all(WifiNetwork(name="x", signal=1, kind=k) for k in ("password", "open", "user_name", "other"))  # type: ignore[arg-type]


def test_a_person_is_told_to_open_the_name_without_https():
    """Apple's browsers hang at https and a name that they do not know."""
    assert first_setup.address.to_open("robot-7f3a", short=True) == "http://robot-7f3a.local"
    assert first_setup.address.to_open("robot-7f3a", short=False) == "https://robot-7f3a.local:8443"


def test_a_damaged_file_does_not_put_a_code_into_the_log(folders: Path, caplog: pytest.LogCaptureFixture) -> None:
    (paths.run_dir() / "network.json").write_text(json.dumps({"format": 2, "code": "k7m2-9xpw"}))
    assert first_setup.told() == NetworkTold(format=1)
    assert "k7m2" not in caplog.text and "network.json" in caplog.text


def test_the_page_before_the_warning_holds_only_its_own_script():
    page = first_setup.before_warning("robot-7f3a", "https://robot-7f3a.local")
    text = bytes(page.body).decode()
    assert '<a href="https://robot-7f3a.local/">Continue</a>' in text
    assert "Proceed to robot-7f3a.local" in text
    script = text.split("<script>")[1].split("</script>")[0]
    proof = b64encode(hashlib.sha256(script.encode()).digest()).decode()
    assert f"script-src 'sha256-{proof}'" in page.headers["content-security-policy"]
    assert "<script>x" not in bytes(first_setup.before_warning("<script>x", "https://a").body).decode()


MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
CHROMIUM = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
)
PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
STEPS = {
    "chrome": "Proceed to robot-7f3a.local",
    "edge": "Continue to robot-7f3a.local",
    "firefox": "Accept the Risk and Continue",
    "safari": "visit this website",
}


@pytest.mark.parametrize(
    ("browser", "told"),
    [
        (CHROMIUM, {"chrome"}),
        (f"{CHROMIUM} Edg/143.0.0.0", {"edge"}),
        ("Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0", {"firefox"}),
        (f"{MAC}AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1 Safari/605.1.15", {"safari"}),  # an iPad, too
        (f"{PHONE}Version/26.1 Mobile/15E148 Safari/604.1", {"safari"}),
        (f"{PHONE}CriOS/143.0.0.0 Mobile/15E148 Safari/604.1", set(STEPS)),  # Safari inside, with a warning of its own
        (f"{CHROMIUM} OPR/125.0.0.0", set(STEPS)),
        ("curl/8.18", set(STEPS)),
        ("", set(STEPS)),
    ],
)
async def test_the_page_before_the_warning_tells_the_steps_of_this_browser(browser: str, told: set[str]) -> None:
    app = first_setup.without_https("robot-7f3a", "https://robot-7f3a.local")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://robot-7f3a.local", timeout=HANG
    ) as client:
        page = (await client.get("/", headers={"User-Agent": browser})).text
    assert {name for name, step in STEPS.items() if step in page} == told


async def test_the_page_before_the_warning_offers_the_number_to_who_came_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On the owner's Mac the name opened this page, and hung with https; the number worked."""
    monkeypatch.setattr(first_setup, "addresses", lambda: {"usb0": "192.168.7.1", "wlan0": "192.0.2.7"})

    def interface_has(interface: str, address: str) -> bool:
        return interface == "wlan0" and address in ("192.0.2.7", "fe80::7%wlan0")

    monkeypatch.setattr(first_setup, "interface_has", interface_has)
    app = first_setup.without_https("robot-7f3a", "https://robot-7f3a.local")

    async def page(asked: str, arrived: str, browser: str = CHROMIUM) -> str:
        async def on_robot(scope: Any, receive: Any, send: Any) -> None:
            await app(scope | {"server": (arrived, 8080)}, receive, send)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(on_robot), base_url="http://x", timeout=HANG
        ) as client:
            return (await client.get("/", headers={"Host": asked, "User-Agent": browser})).text

    for arrived in ("192.0.2.7", "fe80::7%wlan0"):
        text = await page("robot-7f3a.local", arrived)
        assert '<a href="https://robot-7f3a.local/">Continue</a>' in text
        assert 'href="https://192.0.2.7/"' in text
        assert "192.168.7.1" not in text  # that network is another one
    assert "does not open" not in await page("192.0.2.7", "192.0.2.7")

    # Apple's browsers hang at a name whose certificate they do not know, and show their warning for a number.
    for browser in (
        f"{MAC}AppleWebKit/605.1.15 (KHTML, like Gecko) Version/27.2 Safari/605.1.15",
        f"{PHONE}Version/27.2 Mobile/15E148 Safari/604.1",
        f"{PHONE}CriOS/143.0.0.0 Mobile/15E148 Safari/604.1",
    ):
        text = await page("robot-7f3a.local", "192.0.2.7", browser)
        assert '<a href="https://192.0.2.7/">Continue</a>' in text and "https://robot-7f3a.local" not in text


@pytest.mark.parametrize(
    ("asked", "arrived", "there"),
    [
        ("192.0.2.7", "192.0.2.7", "192.0.2.7"),
        ("192.0.2.7:80", "192.0.2.7", "192.0.2.7"),
        ("[2001:db8::7]", "2001:db8::7", "[2001:db8::7]"),
        ("robot-7f3a.local", "192.0.2.7", "robot-7f3a.local"),
        ("192.0.2.8", "192.0.2.7", "robot-7f3a.local"),  # not the robot's: a foreign page cannot choose where it leads
        ("evil.example", "192.0.2.7", "robot-7f3a.local"),
    ],
)
async def test_who_comes_by_number_without_https_keeps_the_number(asked: str, arrived: str, there: str) -> None:
    """The name may not work on that computer."""
    app = first_setup.without_https("robot-7f3a", "https://robot-7f3a.local")

    async def answer(path: str) -> httpx.Response:
        async def on_robot(scope: Any, receive: Any, send: Any) -> None:
            await app(scope | {"server": (arrived, 8080)}, receive, send)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(on_robot), base_url="http://x", timeout=HANG
        ) as client:
            return await client.get(path, headers={"Host": asked})

    page = (await answer("/")).text
    assert f'<a href="https://{there}/">Continue</a>' in page and f'"Proceed to {there}"' in page
    onward = await answer("/api/v1/session")
    assert (onward.status_code, onward.headers["location"]) == (307, f"https://{there}/")
