"""What strangers can reach and do, tried on the programs as their units start them (Q3, Q10, Q29 to Q31; section 14).

Whose files are whose is read from the units and the lists of accounts and folders: a test has one account only.
"""

import asyncio
import contextlib
import hashlib
import io
import json
import os
import random
import re
import signal
import socket
import stat
import struct
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute, APIWebSocketRoute
from mcap.reader import make_reader
from PIL import Image
from tests.host.test_install import sandbox
from tests.system.units import (
    HERE,
    HOST_UNITS,
    PASSWORD,
    SYSUSERS,
    UNITS,
    Computer,
    computer,
    read_unit,
    tmpfiles,
    until,
    usable,
    words,
)
from tests.web.test_http import ANYBODY
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import unix_connect

from hexodus.wire import clock
from hexodus.wire.messages.sensors import Part
from patience import HANG
from rospider_os import settings
from rospider_os.messages.update import SetupResult
from rospider_os.paths import TREE
from rospider_os.transport import SensorServer
from rospider_os.web.app import Web, create_app

__all__ = ["computer"]

SERVICES = sorted(UNITS.glob("*.service"))
KEY = "program-key-of-the-tests"
WEB, GUARD = "rospider-web.service", "rospider-guard.service"
LIDAR, CAMERA = "rospider-lidar.service", "rospider-camera.service"


@pytest.fixture(scope="module")
def running() -> Iterator[Computer]:
    """One robot for all that only knocks at its doors."""
    if why := usable():
        pytest.skip(why)
    with (
        tempfile.TemporaryDirectory(prefix="unit-", ignore_cleanup_errors=True) as folder,
        Computer(Path(folder)) as computer,
    ):
        computer.set_up()
        (computer.secrets / "program-key").write_text(hashlib.sha256(KEY.encode()).hexdigest())
        computer.board()
        computer.once("rospider-settings.service")
        for unit in (GUARD, "rospider-motion.service", LIDAR, CAMERA, WEB):
            computer.start(unit)
        with computer.http(Authorization=f"Bearer {KEY}") as client:
            # The board speaks a second after it was switched on.
            until(lambda: client.get("/api/v1/state").json().get("status", "not_known") != "not_known")
        yield computer


def raw(computer: Computer, data: bytes, *, nonsense: bool = False) -> bytes:
    """Everything that comes back for some bytes. To nonsense perhaps nothing comes: it is given up when somebody who
    came later has an answer."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(HANG)
        sock.connect(str(computer.run / "web/api.sock"))
        got = b""
        try:
            sock.sendall(data)
            if nonsense:
                with computer.http() as later:
                    later.get("/api/v1/session")
                sock.shutdown(socket.SHUT_WR)
            while piece := sock.recv(65536):
                got += piece
        except ConnectionError:
            pass
        return got


def well(computer: Computer) -> None:
    """The page answers, and no mistake of our own was noted."""
    with computer.http() as client:
        assert client.get("/api/v1/session").status_code == 200
    log = computer.log(WEB)
    assert "Traceback" not in log and "ERROR" not in log, log


# ---------------------------------------------------------------- without a sign-in


@pytest.fixture
def addresses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Every address that the web program has, asked from itself: a new one is tried without being named here."""
    for name in ("etc", "var", "run"):
        (tmp_path / name).mkdir()
        monkeypatch.setenv(f"HEXODUS_{name.upper()}", str(tmp_path / name))
    app = create_app(Web(settings.join_and_store(), SetupResult(format=1, page=True, ok=True)))
    found: list[tuple[str, str]] = []
    for route in app.routes:
        if isinstance(route, APIRoute):
            found += [(method, route.path) for method in route.methods or ()]
        elif isinstance(route, APIWebSocketRoute):
            found.append(("WebSocket", route.path))
    assert len(found) > 20
    filled = {"name": "scan", "kind": "scan", "action": "restart"}
    return [(method, re.sub(r"\{(\w+)[^}]*\}", lambda m: filled.get(m[1], "x"), path)) for method, path in found]


