"""Releases on the card: starting, trying, going back, power cuts; and the update service in front of them.

Not tested here: that systemd really switches the computer off.
"""

import contextlib
import hashlib
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
from collections.abc import Callable, Iterator
from functools import partial
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from tests.host.conftest import STAND_IN, Computer

from hexodus.wire.messages import Refusal, parse
from patience import HANG
from rospider_host import HOST, origin, releases, trial, update
from rospider_host.__main__ import main as command
from rospider_host.releases import UNITS, Failed, Notes, Releases
from rospider_os.messages.update import UpdateResult, UpdateStatus
from rospider_os.paths import TREE

EXAMPLES: list[dict[str, Any]] = json.loads((TREE / "contracts/examples/update.sock.in.json").read_text())["examples"]


def sign(listed: Path, *fields: str) -> None:
    subprocess.run([STAND_IN, "sign", listed, *fields], check=True)


def make_release(folder: Path, version: str, **other: object) -> Path:
    """A release as GitHub leaves it, but a tar file inside. Returns the list; its signature lies beside it."""
    folder.mkdir(exist_ok=True)
    file = folder / f"rospider-os-{version}-test-board.squashfs"
    with tarfile.open(file, "w") as tar:
        for unit in ("rospider.target", "rospider-guard.service", "rospider-mcp@.service", "strange.service"):
            info = tarfile.TarInfo(f"{UNITS}/{unit}")
            info.size = len(version)
            tar.addfile(info, BytesIO(version.encode()))
    data = file.read_bytes()
    found: dict[str, object] = {
        "name": "rospider-os",
        "version": version,
        "board": "test-board",
        "host": HOST,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "made": "2026-12-30",
        "notes": f"What is new in {version}",
        "repository": "apowers313/hexodus",
    }
    listed = folder / f"rospider-os-{version}.list"
    listed.write_text(json.dumps(found | other))
    sign(listed)
    return listed


def add(computer: Computer, *versions: str) -> Releases:
    """On the card: the last is the good release, the one before it the previous, and the good one runs."""
    found = Releases(computer.place)
    for version in versions:
        assert found.add(make_release(computer.root / "made", version)) == version
    found.note(Notes(good=versions[-1], previous=versions[-2] if len(versions) > 1 else ""))
    assert found.boot() == 0
    computer.calls_file.write_text("")
    return found


def linked(computer: Computer) -> dict[str, Path]:
    return {link.name: link for link in (computer.root / "run/systemd/system").glob("*")}


def start_again(computer: Computer, found: Releases) -> int:
    """The computer starts: what lay in memory is gone."""
    if computer.place.release.exists():
        computer.place.release.rename(computer.root / f"before-{len(list(computer.root.iterdir()))}")
    for file in (computer.place.host_run / "running", computer.place.run / "on-trial", *linked(computer).values()):
        file.unlink(missing_ok=True)
    return found.boot()


# ---------------------------------------------------------------- starting


def test_boot_links_the_units_of_the_release_and_starts_them(computer: Computer) -> None:
    found = Releases(computer.place)
    assert found.boot() == 0  # a new computer has none, and is healthy all the same
    assert not computer.calls()
    found.add(make_release(computer.root / "made", "1.2.0"))
    found.use("1.2.0")
    assert found.notes() == Notes(good="1.2.0")
    assert linked(computer).keys() == {"rospider.target", "rospider-guard.service", "rospider-mcp@.service"}
    assert linked(computer)["rospider-guard.service"].read_text() == "1.2.0"
    assert computer.calls()[-2:] == ["systemctl daemon-reload", "systemctl start --no-block rospider.target"]
    assert found.running() == "1.2.0"
    assert not found.on_trial()
    calls = computer.calls()
    assert found.boot() == 0  # again, by hand: nothing happens
    assert computer.calls() == calls


def test_stop_waits_for_every_program_and_takes_the_units_away(computer: Computer) -> None:
    found = add(computer, "1.2.0")
    found.stop()
    stop = next(call for call in computer.calls() if call.startswith("systemctl stop"))
    assert stop == "systemctl stop rospider.target rospider-guard.service rospider-mcp@*.service"
    assert not linked(computer)
    assert found.running() == ""


def test_a_damaged_good_release_leaves_the_previous_one(computer: Computer) -> None:
    found = add(computer, "1.1.0", "1.2.0")
    found.file("1.2.0").write_bytes(b"damaged")
    assert start_again(computer, found) == 0
    assert found.running() == "1.1.0"


def test_only_releases_that_cannot_be_started_are_a_fault(computer: Computer) -> None:
    found = add(computer, "1.2.0")
    found.file("1.2.0").write_bytes(b"damaged")
    assert start_again(computer, found) == 1


@pytest.mark.parametrize("left", [None, b"", bytes(12), b"\xff\xfe\x00"])
def test_the_newest_release_starts_when_nothing_says_which_is_good(computer: Computer, left: bytes | None) -> None:
    found = add(computer, "1.2.0", "1.10.0")
    (found.folder / "2.0.0.squashfs").write_bytes(b"without its list, so not complete")
    note = computer.place.host_var / "release"
    note.unlink() if left is None else note.write_bytes(left)
    assert start_again(computer, found) == 0
    assert (found.running(), found.notes()) == ("1.10.0", Notes(good="1.10.0", previous="1.2.0"))


def test_use_keeps_the_way_back_and_waits_for_its_turn(computer: Computer) -> None:
    found = add(computer, "1.1.0", "1.2.0")
    with pytest.raises(Failed, match="good one already"):
        found.use("1.2.0")
    assert found.notes() == Notes(good="1.2.0", previous="1.1.0")
    with found.working(), pytest.raises(Failed, match="at work"):
        found.use("1.1.0")
    found.use("1.1.0")
    assert found.running() == "1.1.0" and found.on_trial()
    found.add(make_release(computer.root / "made", "1.3.0"))
    with pytest.raises(Failed, match="on trial"):
        found.use("1.3.0")


# ---------------------------------------------------------------- the trial


def test_another_build_under_a_number_in_use_is_refused(computer: Computer) -> None:
    found = add(computer, "1.2.0", "1.2.1")
    other, before = computer.root / "other", {v: found.file(v).read_bytes() for v in ("1.2.0", "1.2.1")}
    for version in ("1.2.0", "1.2.1"):
        same = computer.root / f"made/rospider-os-{version}.list"
        assert found.add(same) == version  # the very same: nothing changes, so host/install may run again
        listed = make_release(other, version)
        file = other / f"rospider-os-{version}-test-board.squashfs"
        file.write_bytes(file.read_bytes() + bytes(512))
        about = json.loads(listed.read_text()) | {"size": file.stat().st_size}
        listed.write_text(json.dumps(about | {"sha256": hashlib.sha256(file.read_bytes()).hexdigest()}))
        sign(listed)
        with pytest.raises(Failed, match=f"Another build of {version} is in use on this robot"):
            found.add(listed)
        assert found.file(version).read_bytes() == before[version]
        if version == "1.2.0":
            found.note(Notes(good="1.2.1"))
            found.add(listed)  # nothing names it any more


