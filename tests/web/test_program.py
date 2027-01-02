"""The program as systemd and the simulator start it, HTTPS, the display, and small readers of the system."""

import asyncio
import contextlib
import ctypes
import errno
import gc
import json
import os
import signal
import socket
import ssl
import struct
import subprocess
import sys
from collections.abc import AsyncGenerator, Iterator
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from tests.system.weak import weak_network
from tests.web.fakes import KEY, PASSWORD, Guard, hear, say, until
from websockets.asyncio.client import connect

from hexodus_robot import paths, settings
from hexodus_robot.messages.update import SetupResult
from hexodus_robot.settings.about import robot_name
from hexodus_robot.web import __main__ as program_file
from hexodus_robot.web import address, check, computer, display, door
from hexodus_robot.web.__main__ import make_server, read_setup
from hexodus_robot.web.app import Web
from hexodus_robot.web.door import network_listener
from patience import HANG

MOST = 10  # connections in the test of HTTPS


@pytest.fixture(autouse=True)
def held() -> Iterator[None]:
    yield
    while HELD:
        HELD.pop().close()


HELD: list[socket.socket] = []


def _free_port() -> int:
    """It stays ours until the end of the test: others that run at the same time look for one as well."""
    for port in range(9700, 10000):
        holder = socket.socket()
        try:
            holder.bind(("127.0.0.1", port))
        except OSError:
            holder.close()
            continue
        holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # afterward: for the program under test
        HELD.append(holder)
        return port
    raise AssertionError("no free port")


def _under_our_unit() -> None:
    """RestrictAddressFamilies of the unit file, done as systemd does it: by a filter on the system call `socket`."""
    unit = (paths.PACKAGE.parents[1] / "deploy/units/hexodus-web.service").read_text()
    (allowed,) = [line.partition("=")[2].split() for line in unit.splitlines() if "RestrictAddressFamilies" in line]
    number = {"x86_64": 41, "aarch64": 198}[os.uname().machine]
    load, equal, answer = 0x20, 0x15, 0x06
    steps = [(load, 0, 0, 0), (equal, 0, len(allowed) + 2, number), (load, 0, 0, 16)]
    steps += [(equal, len(allowed) - i, 0, getattr(socket, name)) for i, name in enumerate(allowed)]
    steps += [(answer, 0, 0, 0x50000 | errno.EAFNOSUPPORT), (answer, 0, 0, 0x7FFF0000)]
    code = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *step) for step in steps))
    program = ctypes.create_string_buffer(struct.pack("HxxxxxxP", len(steps), ctypes.addressof(code)))
    libc = ctypes.CDLL(None)
    assert libc.prctl(38, 1, 0, 0, 0) == 0 and libc.prctl(22, 2, program, 0, 0) == 0  # no new rights; the filter
    with pytest.raises(OSError, match="not supported"):
        socket.socket(socket.AF_NETLINK, socket.SOCK_RAW)


def _heaps_of_threads(process: int) -> int:
    """Those that the C library adds: 64 MiB of addresses each, of which the first part is in use."""
    parts = [line.split() for line in Path(f"/proc/{process}/maps").read_text().splitlines()]
    places = [(*(int(number, 16) for number in part[0].split("-")), part[1], len(part)) for part in parts]
    return sum(
        begin % 2**26 == 0 and end == next_begin and next_end - begin == 2**26 and (rights, unused) == ("rw-p", "---p")
        for (begin, end, rights, _), (next_begin, next_end, unused, _) in pairwise(places)
    )


@pytest.mark.parametrize("page", [None, True])
async def test_the_program_starts_and_ends_in_good_order(secrets: Path, page: bool | None) -> None:
    """page True without a certificate: the page stays closed, and everything local works."""
    if page:
        (paths.run_dir() / "setup.json").write_text('{"format":1,"page":true,"ok":true}')
    guard = Guard(list(settings.join_and_store().joint))
    await guard.start()
    port, told = _free_port(), paths.run_dir() / "notify"
    systemd = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    systemd.bind(str(told))
    systemd.setblocking(False)
    program = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "hexodus_robot.web", "--loopback", str(port),
        env=os.environ | {"NOTIFY_SOCKET": str(told)},
        stderr=subprocess.PIPE,
        preexec_fn=_under_our_unit,
    )  # fmt: skip
    try:
        loop = asyncio.get_running_loop()
        async with asyncio.timeout(HANG):
            while await loop.sock_recv(systemd, 100) != b"READY=1":
                pass
        key = {"Authorization": f"Bearer {KEY}"}
        async with (
            httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}/api/v1/", timeout=HANG) as client,
            connect(
                f"ws://127.0.0.1:{port}/api/v1/live",
                additional_headers=key,
                close_timeout=0.2,
                open_timeout=HANG,
                ping_interval=None,
            ) as live,
        ):
            assert (await client.get("session")).json()["signed_in"] is False
            await say(live, "hello")
            await hear(live, "state")
            await until(lambda: guard.of("show"))  # its text was made in a thread
            assert not _heaps_of_threads(program.pid)
            program.send_signal(signal.SIGTERM)
            async with asyncio.timeout(HANG):
                assert await program.wait() == 0
        assert not paths.web_socket().exists()
        assert program.stderr
        said = (await program.stderr.read()).decode()
        assert "Traceback" not in said and ("cannot be opened to the network" in said) == bool(page), said
    finally:
        if program.returncode is None:
            program.kill()
        await guard.close()
        systemd.close()