@pytest.mark.parametrize("headers", [
    {}, {"Authorization": "Bearer"}, {"Authorization": "Bearer wrong"}, {"Authorization": f"Basic {KEY}"},
    {"Cookie": "rospider_browser=wrong"}, {"Cookie": "rospider_browser=" + "a" * 4000},
    {"Host": "elsewhere.example", "Origin": "http://elsewhere.example"},  # a foreign name that leads to the robot
], ids=["nothing", "no key", "wrong key", "other scheme", "wrong cookie", "long cookie", "foreign name"])  # fmt: skip
def test_nothing_is_open_without_a_sign_in(
    running: Computer, addresses: list[tuple[str, str]], headers: dict[str, str]
) -> None:
    with running.http(**headers) as client:
        for method, path in addresses:
            if f"{method} {path.removeprefix('/api/v1')}" in ANYBODY or not path.startswith("/api/"):
                continue
            if method == "WebSocket":
                told = _first_word(running, path, headers)
                assert told["error"] == "not_signed_in", (path, told)
                continue
            answer = client.request(method, path, content=b"{}")
            assert answer.status_code == 401, (method, path, answer.status_code, answer.text)
    well(running)


def _first_word(computer: Computer, path: str, headers: dict[str, str]) -> dict[str, str]:
    given = {name: value for name, value in headers.items() if name != "Host"}
    host = headers.get("Host", "robot")
    with unix_connect(str(computer.run / "web/api.sock"), f"ws://{host}{path}", additional_headers=given) as live:
        first = json.loads(live.recv(5))
        with pytest.raises(ConnectionClosed):
            live.recv(5)
    return first


def test_a_foreign_page_changes_nothing_with_the_cookie_of_the_owner(
    running: Computer, addresses: list[tuple[str, str]]
) -> None:
    signed_in = running.sign_in()
    for origin in ("http://elsewhere.example", "null", "https://robot", "http://robot:81", "http://robot.example"):
        headers = signed_in | {"Origin": origin}
        with running.http(**headers) as client:
            for method, path in addresses:
                if method == "WebSocket":
                    with (
                        pytest.raises(InvalidStatus) as refused,
                        unix_connect(
                            str(running.run / "web/api.sock"), f"ws://robot{path}", additional_headers=headers
                        ),
                    ):
                        pass
                    assert refused.value.response.status_code == 403, (origin, path)
                elif method not in ("GET", "HEAD"):
                    answer = client.request(method, path, content=b"{}")
                    assert answer.status_code == 403, (origin, method, path, answer.text)
    with running.http(**signed_in) as client:
        assert client.get("/api/v1/session").json()["signed_in"]


def test_without_a_password_nobody_gets_in(computer: Computer) -> None:
    computer.set_up(password="")
    computer.once("rospider-settings.service")
    computer.start(WEB)
    with computer.http(Origin=HERE) as client:
        for tried in ("", " ", "rospider", "password", PASSWORD, "\0" * 20):
            answer = client.post("/api/v1/login", json={"password": tried, "name": "Desktop"})
            assert answer.status_code in (400, 401, 403) and "set-cookie" not in answer.headers, answer.text
        assert client.get("/").status_code == 200  # the page itself opens, and says so


def test_ten_guesses_a_minute(computer: Computer) -> None:
    """Q30. Also the right password has to wait then; who is signed in goes on."""
    computer.set_up()
    computer.once("rospider-settings.service")
    computer.start(WEB)
    inside = computer.sign_in()
    with computer.http(Origin=HERE) as client:
        told = [client.post("/api/v1/login", json={"password": f"guess number {i}", "name": "x"}) for i in range(14)]
        errors = [answer.json()["error"]["code"] for answer in told]
        assert errors[:9] == ["not_signed_in"] * 9 and set(errors[10:]) == {"busy"}, errors
        assert client.post("/api/v1/login", json={"password": PASSWORD, "name": "x"}).status_code == 409
    with computer.http(**inside) as client:
        assert client.get("/api/v1/settings").status_code == 200
    assert "guess number" not in computer.log(WEB)