def test_a_trial_that_passes_becomes_the_good_one(computer: Computer) -> None:
    found = add(computer, "1.1.0", "1.2.0")
    found.add(make_release(computer.root / "made", "1.3.0"))
    found.try_out("1.3.0")
    assert found.notes() == Notes(good="1.2.0", previous="1.1.0", tried="1.3.0")
    assert found.on_trial()
    assert found.running() == "1.3.0"
    assert computer.calls()[-1] == "systemctl start --no-block rospider-trial.service"
    found.accept()
    assert found.notes() == Notes(good="1.3.0", previous="1.2.0")
    assert not found.on_trial()
    kept = {f"{version}.{kind}" for version in ("1.2.0", "1.3.0") for kind in ("squashfs", "list", "origin")}
    assert {file.name for file in found.folder.iterdir()} == kept


def test_a_trial_starts_once(computer: Computer) -> None:
    """Power fails during the trial: the good release starts."""
    found = add(computer, "1.2.0")
    found.add(make_release(computer.root / "made", "1.3.0"))
    found.try_out("1.3.0")
    assert start_again(computer, found) == 0
    assert found.running() == "1.2.0"
    assert not found.on_trial()
    assert found.notes() == Notes(good="1.2.0")
    last = json.loads((computer.place.host_var / "last.json").read_text())
    assert (last["action"], last["ok"], last["version"], last["error"]) == ("install", False, "1.3.0", "trial_failed")
    assert "switched off or restarted" in last["message"]  # the release may be a good one


def test_a_trial_that_fails_goes_back(computer: Computer) -> None:
    found = add(computer, "1.2.0")
    found.add(make_release(computer.root / "made", "1.3.0"))
    found.try_out("1.3.0")
    found.give_up("The web program does not answer.")
    assert found.running() == "1.2.0"
    assert not found.on_trial()
    assert not found.file("1.3.0").exists()


def test_a_trial_that_cannot_be_started_goes_back(computer: Computer) -> None:
    found = add(computer, "1.2.0")
    found.add(make_release(computer.root / "made", "1.3.0"))
    found.file("1.3.0").write_bytes(b"damaged")
    found.try_out("1.3.0")
    assert found.running() == "1.2.0"


def test_a_trial_that_cannot_be_mounted_at_the_start_of_the_computer_has_failed(computer: Computer) -> None:
    """Power fails between noting the trial and starting it, and the file is damaged."""
    found = add(computer, "1.2.0")
    found.add(make_release(computer.root / "made", "1.3.0"))
    found.note(Notes(good="1.2.0", trial="1.3.0"))
    found.file("1.3.0").write_bytes(b"damaged")
    assert start_again(computer, found) == 0
    assert (found.running(), found.on_trial(), found.notes()) == ("1.2.0", False, Notes(good="1.2.0"))
    last = status(computer).last
    assert last
    assert (last.action, last.ok, last.version, last.error) == ("install", False, "1.3.0", "trial_failed")


class PowerCut(BaseException):
    pass


@pytest.mark.parametrize("ending", ["accept", "give_up"])
def test_a_power_cut_at_each_step_of_an_update_leaves_a_release_that_starts(computer: Computer, ending: str) -> None:
    """Before the check has passed that is the old one, or the new one on trial. Never the new one for good."""
    found = Releases(computer.place)
    inner: dict[str, Callable[..., Any]] = {name: getattr(releases, name) for name in ("write", "remove", "run")}
    number = 0
    while True:
        found.note(Notes(good="1.2.0"))
        found.add(make_release(computer.root / "made", "1.2.0"))
        assert start_again(computer, found) == 0
        found.add(make_release(computer.root / "made", "1.3.0"))
        passed, left = False, [number]

        def step(name: str, left: list[int], *arguments: Any, **more: Any) -> Any:
            if not left[0]:
                raise PowerCut
            left[0] -= 1
            return inner[name](*arguments, **more)

        with pytest.MonkeyPatch.context() as patch:
            for name in inner:
                patch.setattr(releases, name, partial(step, name, left))
            try:
                found.try_out("1.3.0")
                if ending == "accept":
                    passed = True
                    found.accept()
                else:
                    found.give_up("why")
            except PowerCut:
                pass
            else:
                break
        assert start_again(computer, found) == 0, f"step {number}"
        if found.running() == "1.3.0":
            assert found.on_trial() or passed, f"step {number}"
        else:
            assert not found.on_trial(), f"step {number}"
        assert found.notes().good == "1.2.0" or passed, f"step {number}"
        number += 1
    assert number > 10


# ---------------------------------------------------------------- the judge


def guard_says(computer: Computer, version: str, **state: object) -> None:
    examples = json.loads((TREE / "contracts/examples/service.sock.out.json").read_text())["examples"]
    messages: dict[str, dict[str, Any]] = {}
    for example in examples:
        if message := example.get("message"):
            messages.setdefault(message["t"], message)
    hello = messages["hello"] | {"release": version}
    now = messages["state"] | {"measured": [0.1, 0.2], **state}
    computer.serve(computer.place.run / "guard/watch.sock", lambda _: [hello, now])