def _certificate(folder: Path, days: int) -> Path:
    """As the setup service makes it: signed by a key that is thrown away."""
    path = folder / "certificate.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
         "-keyout", str(folder / "certificate-key.pem"), "-out", str(path), "-days", str(days),
         "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
        check=True, capture_output=True,
    )  # fmt: skip
    return path


@contextlib.asynccontextmanager
async def _open_to_the_network(secrets: Path) -> AsyncGenerator[tuple[Web, int, ssl.SSLContext]]:
    certificate = _certificate(secrets, 825)
    guard = Guard(list(settings.join_and_store().joint))
    await guard.start()
    web = Web(settings.load_joined(), SetupResult(format=1, page=True, ok=True))
    assert web.certificate == certificate
    server, port = make_server(web, certificate), _free_port()
    tasks = [
        asyncio.create_task(server.serve([network_listener("127.0.0.1", port, web.door)])),
        asyncio.create_task(web.shared.run()),
    ]
    await server.open.wait()
    try:
        yield web, port, ssl.create_default_context(cafile=certificate)
    finally:
        server.should_exit = True
        await tasks[0]
        tasks[1].cancel()
        await guard.close()


async def test_https(secrets: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(door, "MOST", MOST)
    async with _open_to_the_network(secrets) as (web, port, trusted):
        await _use(web, port, trusted)


async def _use(web: Web, port: int, trusted: ssl.SSLContext) -> None:
    origin = f"https://localhost:{port}"
    async with httpx.AsyncClient(
        base_url=f"{origin}/api/v1/", verify=trusted, headers={"Origin": origin}, timeout=HANG
    ) as client:
        answer = await client.post("login", json={"password": PASSWORD, "name": "Desktop"})
        assert answer.status_code == 204 and "secure" in answer.headers["set-cookie"].lower()
        assert (await client.post("computer-name", json={"name": "x"})).status_code == 204
        cookie = "; ".join(f"{name}={value}" for name, value in client.cookies.items())
        headers = {"Origin": origin, "Cookie": cookie}
        address = f"wss://localhost:{port}/api/v1/live"
        async with connect(
            address, ssl=trusted, additional_headers=headers, close_timeout=0.2, open_timeout=HANG, ping_interval=None
        ) as live:
            await say(live, "hello")
            await hear(live, "state")
    silent = [socket.create_connection(("127.0.0.1", port)) for _ in range(20)]  # none begins the handshake
    await until(lambda: len(web.door.guests) == MOST)
    async with httpx.AsyncClient(base_url=f"{origin}/api/v1/", verify=trusted, timeout=HANG) as client:
        assert (await client.get("session")).status_code == 200
    for one in silent:
        one.close()
    with pytest.raises(httpx.HTTPError):  # nothing readable on this port
        async with httpx.AsyncClient(timeout=HANG) as plain:
            await plain.get(f"http://localhost:{port}/api/v1/session")


def _cut_off(port: int, trusted: ssl.SSLContext, ask: bytes) -> None:
    """A visitor that asks, reads the first of the answer and is gone without a goodbye."""
    with (
        socket.create_connection(("127.0.0.1", port), HANG) as plain,
        trusted.wrap_socket(plain, server_hostname="localhost") as visitor,
    ):
        visitor.sendall(ask)
        assert visitor.recv(1000)
        visitor.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))


async def test_visitors_that_were_cut_off_leave_nothing(secrets: Path) -> None:
    """Nobody needs a password for that, and the memory of this program has a ceiling."""

    def left() -> int:
        return sum(type(one) is door.Protocol for one in gc.get_objects())

    async with _open_to_the_network(secrets) as (_, port, trusted):
        before = left()
        gc.collect()
        gc.disable()  # it runs by the number of objects, not by the bytes that they hold
        try:
            for _ in range(20):
                ask = b"GET /api/v1/session HTTP/1.1\r\nHost: localhost\r\n\r\n"
                await asyncio.to_thread(_cut_off, port, trusted, ask)
            await until(lambda: left() <= before)
        finally:
            gc.enable()