# ---------------------------------------------------------------- hostile input


HOST = b"Host: robot\r\n"
PATHS = [
    "/../../../../etc/passwd", "/..%2f..%2f..%2fetc%2fpasswd", "/%2e%2e/%2e%2e/etc/passwd", "//etc/passwd",
    "/assets/../../../../../etc/passwd", "/assets/..%5c..%5cetc%5cpasswd", "/assets/%00", "/%ff%fe", "/" + "a" * 5000,
    "/api/v1/sensors/..%2f..%2frobot.json/scan", "/api/v1/sensors/%2e%2e/scan", "/api/v1/update/../logs",
    "/api/v1/update/%2e%2e%2f%2e%2e", "/etc/rospider/secrets/web/password", "/.git/config", "/api/v1/", "/api",
    "/openapi.json", "/recordings/faults", "/api/v1/recordings/..%2f..", "http://elsewhere.example/etc/passwd",
]  # fmt: skip


@pytest.mark.parametrize("path", PATHS)
def test_no_path_leads_out_of_the_page(running: Computer, path: str) -> None:
    key = b"Authorization: Bearer " + KEY.encode() + b"\r\n"
    for more in (b"", key):
        answer = raw(running, b"GET " + path.encode() + b" HTTP/1.1\r\n" + HOST + more + b"Connection: close\r\n\r\n")
        code = int(answer.split()[1])
        assert code in (200, 400, 401, 403, 404, 422), answer[:300]
        assert b"root:" not in answer and b"scrypt" not in answer and b"[core]" not in answer
        if code == 200:  # the page itself, for an address that it knows how to show
            assert b"<!doctype html>" in answer.lower()
    well(running)


def test_malformed_requests_get_an_answer_and_no_line_in_the_log(running: Computer) -> None:
    before, chance = running.log(WEB), random.Random(5)
    login = b"POST /api/v1/login HTTP/1.1\r\n" + HOST + b"Connection: close\r\n"
    bodies = [b"[" * 60_000, b"\xff\xff", b"", b"null", b'{"password":"\\ud800","name":"x"}', b'{"password":1e999}']
    requests = [login + b"Content-Length: %d\r\n\r\n" % len(body) + body for body in bodies]
    requests += [login + b"Content-Length: 99999999999\r\n\r\n" + b"x" * 70_000, login + b"Content-Length: -5\r\n\r\n"]
    requests += [
        b"GET / HTTP/1.1\r\n\r\n",
        b"\0" * 100,
        b"\x16\x03\x01\x02\0\x01\0\x01\xfc\x03\x03",
    ]
    requests += [b"GET / HTTP/1.1\r\n" + HOST + b"X: " + b"x" * 2_000_000 + b"\r\n\r\n", b"GET /" + b"a" * 200_000]
    requests += [chance.randbytes(3000) + b"\r\n\r\n" for _ in range(20)]
    for request in requests:
        answer = raw(running, request, nonsense=True)
        assert not answer or answer.split()[1][:1] == b"4", (request[:80], answer[:200])
    assert running.log(WEB) == before
    well(running)