def web_answers(computer: Computer, status: str) -> None:
    path = computer.place.run / "web/api.sock"
    path.unlink(missing_ok=True)
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(path))
    listener.listen()
    computer.listeners.append(listener)

    def accept() -> None:
        while True:
            try:
                sock, _ = listener.accept()
            except OSError:
                return
            with sock:
                sock.recv(1000)
                sock.sendall(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\n\r\n".encode())

    threading.Thread(target=accept, daemon=True).start()


def lidar(computer: Computer, works: bool) -> None:
    sensor = {"name": "scan", "kinds": ["scan"], "socket": "lidar.sock"}
    (computer.place.run / "settings/robot.json").write_text(json.dumps({"sensor": [sensor]}))
    answer = {"number": 5, "now": 1.0, "taken": 1.0} if works else {"now": 1.0, "error": "sensor_missing"}
    computer.serve(computer.place.run / "sensors/lidar/lidar.sock", lambda _: [answer])


def test_the_check_of_a_trial(computer: Computer) -> None:
    place = computer.place
    assert "safety program does not answer" in trial.check(place, "1.3.0", [])
    guard_says(computer, "1.2.0")
    assert "release 1.2.0" in trial.check(place, "1.3.0", [])
    guard_says(computer, "1.3.0", supply="on", measured=[0.1, None])
    assert "Not every joint" in trial.check(place, "1.3.0", ["joints"])
    assert "web program" in trial.check(place, "1.3.0", [])  # they did not answer before either
    guard_says(computer, "1.3.0", supply="off", measured=[None, None])
    assert "web program" in trial.check(place, "1.3.0", [])
    web_answers(computer, "500 Internal Server Error")
    assert "web program" in trial.check(place, "1.3.0", [])
    web_answers(computer, "401 Unauthorized")
    assert trial.check(place, "1.3.0", []) == ""
    lidar(computer, works=True)
    trial.remember_sensors(place)
    assert json.loads((place.host_var / "sensors.json").read_text()) == {"present": ["scan", "joints"]}
    guard_says(computer, "1.3.0", supply="not_known", measured=[None, None])  # a board without power
    trial.remember_sensors(place)
    assert json.loads((place.host_var / "sensors.json").read_text()) == {"present": ["scan"]}
    assert trial.check(place, "1.3.0", ["scan"]) == ""
    lidar(computer, works=False)
    assert "scan" in trial.check(place, "1.3.0", ["scan"])


def test_a_new_system_is_healthy_only_with_robot_programs_that_answer(computer: Computer) -> None:
    """Units that crash and start again for ever never count as failed for systemd."""
    assert trial.healthy(computer.place) == ""  # a system without a release: SSH is all it has
    found = add(computer, "1.2.0")
    assert "safety program" in trial.healthy(computer.place)
    guard_says(computer, "1.2.0", supply="off", measured=[None, None])
    assert "web program" in trial.healthy(computer.place)
    web_answers(computer, "401 Unauthorized")
    assert trial.healthy(computer.place) == ""
    found.stop()
    assert "No release runs" in trial.healthy(computer.place)


def test_a_program_that_sends_a_byte_now_and_then_holds_nobody_up(tmp_path: Path) -> None:
    ours, theirs = tmp_path / "drip.sock", threading.Event()
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(ours))
        listener.listen()

        def drip() -> None:
            sock = listener.accept()[0]
            with sock, contextlib.suppress(OSError):
                for _ in range(2000):  # without a limit the end of the connection would be the answer
                    if theirs.wait(0.05):
                        break
                    sock.sendall(b" ")

        thread = threading.Thread(target=drip, daemon=True)
        thread.start()
        with trial.Line(ours, 0.4) as line, pytest.raises(TimeoutError):
            line.read()
        theirs.set()
        thread.join()


@pytest.fixture
def quick_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """For the judge his own pauses take time, and are over at once, and each look at the clock takes a little."""
    now = [0.0]

    def goes_on(seconds: float) -> None:
        now[0] += seconds

    def monotonic() -> float:
        goes_on(0.001)
        return now[0]

    monkeypatch.setattr(trial, "time", SimpleNamespace(monotonic=monotonic, sleep=goes_on))


@pytest.mark.usefixtures("quick_time")
@pytest.mark.parametrize("well", [True, False])
def test_the_judge(computer: Computer, well: bool) -> None:
    found = add(computer, "1.2.0")
    assert trial.main(computer.place) == 0  # nothing to judge
    found.add(make_release(computer.root / "made", "1.3.0"))
    found.try_out("1.3.0")
    guard_says(computer, "1.3.0" if well else "1.2.0")
    web_answers(computer, "200 OK")
    assert trial.main(computer.place) == 0
    assert found.notes().good == found.running() == ("1.3.0" if well else "1.2.0")


BROKEN: list[tuple[str, dict[str, Any], object]] = [
    ("a state without the angles", {"t": "state", "supply": "on"}, None),
    ("a state of another shape", {"t": "state", "supply": "on", "measured": 7}, None),
    ("a hello without a state", {"t": "hello", "release": 3}, None),
    ("a sensor without a socket", {}, [{"name": "scan"}]),
    ("sensors that are no list", {}, 7),
    ("a sensor that is no table", {}, ["scan"]),
]


@pytest.mark.parametrize(("name", "state", "described"), BROKEN, ids=[name for name, _, _ in BROKEN])
def test_whatever_a_release_on_trial_answers_the_good_one_comes_back(
    computer: Computer, monkeypatch: pytest.MonkeyPatch, name: str, state: dict[str, Any], described: object
) -> None:
    for constant, value in {"WITHIN": 0.3, "STEADY": 0.1, "EVERY": 0.02}.items():
        monkeypatch.setattr(trial, constant, value)
    found = add(computer, "1.2.0")
    found.add(make_release(computer.root / "made", "1.3.0"))
    found.try_out("1.3.0")
    guard_says(computer, "1.3.0")
    if state:
        computer.serve(computer.place.run / "guard/watch.sock", lambda _: [{"t": "hello", "release": "1.3.0"}, state])
    web_answers(computer, "200 OK")
    (computer.place.host_var / "sensors.json").write_text('{"present": ["scan"]}')
    (computer.place.run / "settings/robot.json").write_text(json.dumps({"sensor": described}))
    assert trial.main(computer.place) == 0, name
    assert (found.running(), found.notes(), found.on_trial()) == ("1.2.0", Notes(good="1.2.0"), False)


def test_a_judge_that_was_killed_leaves_nothing_half_done(computer: Computer) -> None:
    """systemd then runs `end-trial`; see also the unit files in test_install.py."""
    found = add(computer, "1.2.0")
    found.add(make_release(computer.root / "made", "1.3.0"))
    found.try_out("1.3.0")
    assert command(["end-trial"], computer.place) == 0  # killed before the verdict
    assert (found.running(), found.notes(), found.on_trial()) == ("1.2.0", Notes(good="1.2.0"), False)

    found.stop()  # killed while going back
    assert command(["end-trial"], computer.place) == 0
    assert found.running() == "1.2.0"

    (computer.place.run / "on-trial").touch()  # killed right after the verdict "good"
    assert command(["end-trial"], computer.place) == 0
    assert (found.running(), found.on_trial()) == ("1.2.0", False)
    calls = computer.calls()
    assert command(["end-trial"], computer.place) == 0
    assert computer.calls() == calls


# ---------------------------------------------------------------- the update service


@pytest.mark.parametrize("example", EXAMPLES, ids=[e["name"] for e in EXAMPLES])
def test_requests_are_understood_as_the_contract_says(example: dict[str, Any]) -> None:
    line = example.get("text") or json.dumps(example["message"])
    if example.get("error"):
        with pytest.raises(Failed, match=example["error"]):
            update.understand(line.encode())
        with pytest.raises(Refusal):
            parse("update.sock.in", line.encode())
    else:
        assert update.understand(line.encode()) == example["message"]