async def test_a_stranger_gets_small_buffers(secrets: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    held: list[tuple[int, int]] = []
    made = door.Protocol.connection_made

    def seen(self: door.Protocol, transport: Any) -> None:
        made(self, transport)
        held.append((len(transport._ssl_protocol._ssl_buffer), transport.get_read_buffer_limits()[1]))

    monkeypatch.setattr(door.Protocol, "connection_made", seen)
    async with (
        _open_to_the_network(secrets) as (_, port, trusted),
        httpx.AsyncClient(verify=trusted, timeout=HANG) as client,
    ):
        assert (await client.get(f"https://localhost:{port}/api/v1/session")).status_code == 200
    assert held == [(door.INCOMING, door.INCOMING)]


@pytest.mark.parametrize("short", [False, True])
async def test_one_robot_has_one_address(secrets: Path, monkeypatch: pytest.MonkeyPatch, short: bool) -> None:
    """With a host that sends 443 and 80 here, and with an older one that does not."""
    trusted = ssl.create_default_context(cafile=await asyncio.to_thread(_certificate, secrets, 825))
    (paths.run_dir() / "setup.json").write_text('{"format":1,"page":true,"ok":true}')
    if short:
        (paths.run_dir() / "short-address").touch()
    monkeypatch.setattr(address, "PORT", port := _free_port())
    monkeypatch.setattr(address, "PLAIN_PORT", plain := _free_port())
    here = {"0.0.0.0": "127.0.0.1", "::": "::1"}

    def listen(at: str, port: int, to: door.Door) -> door.Listener:
        return network_listener(here[at], port, to)

    monkeypatch.setattr(program_file, "network_listener", listen)
    guard = Guard(list(settings.join_and_store().joint))
    await guard.start()
    task = asyncio.create_task(program_file.serve())
    name = robot_name()
    try:
        async with httpx.AsyncClient(verify=trusted, timeout=HANG) as client:

            async def ask(host: str, path: str = "") -> httpx.Response:
                return await client.get(f"https://localhost:{port}/{path}", headers={"Host": host})

            async def opened() -> bool:
                with contextlib.suppress(httpx.ConnectError):
                    await ask("localhost")
                    return True
                return False

            await until(opened)
            old = await ask(f"{name}.local:{port}", "settings/this?x=1")
            assert (old.status_code == 307) is short
            assert old.headers.get("location") == (f"https://{name}.local/settings/this" if short else None)
            for host in (f"{name}.local", f"10.0.0.7:{port}"):
                assert (await ask(host)).status_code != 307
            assert (await ask(f"{name}.local:{port}", "api/v1/session")).status_code == 200  # programs keep working
            if short:
                answer = await client.get(f"http://127.0.0.1:{plain}/api/v1/session", headers={"Host": "elsewhere.org"})
                assert (answer.status_code, answer.content) == (307, b"")
                assert answer.headers["location"] == f"https://{name}.local/" and "set-cookie" not in answer.headers
                words = await client.get(f"http://127.0.0.1:{plain}/any", headers={"Host": "elsewhere.org"})
                assert words.status_code == 200 and f'<a href="https://{name}.local/">Continue</a>' in words.text
                assert "elsewhere" not in words.text and "set-cookie" not in words.headers
                assert (await client.post(f"http://127.0.0.1:{plain}/api/v1/setup", json={})).status_code == 307
            else:
                with pytest.raises(httpx.ConnectError):
                    await client.get(f"http://127.0.0.1:{plain}/")
    finally:
        signal.raise_signal(signal.SIGTERM)
        await task
        await guard.close()


@pytest.mark.parametrize("secure", [False, True])
async def test_what_a_slow_viewer_sees_is_never_old(secrets: Path, secure: bool) -> None:
    async with _open_to_the_network(secrets) as (web, port, trusted):
        plain, plain_port = make_server(web), _free_port()
        task = asyncio.create_task(plain.serve([network_listener("127.0.0.1", plain_port, web.door)]))
        await plain.open.wait()
        await until(lambda: web.shared.round)
        async with weak_network(port if secure else plain_port, 20_000) as weak:  # 30 states a second need 50,000
            slow = socket.socket()
            slow.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
            slow.connect(("127.0.0.1", weak))
            address = f"{'wss' if secure else 'ws'}://localhost:{weak}/api/v1/live"
            key = {"Authorization": f"Bearer {KEY}"}
            async with connect(
                address, sock=slow, ssl=trusted if secure else None, additional_headers=key, max_queue=1,
                close_timeout=0.2,
            open_timeout=HANG, ping_interval=None) as live:  # fmt: skip
                await say(live, "hello", rate=30)
                behind = [web.shared.round - (await hear(live, "state"))["round"] for _ in range(50)]
        plain.should_exit = True
        await task
    # In rounds of the guard, which are as late as the rest. Q24: no queue older than 0.5 s; the relay holds a little.
    assert max(behind) < 18, behind


@pytest.mark.parametrize(("days", "ok"), [(825, True), (30, False)])
async def test_the_check_tells_the_end_of_the_certificate(
    folders: Path, monkeypatch: pytest.MonkeyPatch, days: int, ok: bool
) -> None:
    before = datetime.now(UTC) - timedelta(minutes=5)
    path = await asyncio.to_thread(_certificate, folders, days)
    ends = check.certificate_ends(path.read_text()) - timedelta(days=days)
    assert before < ends < datetime.now(UTC) + timedelta(minutes=5)
    monkeypatch.setattr(check, "clock_set", lambda: True)
    items = {item.name: item for item in check.computer_items(path)}
    assert items["certificate"].ok is ok


@pytest.mark.parametrize(("system", "recordings", "ok"), [(9, 1, False), (1, 9, True)])
def test_the_check_tells_the_room_where_the_recordings_lie(
    folders: Path, monkeypatch: pytest.MonkeyPatch, system: int, recordings: int, ok: bool
) -> None:
    """They may have a partition of their own, and the recorder stops when that one is full."""
    (paths.var_dir() / "web").mkdir(parents=True, exist_ok=True)
    kept = paths.var_dir() / "recordings"
    kept.mkdir(exist_ok=True)

    def room(at: Path) -> SimpleNamespace:
        return SimpleNamespace(free=(recordings if at == kept else system) * 10**9)

    monkeypatch.setattr(check.shutil, "disk_usage", room)
    [item] = [item for item in check.computer_items(None) if item.name == "storage"]
    assert item.ok is ok, item


def test_a_certificate_that_is_none() -> None:
    with pytest.raises(ValueError, match="no certificate"):
        check.certificate_ends("text")


def test_display() -> None:
    applied = SetupResult(format=1, page=True, ok=True)
    assert display.lines("robot-7f3a", ["10.0.0.7"], applied) == ["robot-7f3a", "10.0.0.7:8443"]
    assert display.lines("robot-7f3a", ["192.168.100.123"], applied) == ["robot-7f3a", "192.168.100.123", "port 8443"]
    assert display.lines("robot-7f3a", ["192.168.100.123"], applied, short=True) == [
        "robot-7f3a.local",
        "192.168.100.123",
    ]
    twice = display.lines("robot-7f3a", ["10.0.0.7"], applied, short=True, renamed="robot-7f3a-2")
    assert twice == ["name used twice", "now robot-7f3a-2", "robot-7f3a.local", "10.0.0.7"]
    assert display.lines("robot-7f3a", ["10.0.0.7"], None) == ["robot-7f3a", "10.0.0.7", "Web page: off"]
    wrong = SetupResult(format=1, page=False, ok=False, message="setup.toml, line 4: the password is too short")
    assert display.lines("r" * 40, [], wrong) == ["Setup file line 4", "r" * 18, "Web page: off"]


def test_the_name_that_the_network_gave(folders: Path) -> None:
    file = paths.run_dir() / "name-in-network"
    assert address.renamed("robot-7f3a") == ""
    for text, other in (
        ('s "robot-7f3a"\n', ""),
        ('s "Robot-7F3A"\n', ""),
        ('s "robot-7f3a-2"\n', "robot-7f3a-2"),
        ("nonsense", ""),
    ):
        file.write_text(text)
        assert address.renamed("robot-7f3a") == other


def test_a_setup_file_that_cannot_be_read_leaves_the_page_off(folders: Path) -> None:
    assert read_setup() is None
    file = paths.run_dir() / "setup.json"
    file.write_text(json.dumps({"format": 1, "page": True, "ok": True}))
    assert read_setup() == SetupResult(format=1, page=True, ok=True)
    file.write_text('{"format":1,"page":"yes"}')
    assert read_setup() is None


def test_wifi_strength_in_words() -> None:
    assert [computer.bars(dbm) for dbm in (-40, -60, -61, -67, -68, -75, -76, -95)] == [4, 4, 3, 3, 2, 2, 1, 1]


def test_computer(tmp_path: Path) -> None:
    here = computer.Computer("Test", tmp_path)
    first, second = here.info(), here.info()
    assert 0 <= first.load <= 1 and second.up >= first.up > 0 and first.storage[1] > first.storage[0] > 0
    assert not any(address.startswith("127.") for address in first.network.addresses) if first.network else True