def test_a_body_that_nobody_wanted_does_not_flow_for_ever(running: Computer) -> None:
    """The answer is "Sign in first". What still comes is dropped, but not gigabytes of it."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(HANG)
        sock.connect(str(running.run / "web/api.sock"))
        sock.sendall(b"POST /api/v1/application-keys HTTP/1.1\r\n" + HOST + b"Transfer-Encoding: chunked\r\n\r\n")
        assert b" 401 " in sock.recv(65536)
        with pytest.raises(ConnectionError):
            for _ in range(500):
                sock.sendall(b"10000\r\n" + b"x" * 65536 + b"\r\n")
    well(running)


def _frame(kind: int, data: bytes, *, end: bool = True, length: int | None = None) -> bytes:
    """As a browser sends it, with a mask of zeros."""
    n = len(data) if length is None else length
    size = bytes([0x80 | n]) if n < 126 else struct.pack(">BH", 254, n) if n < 65536 else struct.pack(">BQ", 255, n)
    return bytes([end << 7 | kind]) + size + bytes(4) + data


HELLO = _frame(1, b'{"t":"hello","v":1}')
FRAMES = {
    "a terabyte": _frame(1, b"x", length=1 << 40),
    "noise": random.Random(7).randbytes(5000),
    "bytes": HELLO + _frame(2, b"\0\1"),
    "no text": HELLO + _frame(1, b"\xff\xfe"),
    "a long line": HELLO + _frame(1, b"x" * 20_000),
    "deep": HELLO + _frame(1, b"[" * 4000),
    "endless pieces": HELLO + _frame(1, b"x", end=False) + _frame(0, b"y" * 60_000, end=False) * 3,
    "a flood": HELLO + _frame(1, b'{"t":"visible","v":1,"visible":true}') * 3000,
}


@pytest.mark.parametrize("path", ["/api/v1/live", "/api/v1/sensors/scan"])
@pytest.mark.parametrize("name", FRAMES)
def test_malformed_websockets(running: Computer, name: str, path: str) -> None:
    ask = (
        f"GET {path} HTTP/1.1\r\nHost: robot\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        f"Sec-WebSocket-Key: AAAAAAAAAAAAAAAAAAAAAA==\r\nAuthorization: Bearer {KEY}\r\n\r\n"
    )
    before = running.log(WEB)
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(HANG)
        sock.connect(str(running.run / "web/api.sock"))
        sock.sendall(ask.encode())
        assert b" 101 " in sock.recv(4096)
        # An answer or the end, never silence. The end may come before everything is sent.
        with contextlib.suppress(ConnectionError):
            sock.sendall(FRAMES[name])
        with contextlib.suppress(ConnectionError):
            assert sock.recv(4096)
    time_line = running.log(WEB).removeprefix(before)
    assert "UTF-8" not in time_line, time_line
    well(running)


@pytest.mark.parametrize("name", [
    "guard/web.sock", "guard/ros.sock", "guard/motion.sock", "guard/watch.sock", "guard/service.sock",
    "sensors/camera/camera.sock", "sensors/lidar/lidar.sock",
])  # fmt: skip
def test_guard_and_sensor_programs_take_any_bytes(running: Computer, name: str) -> None:
    chance = random.Random(name)
    hello = b'{"t":"hello","v":1,"name":"x"}\n'
    inputs = [b"x" * 1_000_000, b"\0" * 5000 + b"\n", b"[" * 5000 + b"\n", hello + b"[" * 3000 + b"\n", b"\xff\xfe\n"]
    inputs += [hello + b'{"t":"stop","v":1' + b" " * 70_000 + b"}\n", b"\n" * 5000, b'{"t":"hello","v":1e999}\n']
    inputs += [chance.randbytes(2000) + b"\n" for _ in range(20)]
    for data in inputs:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(HANG)
            sock.connect(str(running.run / name))
            with contextlib.suppress(ConnectionError):
                sock.sendall(data)
                sock.shutdown(socket.SHUT_WR)
                while sock.recv(65536):
                    pass
    assert all(program.poll() is None for program in running.started.values())
    assert not any("Traceback" in running.log(unit) for unit in running.started)
    with socket.socket(socket.AF_UNIX) as sock:  # the next one is heard as before
        sock.settimeout(HANG)
        sock.connect(str(running.run / name))
        with contextlib.suppress(BrokenPipeError):  # a door for one client may answer "busy" and close before this
            sock.sendall(hello)
        assert sock.recv(4096)
    with running.http(Authorization=f"Bearer {KEY}") as client:
        assert client.get("/api/v1/state").json()["status"] in ("watching", "stopped")


# ---------------------------------------------------------------- the network


def _listening(process: int) -> set[tuple[str, int]]:
    """TCP and UDP of this program's network that another computer could reach, by /proc."""
    found: set[tuple[str, int]] = set()
    for kind, state in (("tcp", "0A"), ("tcp6", "0A"), ("udp", "07"), ("udp6", "07")):
        for line in Path(f"/proc/{process}/net/{kind}").read_text().splitlines()[1:]:
            address, port = line.split()[1].split(":")
            if line.split()[3] == state and address not in ("0100007F", "00000000000000000000000001000000"):
                found.add((kind[:3], int(port, 16)))
    return found