def ask(computer: Computer, request: object, *, raw: bytes | None = None) -> UpdateStatus | UpdateResult:
    """As the web program does, and with the web program's own reader. Returns when the work has ended."""
    ours, theirs = socket.socketpair()
    with ours, theirs:
        ours.sendall(raw if raw is not None else json.dumps(request).encode() + b"\n")
        ours.shutdown(socket.SHUT_WR)
        update.Service(computer.place, theirs).serve()
        theirs.close()
        with ours.makefile("rb") as lines:
            answer = parse("update.sock.out", lines.readline())
    assert isinstance(answer, UpdateStatus | UpdateResult)
    return answer


def result(computer: Computer, request: object, *, raw: bytes | None = None) -> UpdateResult:
    found = ask(computer, request, raw=raw)
    assert isinstance(found, UpdateResult)
    return found


def status(computer: Computer) -> UpdateStatus:
    found = ask(computer, {"t": "status"})
    assert isinstance(found, UpdateStatus)
    return found


def guard_locks(computer: Computer, error: str = "") -> list[dict[str, Any]]:
    heard: list[dict[str, Any]] = []

    def answer(message: dict[str, Any]) -> list[dict[str, Any]]:
        heard.append(message)
        if message["t"] == "hello":
            return [{"t": "hello", "now": 1.0}, {"t": "round", "now": 1.0, "round": 3}]
        return [{"t": "result", "now": 1.0, "id": 1, "ok": not error, **({"error": error} if error else {})}]

    computer.serve(computer.place.run / "guard/service.sock", answer)
    return heard


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def free_server(folder: Path) -> http.server.ThreadingHTTPServer:
    for port in range(9000, 10000):
        try:
            return http.server.ThreadingHTTPServer(("127.0.0.1", port), partial(Quiet, directory=str(folder)))
        except OSError:
            continue
    raise AssertionError("no port from 9000 to 9999 is free")


@pytest.fixture
def shop(computer: Computer, tmp_path: Path) -> Iterator[Callable[..., None]]:
    """The project's release page, on this computer. The releases are signed for the stand-in of gh."""
    root = tmp_path / "shop"
    root.mkdir()
    server = free_server(root)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (computer.place.host_etc / "release-page").write_text(f"http://127.0.0.1:{server.server_port}\n")

    def offer(version: str, signed: tuple[str, ...] | None = (), **other: object) -> None:
        """`signed`: fields of the signature that differ from the right ones. None: there is no signature."""
        folder = root / f"download/v{version}"
        folder.parent.mkdir(exist_ok=True)
        made = folder / "rospider-os-test-board.list"
        make_release(folder, version, **other).rename(made)
        if signed is not None:
            sign(made, *signed)
        shutil.rmtree(root / "latest", ignore_errors=True)
        shutil.copytree(folder, root / "latest/download")

    yield offer
    server.shutdown()
    server.server_close()


def test_status_is_what_the_web_program_reads(computer: Computer) -> None:
    add(computer, "1.1.0", "1.2.0")
    now = status(computer)
    assert (now.running, now.good, now.previous, now.host, now.trial) == ("1.2.0", "1.2.0", "1.1.0", HOST, None)


@pytest.mark.parametrize("raw", [b"status\n", b"", b'{"t":"status"}', b'{"t":"status"' + b" " * 300 + b"}\n", b"[]\n"])
def test_anything_else_is_refused(computer: Computer, raw: bytes) -> None:
    assert result(computer, None, raw=raw).error == "bad_message"


def test_check_and_install(computer: Computer, shop: Callable[..., None]) -> None:
    found = add(computer, "1.2.0")
    shop("1.3.0")
    assert ask(computer, {"t": "check"}).ok
    newest = status(computer).newest
    assert newest
    assert (newest.version, newest.host, newest.notes) == ("1.3.0", HOST, "What is new in 1.3.0")

    heard = guard_locks(computer)
    assert ask(computer, {"t": "install", "version": "1.3.0"}).ok
    assert [message["t"] for message in heard] == ["hello", "lock"]
    now = status(computer)
    assert (now.running, now.good, now.trial, now.doing, now.step) == ("1.3.0", "1.2.0", "1.3.0", "install", "on_trial")
    assert not list(computer.place.fetched.iterdir())
    checked = next(call for call in computer.calls() if call.startswith("systemd-run"))
    assert "User=rospider-settings" in checked
    assert checked.endswith("-m rospider_os.settings check")
    assert result(computer, {"t": "restart"}).error == "busy"
    found.accept()
    now = status(computer)
    assert (now.good, now.previous, now.trial, now.doing) == ("1.3.0", "1.2.0", None, None)
    assert now.last
    assert (now.last.action, now.last.ok, now.last.version) == ("install", True, "1.3.0")


REFUSED: list[tuple[str, dict[str, Any], str]] = [
    ("not signed", {"signed": None}, "bad_signature"),
    ("built on a branch", {"signed": ("sourceRepositoryRef=refs/heads/main",)}, "bad_signature"),
    ("signed for another version", {"signed": ("sourceRepositoryRef=refs/tags/v1.2.9",)}, "bad_signature"),
    ("built on somebody's own computer", {"signed": ("runnerEnvironment=self-hosted",)}, "bad_signature"),
    ("a false owner", {"repository": "somebody/hexodus"}, "bad_signature"),
    ("no owner", {"repository": "--owner"}, "bad_signature"),
    ("for another board", {"board": "other"}, "bad_signature"),
    ("another project", {"name": "other"}, "bad_signature"),
    ("needs a newer host", {"host": HOST + 1}, "needs_host"),
    ("larger than the card", {"size": 10**15}, "no_space"),
    ("a list that is no list", {"sha256": "../../etc"}, "bad_signature"),
]


@pytest.mark.parametrize(("name", "other", "code"), REFUSED, ids=[name for name, _, _ in REFUSED])
def test_a_wrong_release_is_refused_at_once(
    computer: Computer, shop: Callable[..., None], name: str, other: dict[str, Any], code: str
) -> None:
    add(computer, "1.2.0")
    guard_locks(computer)
    shop("1.3.0", **other)
    assert result(computer, {"t": "install", "version": "1.3.0"}).error == code, name
    assert not any(call.startswith("systemctl") for call in computer.calls())


