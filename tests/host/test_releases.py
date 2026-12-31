"""Releases on the card: starting, trying, going back, power cuts; and the update service in front of them.

Not tested here: the request that switches the computer off, beyond that it is understood.
"""

import contextlib
import hashlib
import http.server
import json
import os
import re
import socket
import subprocess
import sys
import tarfile
import threading
from collections.abc import Callable, Iterator
from functools import partial
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from tests.host.conftest import Computer

from patience import HANG
from rospider_host import HOST, releases, trial, update
from rospider_host.__main__ import main as command
from rospider_host.releases import UNITS, Failed, Notes, Releases
from rospider_os.messages import Refusal, parse
from rospider_os.messages.update import UpdateResult, UpdateStatus
from rospider_os.paths import TREE

EXAMPLES: list[dict[str, Any]] = json.loads((TREE / "contracts/examples/update.sock.in.json").read_text())["examples"]


def make_release(folder: Path, version: str, **other: object) -> Path:
    """A release as deploy/build-release leaves it, but a tar file inside. Returns the list."""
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
    }
    listed = folder / f"rospider-os-{version}.list"
    listed.write_text(json.dumps(found | other))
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
        with pytest.raises(Failed, match=f"Release {version} is in use on this robot. Give your build another number"):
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
    assert {f.name for f in found.folder.iterdir()} == {"1.3.0.squashfs", "1.3.0.list", "1.2.0.squashfs", "1.2.0.list"}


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
                while not theirs.wait(0.05):
                    sock.sendall(b" ")

        thread = threading.Thread(target=drip, daemon=True)
        thread.start()
        with trial.Line(ours, 0.4) as line, pytest.raises(TimeoutError):
            threading.Timer(HANG, theirs.set).start()  # without a limit the end of the connection would be the answer
            line.read()
        theirs.set()
        thread.join()


@pytest.mark.parametrize("well", [True, False])
def test_the_judge(computer: Computer, monkeypatch: pytest.MonkeyPatch, well: bool) -> None:
    for name, value in {"WITHIN": 0.5, "STEADY": 0.1, "EVERY": 0.02}.items():
        monkeypatch.setattr(trial, name, value)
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
    """The project's release page, on this computer, with releases signed by a key made for this test."""
    root, keys = tmp_path / "shop", tmp_path / "keys"
    root.mkdir()
    keys.mkdir()
    for name in ("project", "stranger"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", keys / name], check=True)
    public = (keys / "project.pub").read_text()
    (computer.place.host_etc / "allowed-signers").write_text(f'rospider-os namespaces="rospider-os release" {public}')
    server = free_server(root)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (computer.place.host_etc / "release-page").write_text(f"http://127.0.0.1:{server.server_port}\n")

    def offer(version: str, signer: str = "project", purpose: str = "rospider-os release", **other: object) -> None:
        folder = root / f"download/v{version}"
        folder.parent.mkdir(exist_ok=True)
        made = folder / "rospider-os-test-board.list"
        make_release(folder, version, **other).rename(made)
        subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", keys / signer, "-n", purpose, made], check=True)
        latest = root / "latest/download"
        latest.mkdir(parents=True, exist_ok=True)
        for file in (made, made.with_name(made.name + ".sig")):
            (latest / file.name).write_bytes(file.read_bytes())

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
    ("signed by a stranger", {"signer": "stranger"}, "bad_signature"),
    ("signed for another purpose", {"purpose": "file"}, "bad_signature"),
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


@pytest.mark.parametrize("asked", [{"t": "install", "version": "1.3.0"}, {"t": "go_back"}, {"t": "restart"}])
def test_nothing_happens_without_the_guards_yes(
    computer: Computer, shop: Callable[..., None], asked: dict[str, str]
) -> None:
    add(computer, "1.1.0", "1.2.0")
    shop("1.3.0")
    assert result(computer, asked).error == "guard_silent"
    guard_locks(computer, "motors_on")
    assert result(computer, asked).error == "motors_on"
    assert not any(call.startswith("systemctl") for call in computer.calls())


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


def test_no_internet(computer: Computer) -> None:
    add(computer, "1.2.0")
    guard_locks(computer)
    (computer.place.host_etc / "release-page").write_text("http://127.0.0.1:9\n")
    (computer.place.host_etc / "allowed-signers").write_text("rospider-os ssh-ed25519 AAAA\n")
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