def test_which_ports_the_programs_open(computer: Computer) -> None:
    """Q29: with the page off none, with the page on that one, by the unit that alone has the computer's network."""
    computer.set_up(page=False)
    computer.board()
    computer.once("rospider-settings.service")
    units = [GUARD, "rospider-motion.service", "rospider-lidar.service", "rospider-recorder.service", WEB]
    for unit in units:
        computer.start(unit)
    for unit in units:
        assert _listening(computer.inside(unit)) == set(), unit
    computer.end(WEB)
    computer.set_up(page=True)
    make = "openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 30 -subj /CN=robot"
    files = ["-keyout", computer.secrets / "certificate-key.pem", "-out", computer.secrets / "certificate.pem"]
    subprocess.run([*make.split(), *files], check=True, capture_output=True)
    computer.start(WEB)
    assert _listening(computer.inside(WEB)) == {("tcp", 8443)}


# ---------------------------------------------------------------- whose files are whose


def _accounts() -> dict[str, set[str]]:
    """Account -> its groups by the list of accounts, without what a unit adds."""
    text = SYSUSERS.read_text()
    found = {name: {name} for name in re.findall(r"^u (\S+)", text, re.M)}
    for name, group in re.findall(r"^m (\S+)\s+(\S+)", text, re.M):
        found[name].add(group)
    return found


def _groups(unit: Path) -> set[str]:
    found = read_unit(unit)
    return _accounts()[found["User"][0]] | set(words(found, "Group") + words(found, "SupplementaryGroups"))


def test_who_may_open_each_door_of_the_guard(running: Computer) -> None:
    """The guard gives web.sock and its like to a group; each such group must be that of one program (9.7)."""
    allowed = {
        "web.sock": {WEB},
        "ros.sock": {"rospider-ros-bridge.service", "rospider-ros@.service"},
        "motion.sock": {"rospider-motion.service"},
        "watch.sock": {"rospider-recorder.service"},
    }
    for name, units in allowed.items():
        assert stat.S_IMODE((running.run / "guard" / name).stat().st_mode) == 0o660
        group = f"rospider-{name.removesuffix('.sock')}"
        assert {u.name for u in SERVICES if group in _groups(u)} - {GUARD} == units, name
    # The assistant comes in through the web server, which shows it to the owner as what it is.
    assert not {"rospider-ros", "rospider-web"} & _accounts()["rospider-mcp"]
    assert not {"rospider-ros", "rospider-web"} & _groups(UNITS / "rospider-mcp@.service")
    # Whoever may connect here can keep the robot from being armed: only the administrator, for the update service.
    assert stat.S_IMODE((running.run / "guard/service.sock").stat().st_mode) == 0o600
    source = (TREE / "guard/program/door.cpp").read_text()
    assert source.index("::umask(0177)") < source.index("::bind(")