def test_another_signed_release_in_the_place_of_the_one_asked_for(
    computer: Computer, shop: Callable[..., None], tmp_path: Path
) -> None:
    add(computer, "1.2.0")
    guard_locks(computer)
    shop("1.1.0")
    (tmp_path / "shop/download/v1.1.0").rename(tmp_path / "shop/download/v1.3.0")
    assert result(computer, {"t": "install", "version": "1.3.0"}).error == "bad_signature"


def test_a_file_that_does_not_match_its_list_is_not_installed(computer: Computer, shop: Callable[..., None]) -> None:
    found = add(computer, "1.2.0")
    guard_locks(computer)
    shop("1.3.0", sha256="0" * 64)
    assert ask(computer, {"t": "install", "version": "1.3.0"}).ok
    last = status(computer).last
    assert last
    assert last.error == "bad_signature"
    assert found.running() == "1.2.0"
    assert not found.file("1.3.0").exists()
    assert not any(call.startswith("systemctl") for call in computer.calls())


def test_settings_that_the_new_release_would_refuse(computer: Computer, shop: Callable[..., None]) -> None:
    found = add(computer, "1.1.0", "1.2.0")
    guard_locks(computer)
    shop("1.3.0")
    (computer.root / "calls.mistake").write_text("robot.toml, line 9: recorder.size is not a known name\n")
    assert ask(computer, {"t": "install", "version": "1.3.0"}).ok
    last = status(computer).last
    assert last
    assert last.error == "settings_refused"
    assert "line 9" in (last.message or "")
    back = result(computer, {"t": "go_back"})
    assert back.error == "settings_refused"
    assert "line 9" in (back.message or "")
    assert found.running() == "1.2.0"


@pytest.mark.parametrize(
    "asked", [{"t": "install", "version": "1.3.0"}, {"t": "go_back"}, {"t": "restart"}, {"t": "power_off"}]
)
def test_nothing_happens_without_the_guards_yes(
    computer: Computer, shop: Callable[..., None], asked: dict[str, str]
) -> None:
    add(computer, "1.1.0", "1.2.0")
    shop("1.3.0")
    assert result(computer, asked).error == "guard_silent"
    guard_locks(computer, "motors_on")
    assert result(computer, asked).error == "motors_on"
    assert not any(call.startswith("systemctl") for call in computer.calls())


def test_a_fork_that_github_has_signed_is_refused_and_named(computer: Computer, shop: Callable[..., None]) -> None:
    add(computer, "1.2.0")
    guard_locks(computer)
    fork = ("sourceRepositoryURI=https://github.com/somebody/hexodus", "sourceRepositoryIdentifier=77")
    for signed, name in ((fork, "somebody/hexodus"), (fork[1:], "apowers313/hexodus")):  # or one made anew: our name
        shop("1.3.0", signed=signed, repository=name)
        refused = result(computer, {"t": "install", "version": "1.3.0"})
        assert refused.error == "bad_signature"
        assert refused.message == f"Signed by GitHub, but built from {name}, which is not this project."
        assert ask(computer, {"t": "check"}).ok
        now = status(computer)
        assert now.last and now.last.message == refused.message and not now.newest


def test_status_tells_who_built_what_runs_and_what_is_offered(computer: Computer, shop: Callable[..., None]) -> None:
    found = add(computer, "1.1.0", "1.2.0")
    shop("1.3.0")
    assert ask(computer, {"t": "check"}).ok
    now = status(computer)
    assert now.origin and now.previous_origin and now.newest and now.newest.origin == now.origin == now.previous_origin
    assert now.origin.model_dump() == {
        "signed": True,
        "repository": "apowers313/hexodus",
        "commit": "5f7a98c0" * 5,
        "run": "https://github.com/apowers313/hexodus/actions/runs/49898843460/attempts/1",
        "time": "2027-01-14T09:12:00Z",
    }
    (found.folder / "1.2.0.origin").unlink()  # it came here before this was recorded
    assert status(computer).origin is None
    signed = json.dumps({"signed": True, "sha256": "0" * 64})  # of another file
    (found.folder / "1.2.0.origin").write_text(signed)
    assert status(computer).origin is None


def add_own(computer: Computer, version: str, by: str = "owner@laptop, over SSH") -> str:
    listed = make_release(computer.root / "own", version, notes="my own")
    return Releases(computer.place).add(listed, by)


def test_an_own_build_needs_the_explicit_word_and_gets_a_name_of_its_own(
    computer: Computer, capsys: pytest.CaptureFixture[str]
) -> None:
    listed = make_release(computer.root / "own", "1.3.0")
    signature = listed.with_name(listed.name + ".sigstore.json")
    signature.rename(computer.root / "kept")
    with pytest.raises(Failed, match="not signed"):
        command(["add", str(listed)], computer.place)
    signature.write_text((computer.root / "kept").read_text().replace("1518876204", "77"))
    with pytest.raises(Failed, match="not this project"):
        command(["add", str(listed)], computer.place)
    assert not list(computer.place.host_var.glob("releases/*"))
    assert command(["add", "--signed", str(listed)], computer.place) == 2

    assert command(["add", "--unsigned", "--by", "owner@laptop, over SSH", str(listed)], computer.place) == 0
    name = f"1.3.0-own.{json.loads(listed.read_text())['sha256'][:8]}"
    assert f"Release {name} is on this computer" in capsys.readouterr().out
    assert command(["use", name], computer.place) == 0
    now = status(computer)
    assert now.running == now.good == name
    assert now.origin and (now.origin.signed, now.origin.by) == (False, "owner@laptop, over SSH")
    assert Releases(computer.place).highest() == ""
    capsys.readouterr()
    assert command(["status"], computer.place) == 0
    said = capsys.readouterr().out
    assert f"{name}, not signed\n" in said and "owner@laptop, over SSH" in said
    guard_says(computer, "1.3.0")  # the programs do not know that nobody signed them
    web_answers(computer, "200 OK")
    assert trial.check(computer.place, name, []) == ""
    with pytest.raises(Failed, match="plain letters"):
        add_own(computer, "1.3.0", by="a\nb")


def test_an_own_build_then_the_signed_one_and_back(computer: Computer, shop: Callable[..., None]) -> None:
    found = add(computer, "1.2.0")
    guard_locks(computer)
    own = add_own(computer, "1.3.0")
    found.use(own)
    found.accept()
    assert (found.notes(), found.highest()) == (Notes(good=own, previous="1.2.0"), "1.2.0")
    shop("1.3.0")
    install = {"t": "install", "version": "1.3.0"}
    assert ask(computer, install).ok  # the same number, and signed
    found.accept()
    assert (found.notes(), found.highest()) == (Notes(good="1.3.0", previous=own), "1.3.0")
    assert result(computer, install).error == "not_newer"  # it runs
    assert ask(computer, {"t": "go_back"}).ok
    found.accept()
    assert (found.notes(), found.highest()) == (Notes(good=own), "1.3.0")
    assert ask(computer, install).ok
    assert found.running() == "1.3.0"