def test_what_each_program_can_write() -> None:
    """Folders of its own and nothing else: nobody can take a name there that another program needs."""
    allowed = {
        GUARD: {"/run/rospider/guard"},
        "rospider-settings.service": {"/run/rospider/settings", "/var/lib/rospider/settings"},
        "rospider-recorder.service": {"/run/rospider/recorder", "/var/lib/rospider/recordings"},
        "rospider-camera.service": {"/run/rospider/sensors/camera"},
        "rospider-lidar.service": {"/run/rospider/sensors/lidar"},
        WEB: {"/run/rospider/web", "/var/lib/rospider/web", "/etc/rospider/secrets/web"},
    }
    folders = {path: (int(mode, 8), owner, group) for _, path, mode, owner, group in tmpfiles()}
    used = {"/etc/rospider/secrets/mcp": "rospider-mcp"}  # only read
    by_systemd: set[str] = set()  # made for the account of the unit at its start, and gone with it
    for unit in SERVICES:
        found = read_unit(unit)
        assert found["ProtectSystem"] == ["strict"] and found["PrivateTmp"] == ["yes"], unit.name
        writable = words(found, "ReadWritePaths")
        assert set(writable) == allowed.get(unit.name, set()), unit.name
        assert not {"root", "0"} & set(words(found, "User") + words(found, "Group")), unit.name
        used |= dict.fromkeys(writable, found["User"][0])
        by_systemd |= {f"/run/{name}" for name in words(found, "RuntimeDirectory")}
        shown = {path.split(":")[0] for path in words(found, "BindPaths")}
        assert shown <= {*writable, "/etc/rospider"}, unit.name
    for path, (bits, owner, group) in folders.items():
        assert not bits & 0o022, path  # only its account makes files in it
        assert owner == used.get(path, "root"), path
        assert group == owner, path
        if "secrets/" in path:
            assert bits & 0o077 == 0
    assert by_systemd == {"/run/rospider/recorder"}
    assert used.keys() == folders.keys() & used.keys() | by_systemd
    assert not by_systemd & folders.keys()  # it would take away a folder of the host
    release = (TREE / "host/rospider_host/releases.py").read_text()
    assert '"loop,ro,nodev,nosuid"' in release  # programs on the card are read-only


def test_no_file_of_a_program_can_be_written_by_all(running: Computer) -> None:
    for file in [*running.run.rglob("*"), *running.var.rglob("*"), *running.etc.rglob("*")]:
        mode = file.lstat().st_mode
        if file.name != "api.sock":  # for every program on the robot: it asks for a key
            assert not mode & stat.S_IWOTH, file


@pytest.mark.parametrize("unit", [*SERVICES, *sorted(HOST_UNITS.glob("*.service"))], ids=lambda unit: unit.name)
def test_systemd_calls_no_program_of_the_release_exposed(unit: Path) -> None:
    """The highest value is 10. What the host runs as administrator is not measured, only that it asks no network."""
    if unit.parent == HOST_UNITS:
        assert "RootDirectory" not in read_unit(unit)
        return
    name = unit.name.replace("@.", "@1.")
    done = sandbox(rf"""mkdir -p /tmp/seen && sed -E 's#^(Exec\w+=-?)/\S+#\1/bin/true#' /src/{unit.relative_to(TREE)} \
        > /tmp/seen/{name} && systemd-analyze security --offline=yes --no-pager /tmp/seen/{name}""")
    value = re.search(r"exposure level for \S+: ([0-9.]+)", done.stdout)
    assert value, done.stdout + done.stderr
    assert float(value[1]) < 6, done.stdout


# ---------------------------------------------------------------- secrets


# "longpassword" stands in an earlier state of this file, as an example.
SECRET = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----\s+[A-Za-z0-9+/]|scrypt\$[0-9]+\$[0-9]+\$[0-9]+\$[A-Za-z0-9+/=]{20}"
    rb"|\bAKIA[0-9A-Z]{16}|\bgh[pousr]_[A-Za-z0-9]{36}|\bpsk\s*=\s*\"?(?!longpassword)[^\s\"$<{]{8}"
)


def test_no_secret_is_in_the_files_of_the_project() -> None:
    """Q31. Keys made for a test are made by the test."""
    names = subprocess.run(["git", "ls-files", "-z"], cwd=TREE, capture_output=True, check=True).stdout.split(b"\0")
    found = [
        name for name in names if name and (file := TREE / name.decode()).is_file() and SECRET.search(file.read_bytes())
    ]
    assert not found


def test_the_search_finds_what_it_looks_for() -> None:
    for secret in (
        b"-----BEGIN OPENSSH PRIVATE KEY-----\nb3Bl",
        b"scrypt$16384$8$5$" + b"A" * 24,
        b'psk="' + b"x" * 12,
    ):
        assert SECRET.search(secret)


@pytest.mark.slow
def test_no_secret_was_ever_in_the_history() -> None:
    log = subprocess.run(
        ["git", "log", "--all", "-p", "--no-color", "--text"], cwd=TREE, capture_output=True, check=True
    )
    found = [line for line in log.stdout.split(b"\n") if line[:1] in b"+-" and SECRET.search(line)]
    assert not found


@pytest.mark.slow
def test_no_secret_is_in_a_built_release(tmp_path: Path) -> None:
    """Of the release that was built last on this computer: no key, no password line, no key of an SSH server."""
    built = sorted((TREE / "build/release").glob("rospider-os-*.squashfs"), key=lambda file: file.stat().st_mtime)
    if not built:
        pytest.skip("no release was built here: deploy/build-release")
    folder = tmp_path / "release"
    subprocess.run(["unsquashfs", "-q", "-n", "-no-xattrs", "-d", folder, built[-1]], check=True, capture_output=True)
    own = [folder / "etc", folder / "opt/rospider", folder / "root", folder / "home", folder / "run", folder / "var"]
    found = [
        file for place in own for file in place.rglob("*")
        if file.is_file() and not file.is_symlink() and (
            file.name.startswith(("ssh_host_", "id_ed25519", "id_rsa", ".netrc", ".git-credentials"))
            or (file.suffix not in (".so", ".pyc") and SECRET.search(file.read_bytes()))
        )
    ]  # fmt: skip
    assert not found
    shadow = (folder / "etc/shadow").read_text() if (folder / "etc/shadow").exists() else ""
    assert not re.search(r"^[^:]+:\$", shadow, re.M)  # no account has a password


def test_no_secret_in_logs_and_recordings(computer: Computer) -> None:
    """Q31, after a use of everything that knows one: password, session, program key, and a guess."""
    computer.set_up()
    computer.board()
    computer.once("rospider-settings.service")
    units = [GUARD, "rospider-motion.service", "rospider-recorder.service", WEB]
    for unit in units:
        computer.start(unit)
    headers = computer.sign_in()
    secrets = [PASSWORD, "nearly the right password", headers["Cookie"].partition("=")[2], "another long password"]
    with computer.http(**headers) as page:
        secrets.append(page.post("/api/v1/application-keys", json={"name": "Laptop"}).json()["key"])
        page.post("/api/v1/login", json={"password": secrets[1], "name": "Desktop"})
        body = {"current": PASSWORD, "new": secrets[3]}
        assert page.post("/api/v1/password", json=body).status_code == 204
        log = page.get("/api/v1/logs").text + page.get("/api/v1/logs/lines?lines=500").text
    with computer.http(Authorization=f"Bearer {secrets[-1]}") as program:
        assert program.post("/api/v1/stop", json={"reason": "to be recorded"}).status_code == 204
    until(lambda: (computer.var / "web/stops.json").exists())

    def written() -> int:
        return sum(file.stat().st_size for file in (computer.var / "recordings").rglob("*.mcap"))

    for _ in range(2):  # the recorder writes once a second: what the second time holds came after the stop
        before = written()
        until(lambda before=before: written() > before)
    secrets.append((computer.secrets / "password").read_text().strip().rpartition("$")[2])
    os.kill(computer.inside("rospider-recorder.service"), signal.SIGTERM)
    computer.started["rospider-recorder.service"].wait(HANG)
    recorded: list[bytes] = []
    for file in (computer.var / "recordings").rglob("*.mcap"):
        with file.open("rb") as stream:
            recorded += [message.data for _, _, message in make_reader(stream).iter_messages()]
    assert any(b"to be recorded" in data for data in recorded), computer.log("rospider-recorder.service")
    shown = [*recorded, log.encode(), *(computer.log(unit).encode() for unit in units)]
    shown += [
        file.read_bytes() for place in (computer.run, computer.var) for file in place.rglob("*") if file.is_file()
    ]
    for secret in secrets:
        assert not any(secret.encode() in text for text in shown), secret
    for file in computer.secrets.iterdir():
        assert not stat.S_IMODE(file.stat().st_mode) & 0o077 or file.name == "password", file