def test_an_own_build_makes_way_for_the_signed_one_of_before(computer: Computer, shop: Callable[..., None]) -> None:
    """An update to the previous release is no going back: the way back to the own build stays."""
    found = add(computer, "1.3.0")
    guard_locks(computer)
    shop("1.3.0")
    own = add_own(computer, "1.3.0")
    found.use(own)
    found.accept()
    before = found.notes()
    assert before == Notes(good=own, previous="1.3.0")
    for passes in (False, True):
        assert ask(computer, {"t": "install", "version": "1.3.0"}).ok
        now = status(computer)
        assert (now.doing, now.trial, now.previous) == ("install", "1.3.0", "1.3.0")
        found.accept() if passes else found.give_up("why")
        assert found.notes() == (Notes(good="1.3.0", previous=own) if passes else before)
        now = status(computer)
        assert now.last and (now.last.action, now.last.ok) == ("install", passes)
    assert ask(computer, {"t": "go_back"}).ok
    assert status(computer).doing == "go_back"


def test_a_release_from_before_origins_were_recorded_is_a_limit_too(
    computer: Computer, shop: Callable[..., None]
) -> None:
    found = add(computer, "1.2.0")
    guard_locks(computer)
    (found.folder / "1.2.0.origin").unlink()
    for version in ("1.1.0", "1.3.0"):
        shop(version)
    assert found.highest() == "1.2.0"
    assert result(computer, {"t": "install", "version": "1.1.0"}).error == "not_newer"
    assert ask(computer, {"t": "install", "version": "1.3.0"}).ok
    (computer.place.host_var / "release").unlink()
    found.file("1.3.0").unlink()
    assert start_again(computer, found) == 0
    assert (found.running(), found.highest()) == ("1.2.0", "1.2.0")


def make_system(computer: Computer, **other: object) -> Path:
    """A packed system as GitHub leaves it. Returns its list; its signature lies beside it."""
    folder = computer.root / "system"
    folder.mkdir(exist_ok=True)
    (folder / "hexodus-system-1.3.0-test-board.squashfs").write_bytes(b"system")
    found = {"name": "hexodus-system", "version": "1.3.0", "board": "test-board", "host": HOST + 1, "size": 6}
    found |= {"sha256": hashlib.sha256(b"system").hexdigest(), "made": "2027-01-14", "repository": "apowers313/hexodus"}
    listed = folder / "hexodus-system-test-board.list"
    listed.write_text(json.dumps(found | other))
    sign(listed)
    return listed


def test_a_packed_system_is_checked_like_a_release_and_told_where_it_is_from(
    computer: Computer, capsys: pytest.CaptureFixture[str]
) -> None:
    listed = make_system(computer)
    packed = listed.with_name("hexodus-system-1.3.0-test-board.squashfs")

    def checked(*words: str) -> tuple[str, dict[str, Any]]:
        assert command(["check-system", *words, str(listed)], computer.place) == 0
        file, about = capsys.readouterr().out.splitlines()
        return file, json.loads(about)

    file, about = checked()  # whatever host it brings: it brings it along
    assert file == str(packed) and about["version"] == "1.3.0" and about["origin"]["signed"]
    add(computer, "1.2.0")
    assert status(computer).system is None  # from the card: nobody checked it
    (computer.place.host_etc / "system.json").write_text(json.dumps(about))
    now = status(computer).system
    assert now and now.version == "1.3.0" and now.origin and now.origin.repository == "apowers313/hexodus"
    capsys.readouterr()
    assert command(["status"], computer.place) == 0
    assert re.search(r"^System +1\.3\.0, signed$", capsys.readouterr().out, re.M)

    packed.write_bytes(b"sYstem")
    with pytest.raises(Failed, match="does not match"):
        checked()
    packed.write_bytes(b"system")
    listed.with_name(listed.name + ".sigstore.json").unlink()
    with pytest.raises(Failed, match="not signed"):
        checked()
    _, about = checked("--unsigned")
    assert about["version"] == f"1.3.0-own.{hashlib.sha256(b'system').hexdigest()[:8]}"
    assert not about["origin"]["signed"]
    (computer.place.host_etc / "system.json").write_text(json.dumps({"origin": {"signed": False, "by": "somebody"}}))
    assert status(computer).system  # made from a folder: it has no number


def test_a_signed_list_counts_only_for_what_it_is(computer: Computer) -> None:
    """One workflow signs releases and systems."""
    with pytest.raises(Failed, match="damaged"):
        command(["add", str(make_system(computer))], computer.place)
    with pytest.raises(Failed, match="damaged"):
        command(["check-system", str(make_release(computer.root / "made", "1.3.0"))], computer.place)
    with pytest.raises(Failed, match="for other-board"):
        command(["check-system", str(make_system(computer, board="other-board"))], computer.place)


def test_after_going_back_nothing_older_than_the_highest_is_taken(
    computer: Computer, shop: Callable[..., None]
) -> None:
    found = add(computer, "1.2.0")
    guard_locks(computer)
    for version in ("1.2.5", "1.3.0"):
        shop(version)
    assert ask(computer, {"t": "install", "version": "1.3.0"}).ok
    found.accept()
    assert ask(computer, {"t": "go_back"}).ok
    found.accept()
    assert (found.running(), found.highest()) == ("1.2.0", "1.3.0")
    refused = result(computer, {"t": "install", "version": "1.2.5"})
    assert refused.error == "not_newer" and "1.3.0" in (refused.message or "")
    assert ask(computer, {"t": "install", "version": "1.3.0"}).ok
    found.give_up("why")
    assert found.highest() == "1.3.0"