async def test_a_video_is_kept_by_the_recorder_and_read_by_the_web_program(computer: Computer) -> None:
    """Each in the rooms of its unit: who writes, who only reads, and where the program that makes videos lies."""
    computer.set_up()
    computer.board()
    computer.once("rospider-settings.service")
    out = io.BytesIO()
    Image.new("RGB", (64, 48), (30, 90, 160)).save(out, "JPEG", subsampling="4:2:0")
    part = Part.model_validate({"kind": "color", "as": "jpeg", "bytes": out.tell(), "width": 64, "height": 48})

    def render(item: bytes, _kind: str, _form: str) -> tuple[Part, bytes]:
        return part, item

    camera = SensorServer[bytes](computer.run / "sensors/camera/camera.sock", "camera", {"color": ("jpeg",)}, render)
    await camera.start()

    async def look() -> None:
        while True:
            camera.publish(out.getvalue(), clock.now())
            await asyncio.sleep(0.1)

    def use() -> None:
        for unit in (GUARD, "rospider-recorder.service", WEB):
            computer.start(unit)
        with computer.http(**computer.sign_in()) as page:
            until(lambda: page.get("/api/v1/media").status_code == 200)
            answer = page.post("/api/v1/video", json={"seconds": 2})
            assert answer.status_code == 200, answer.text + computer.log("rospider-recorder.service")
            until(lambda: "video" not in page.get("/api/v1/video").json())
            [video] = page.get("/api/v1/media").json()["files"]
            assert video["seconds"] > 1
            assert len(page.get(f"/api/v1/media/{video['name']}").content) == video["bytes"]
            assert page.delete(f"/api/v1/media/{video['name']}").status_code == 204
            assert page.get("/api/v1/media").json()["files"] == []

    looking = asyncio.create_task(look())
    try:
        await asyncio.to_thread(use)
    finally:
        looking.cancel()
        await camera.close()


# ---------------------------------------------------------------- servos without power (Q10)


@pytest.mark.slow
def test_twenty_starts_on_usb_power_alone(computer: Computer) -> None:
    computer.set_up()
    computer.board().fault("supply-off")
    computer.once("rospider-settings.service")
    computer.start(WEB)
    for number in range(20):
        computer.start(GUARD)
        state = _supply_off(computer)
        codes = [str(warning["code"]) for warning in state["warnings"]]
        assert "supply_off" in codes and not any(code.startswith("battery") for code in codes), (number, codes)
        computer.end(GUARD)


def _supply_off(computer: Computer) -> dict[str, Any]:
    """The first state that says so, within 90 of its rounds, which are 3 s."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(HANG)
        sock.connect(str(computer.run / "guard/watch.sock"))
        sock.sendall(b'{"t":"hello","v":1}\n')
        with sock.makefile("rb") as lines:
            begin = json.loads(lines.readline())["round"]
            while True:
                state: dict[str, Any] = json.loads(lines.readline())
                if state["t"] == "state" and state["supply"] == "off":
                    return state
                assert state["t"] != "state" or state["round"] - begin < 90, state