def test_a_power_cut_never_leaves_an_old_file_with_the_origin_of_a_new_one(
    computer: Computer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An own build from before own builds had names of their own, which nothing uses, makes way for the signed one."""
    found = add(computer, "1.2.0")
    found.file("1.3.0").write_bytes(b"some own build")

    def cut(*_: object) -> None:
        raise PowerCut

    monkeypatch.setattr(releases, "write_json", cut)
    with pytest.raises(PowerCut):
        found.add(make_release(computer.root / "made", "1.3.0"))
    assert not found.file("1.3.0").exists()


def test_a_failed_trial_does_not_raise_the_limit(computer: Computer) -> None:
    found = add(computer, "1.2.0")
    found.add(make_release(computer.root / "made", "9.0.0"))
    found.try_out("9.0.0")
    found.give_up("why")
    assert found.highest() == "1.2.0"


def test_without_notes_the_highest_signed_release_is_the_limit(computer: Computer) -> None:
    """And of one number the signed release starts rather than an own build."""
    found = add(computer, "1.2.0", "1.3.0")
    own = add_own(computer, "1.3.0")
    (computer.place.host_var / "release").unlink()
    assert start_again(computer, found) == 0
    assert (found.running(), found.notes(), found.highest()) == ("1.3.0", Notes("1.3.0", own), "1.3.0")


ROOT: dict[str, Any] = json.loads((TREE / "host/files/usr/lib/rospider-host/trusted-root.jsonl").read_text())
NO_LOG: dict[str, Any] = {**ROOT, "tlogs": []}
OTHER: dict[str, Any] = {**ROOT, "certificateAuthorities": [{"uri": "fulcio.githubapp.com"}]}  # writes no public log


@pytest.mark.parametrize(
    ("roots", "kept"),
    [([OTHER, ROOT], True), ([OTHER], False), ([NO_LOG], False), (["x"], False), (None, False)],
)
def test_the_keys_of_sigstore_are_renewed_or_the_last_ones_stay(
    computer: Computer, shop: Callable[..., None], roots: list[object] | None, kept: bool
) -> None:
    add(computer, "1.2.0")
    shop("1.3.0")
    if roots is not None:
        (computer.place.lib / "roots").write_text("".join(json.dumps(root) + "\n" for root in roots))
    file = origin.renewed(computer.place)
    for before in (None, "last good"):
        if before:
            file.write_text(json.dumps({"tlogs": [before]}))
        assert ask(computer, {"t": "check"}).ok
        now = status(computer)
        assert now.newest and now.newest.version == "1.3.0"
        assert file.exists() == (kept or bool(before))
        if file.exists():
            assert json.loads(file.read_text()) == (ROOT if kept else {"tlogs": [before]})


def test_only_newer_releases_and_only_the_one_before(computer: Computer) -> None:
    add(computer, "1.2.0")
    for version in ("1.2.0", "1.1.9", "0.9.0"):
        assert result(computer, {"t": "install", "version": version}).error == "not_newer"
    assert result(computer, {"t": "go_back"}).error == "no_previous"


def test_go_back(computer: Computer) -> None:
    found = add(computer, "1.1.0", "1.2.0")
    guard_locks(computer)
    assert ask(computer, {"t": "go_back"}).ok
    now = status(computer)
    assert (now.running, now.good, now.doing) == ("1.1.0", "1.2.0", "go_back")
    found.accept()
    assert found.notes() == Notes(good="1.1.0")


def test_the_programs_start_again_on_request(computer: Computer) -> None:
    found = add(computer, "1.2.0")
    guard_locks(computer)
    assert ask(computer, {"t": "restart"}).ok
    assert found.running() == "1.2.0"
    done = [call.split()[1] for call in computer.calls() if call.startswith("systemctl")]
    assert done == ["stop", "daemon-reload", "start"]


@pytest.mark.parametrize("says", ["running", "degraded"])
def test_a_shutdown_that_never_begins_gives_the_lock_back_and_is_told(computer: Computer, says: str) -> None:
    add(computer, "1.2.0")
    guard_locks(computer)
    (computer.root / "tools/systemctl").write_text(f'#!/bin/sh\necho "systemctl $*" >> "$CALLS"\necho {says}\n')
    assert ask(computer, {"t": "power_off"}).ok  # returns when the service has ended, and its lock with it
    called = [call for call in computer.calls() if call.startswith("systemctl")]
    assert called == ["systemctl poweroff --no-block", "systemctl is-system-running"]
    last = status(computer).last
    assert last and (last.action, last.ok, last.message) == (
        "power_off",
        False,
        "The computer did not begin to shut down.",
    )


def test_a_shutdown_that_fails_is_told_afterward(computer: Computer, monkeypatch: pytest.MonkeyPatch) -> None:
    add(computer, "1.2.0")
    guard_locks(computer)

    def fails(*_: str) -> None:
        raise OSError("no systemd here")

    monkeypatch.setattr(update, "run", fails)
    assert ask(computer, {"t": "power_off"}).ok  # accepted, before it is tried
    last = status(computer).last
    assert last and (last.action, last.ok, last.message) == ("power_off", False, "no systemd here")


def test_no_internet(computer: Computer) -> None:
    add(computer, "1.2.0")
    guard_locks(computer)
    (computer.place.host_etc / "release-page").write_text("http://127.0.0.1:9\n")
    assert result(computer, {"t": "install", "version": "1.3.0"}).error == "no_internet"
    assert ask(computer, {"t": "check"}).ok
    last = status(computer).last
    assert last
    assert last.error == "no_internet"


def test_the_downloading_account_needs_no_way_into_the_folder_of_the_releases(
    computer: Computer, shop: Callable[..., None]
) -> None:
    """On a robot only the administrator may enter that one, and curl does not run as the administrator."""
    shop("1.3.0")
    with socket.socket() as unused:
        service = update.Service(computer.place, unused)
        with service._incoming() as folder:  # pyright: ignore[reportPrivateUsage]
            computer.place.host_var.chmod(0)
            try:
                what = "latest/download/rospider-os-test-board.list"
                assert service._fetch(what, folder, 65536).stat().st_size  # pyright: ignore[reportPrivateUsage]
            finally:
                computer.place.host_var.chmod(0o700)
            with pytest.raises(Failed) as failed:  # the card is the reason, not the internet
                service._fetch(what, f"{folder}/missing", 65536)  # pyright: ignore[reportPrivateUsage]
            assert failed.value.code == "internal"


def test_what_an_ended_download_left_is_removed_before_the_next(computer: Computer, shop: Callable[..., None]) -> None:
    add(computer, "1.2.0")
    shop("1.3.0")
    left = computer.place.fetched / "tmpabc"
    left.mkdir(parents=True)
    (left / "part").write_bytes(b"x" * 1000)
    assert ask(computer, {"t": "check"}).ok
    assert not list(computer.place.fetched.iterdir())


def test_the_connection_closes_with_the_answer_and_the_work_goes_on(computer: Computer) -> None:
    """Started as systemd does it: the connection is standard input."""
    add(computer, "1.2.0")
    program = f"""from pathlib import Path
from rospider_host.__main__ import main
from rospider_host.files import Place
main(["serve"], Place(Path({str(computer.root)!r})))"""
    environment = os.environ | {"PYTHONPATH": str(TREE / "host")}
    ours, theirs = socket.socketpair()
    with ours, free_server(computer.root) as silent:  # takes connections and never answers
        (computer.place.host_etc / "release-page").write_text(f"http://127.0.0.1:{silent.server_port}")
        with theirs:
            service = subprocess.Popen([sys.executable, "-c", program], stdin=theirs.fileno(), env=environment)
        try:
            ours.settimeout(HANG)
            ours.sendall(b'{"t":"check"}\n')
            with ours.makefile("rb") as lines:
                assert json.loads(lines.read())["ok"]  # reads to the end of the connection
            assert service.poll() is None
        finally:
            silent.server_close()
            service.wait(HANG)
    assert status(computer).last


def test_the_log_has_the_services_of_the_board_too(computer: Computer) -> None:
    (computer.place.host_etc / "host.json").write_text('{"board": "test-board", "services": ["watcher.service"]}')
    (computer.root / "tools/journalctl").write_text('#!/bin/sh\necho "$*" >> "$CALLS"\n')
    ours, theirs = socket.socketpair()
    with ours, theirs:
        ours.sendall(b'{"t":"logs"}\n')
        update.Service(computer.place, theirs).serve()
    assert "-u rospider* -u watcher.service " in computer.calls()[-1]


ENTRIES = [
    {"__REALTIME_TIMESTAMP": "1798674752000009", "_SYSTEMD_UNIT": "init.scope", "UNIT": "rospider-camera.service",
     "MESSAGE": "Started rospider-camera.service"},
    {"__REALTIME_TIMESTAMP": "1798674752000008", "_SYSTEMD_UNIT": "rospider-lidar.service",
     "MESSAGE": [27, 91, 51, 49, 109, 114, 101, 100, 255, 10]},
    {"__REALTIME_TIMESTAMP": "1798674752000007", "_SYSTEMD_UNIT": "rospider-ros@mine.service", "MESSAGE": None},
    {"__REALTIME_TIMESTAMP": "1798674752000006", "_SYSTEMD_UNIT": "watcher.service", "MESSAGE": "x" * 4000},
    {"__REALTIME_TIMESTAMP": "1798674752000005", "_SYSTEMD_UNIT": "rospider-network.service", "MESSAGE": "open"},
]  # fmt: skip


# As journalctl does it, for what the update service asks: newest first, from, until, and so many.
JOURNAL = """
import json, os, sys
asked = dict(zip(sys.argv, sys.argv[1:]))
time = lambda name, other: round(float(asked[name][1:]) * 10**6) if asked.get(name, "")[:1] == "@" else other
open(os.environ["CALLS"], "a").write(" ".join(sys.argv[1:]) + "\\n")
found = [line for line in open(sys.argv[0] + ".entries")
         if time("--since", 0) <= int(json.loads(line)["__REALTIME_TIMESTAMP"]) <= time("--until", 1 << 60)]
print(*found[: int(asked.get("-n", len(found)))], sep="", end="")
"""


def test_lines_written_at_once_are_never_divided(computer: Computer) -> None:
    """The reader asks for what is before the time of the last line, so the rest of its time would never be seen."""
    times = [9, 8, *[7] * 12, 6]
    (computer.root / "tools/journalctl").write_text(f"#!{sys.executable}{JOURNAL}")
    (computer.root / "tools/journalctl.entries").write_text(
        "".join(
            json.dumps({"__REALTIME_TIMESTAMP": str(1798674752000000 + time), "MESSAGE": f"line {n}"}) + "\n"
            for n, time in enumerate(times)
        )
    )

    def ask_lines(**request: str) -> list[str]:
        ours, theirs = socket.socketpair()
        with ours, theirs, ours.makefile("rb") as answer:
            ours.sendall(json.dumps({"t": "logs", **request}).encode() + b"\n")
            update.Service(computer.place, theirs).serve()
            theirs.close()
            return [json.loads(line)["text"] for line in list(answer)[1:]]

    assert ask_lines(lines="4") == [f"line {n}" for n in range(4)]
    assert ask_lines(lines="4", before="1798674752000008") == [f"line {n}" for n in range(2, 14)]
    assert ask_lines(lines="4", before="1798674752000007") == ["line 14"]


def log_lines(computer: Computer, **request: str) -> tuple[list[dict[str, Any]], str]:
    (computer.place.host_etc / "host.json").write_text('{"board": "test-board", "services": ["watcher.service"]}')
    (computer.root / "entries").write_text("".join(json.dumps(entry) + "\n" for entry in ENTRIES))
    (computer.root / "tools/journalctl").write_text(
        f'#!/bin/sh\necho "$*" >> "$CALLS"\ncat {computer.root / "entries"}\n'
    )
    ours, theirs = socket.socketpair()
    with ours, theirs, ours.makefile("rb") as lines:
        ours.sendall(json.dumps({"t": "logs", **request}).encode() + b"\n")
        update.Service(computer.place, theirs).serve()
        theirs.close()
        answer = json.loads(lines.readline())
        text = lines.read()
    assert answer["bytes"] == len(text)
    return [json.loads(line) for line in text.splitlines()], computer.calls()[-1]


def test_some_lines_of_the_log_each_with_its_part(computer: Computer) -> None:
    lines, call = log_lines(computer, lines="5")
    assert [line["part"] for line in lines] == ["camera", "lidar", "system", "system", "wifi"]
    assert [line["time"] for line in lines] == [1798674752000000 + n for n in (9, 8, 7, 6, 5)]
    assert lines[1]["text"] == "[31mred\ufffd"  # no sign that a screen would obey
    assert lines[2]["text"] and len(lines[3]["text"]) == 1000
    assert " -r " in call and " -n 5 " in call and "--until" not in call
    assert "-u rospider* -u watcher.service" in call


def test_the_log_before_a_time_and_of_one_part(computer: Computer) -> None:
    _, call = log_lines(computer, lines="200", before="1798674752000000", part="camera")
    assert call.endswith(" -u rospider-camera.service -n 200 --since -7d --until @1798674751.999999")
    _, call = log_lines(computer, lines="200", part="system")
    assert "-u watcher.service" in call and "-u rospider*" not in call and "-u rospider-camera" not in call


def test_logs(computer: Computer, monkeypatch: pytest.MonkeyPatch) -> None:
    (computer.root / "tools/journalctl").write_text("#!/bin/sh\nseq 1 1000\n")
    monkeypatch.setattr(update, "LONGEST_LOG", 100)
    ours, theirs = socket.socketpair()
    with ours, theirs, ours.makefile("rb") as lines:
        ours.sendall(b'{"t":"logs"}\n')
        update.Service(computer.place, theirs).serve()
        theirs.close()
        answer = json.loads(lines.readline())
        text = lines.read()
    assert len(text) == answer["bytes"] <= 100
    assert re.fullmatch(rb"(\d+\n)+", text)
    assert text.endswith(b"\n1000\n")
