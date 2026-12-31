"""Changes of the release that are cut off at every single step (Q34; section 15.1), and releases that nobody signed.

The programs of the host run as their units start them, with the computer of tests/host: a folder, and tools that note
what they were asked. Here systemctl also remembers which programs run. Before each change to a file and each tool the
program is killed. Then either the power is gone and the computer starts, or systemd starts what the unit names in
OnFailure. In the end a release runs that is good or on trial, nothing is left that refuses the next request, and the
owner is told what came of it.
"""

import json
import os
import shlex
import socket
import subprocess
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from tests.host.conftest import Computer, computer
from tests.host.test_releases import (
    add,
    guard_locks,
    guard_says,
    make_release,
    result,
    shop,
    start_again,
    status,
    web_answers,
)
from tests.system.units import HOST_UNITS, read_unit

from patience import HANG
from rospider_host.releases import Notes, Releases
from rospider_os.paths import TREE

__all__ = ["computer", "shop"]

SYSTEMCTL = """#!/bin/sh
echo "systemctl $*" >> "$CALLS"
case "$1 $*" in
  is-active*) exit 3 ;;
  start*rospider.target) [ -e "$CALLS.programs" ] || cat "$UNITS_FOLDER/rospider-guard.service" > "$CALLS.programs" ;;
  stop*) rm -f "$CALLS.programs" ;;
esac
"""
# Runs one command of the host, and ends itself before change number KILLED_AT. Prints nothing, says so by its end.
KILLED = """
import os, signal, sys
from pathlib import Path
from rospider_host import __main__, files, trial
trial.WITHIN, trial.STEADY, trial.EVERY = 0.3, 0.05, 0.01
left = int(os.environ["KILLED_AT"])
changes = {"os.rename", "os.remove", "os.symlink", "os.mkdir", "os.rmdir", "subprocess.Popen"}
def hook(event, arguments):
    global left
    if event in changes or event == "open" and arguments[2] & (os.O_WRONLY | os.O_RDWR) and arguments[0] != "/dev/null":
        if left == 0:
            os.kill(os.getpid(), signal.SIGKILL)
        left -= 1
sys.addaudithook(hook)
sys.exit(__main__.main(sys.argv[1:], files.Place(Path(os.environ["ROOT"]))))
"""
OLD = Notes(good="1.2.0", previous="1.1.0")


def command_of(unit: str) -> list[str]:
    """What the unit gives to `python3 -m rospider_host`."""
    words = shlex.split(read_unit(HOST_UNITS / unit)["ExecStart"][-1])
    assert words[:3] == ["/usr/bin/python3", "-m", "rospider_host"]
    return words[3:]


class Case:
    """A computer whose good release 1.2.0 runs, with 1.1.0 before it."""

    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.computer = Computer(folder)
        monkeypatch.setenv("CALLS", str(self.computer.calls_file))
        monkeypatch.setenv("UNITS_FOLDER", str(folder / "run/systemd/system"))
        self.found = Releases(self.computer.place)
        for version in ("1.1.0", "1.2.0"):
            self.found.add(make_release(folder / "made", version))
        self.found.note(OLD)
        assert self.found.boot() == 0

    def programs(self) -> str:
        """The release whose programs systemd has started and not ended."""
        file = Path(f"{self.computer.calls_file}.programs")
        return file.read_text() if file.exists() else ""

    def add(self, version: str = "1.3.0") -> None:
        self.found.add(make_release(self.computer.root / "made", version))

    def run(self, number: int, arguments: list[str], request: dict[str, str] | None = None) -> bool:
        """Whether the program came to its end before it was to be killed."""
        env = os.environ | {"KILLED_AT": str(number), "ROOT": str(self.computer.root), "PYTHONPATH": str(TREE / "host")}
        ours, theirs = socket.socketpair()
        with ours, theirs:
            if request:
                ours.sendall(json.dumps(request).encode() + b"\n")
            command = ["/usr/bin/python3", "-c", KILLED, *arguments]
            done = subprocess.run(command, env=env, stdin=theirs.fileno(), capture_output=True, text=True, timeout=HANG)
        assert done.returncode in (0, 1, -9) and "Traceback" not in done.stderr, done.stderr
        return done.returncode != -9

    def last(self) -> dict[str, Any]:
        file = self.computer.place.host_var / "last.json"
        return json.loads(file.read_text()) if file.exists() else {}


def _install(case: Case, number: int) -> bool:
    guard_locks(case.computer)
    return case.run(number, command_of("rospider-update@.service"), {"t": "install", "version": "1.3.0"})


def _go_back(case: Case, number: int) -> bool:
    guard_locks(case.computer)
    return case.run(number, command_of("rospider-update@.service"), {"t": "go_back"})


def _restart(case: Case, number: int) -> bool:
    guard_locks(case.computer)
    return case.run(number, command_of("rospider-update@.service"), {"t": "restart"})


def _install_a_damaged_one(case: Case, number: int) -> bool:
    case.add()
    case.found.file("1.3.0").write_bytes(b"damaged")
    return case.run(number, ["use", "1.3.0"])


def _judge(case: Case, number: int, version: str) -> bool:
    case.add()
    case.found.try_out("1.3.0")
    guard_says(case.computer, version)
    web_answers(case.computer, "200 OK")
    return case.run(number, command_of("rospider-trial.service"))


def _judge_well(case: Case, number: int) -> bool:
    return _judge(case, number, "1.3.0")


def _judge_ill(case: Case, number: int) -> bool:
    return _judge(case, number, "1.2.0")


def _start_with_a_trial(case: Case, number: int) -> bool:
    """The power failed after the trial was noted; now it fails again while the computer starts."""
    case.add()
    case.found.note(Notes(good="1.2.0", previous="1.1.0", trial="1.3.0"))
    off(case)
    return case.run(number, command_of("rospider-setup.service"))


def off(case: Case) -> None:
    """The power is gone, and with it everything in memory."""
    Path(f"{case.computer.calls_file}.programs").unlink(missing_ok=True)
    (case.computer.place.host_run / "lock").unlink(missing_ok=True)
    if case.computer.place.release.exists():
        case.computer.place.release.rename(case.computer.root / f"off-{len(list(case.computer.root.iterdir()))}")
    links = (case.computer.root / "run/systemd/system").glob("*")
    for file in (case.computer.place.host_run / "running", case.computer.place.run / "on-trial", *links):
        file.unlink(missing_ok=True)


FLOWS = [_install, _go_back, _restart, _install_a_damaged_one, _judge_well, _judge_ill, _start_with_a_trial]
SLOW = [pytest.param(flow, marks=() if flow is _judge_well else pytest.mark.slow) for flow in FLOWS]


@pytest.fixture
def fresh(computer: Computer, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[], Case]]:
    (computer.root / "tools/systemctl").write_text(SYSTEMCTL)
    pages = [(computer.place.host_etc / name) for name in ("release-page", "allowed-signers")]
    with tempfile.TemporaryDirectory(prefix="cut-") as folder:
        cases: list[Case] = []

        def make() -> Case:
            if cases:
                cases[-1].computer.close()
            place = Path(folder) / str(len(cases))
            place.mkdir()
            cases.append(Case(place, monkeypatch))
            for page in pages:
                if page.exists():
                    (cases[-1].computer.place.host_etc / page.name).write_bytes(page.read_bytes())
            return cases[-1]

        yield make
        if cases:
            cases[-1].computer.close()


@pytest.mark.parametrize("cut", ["power", "killed"])
@pytest.mark.parametrize("flow", SLOW, ids=[flow.__name__.strip("_") for flow in FLOWS])
def test_cut_off_at_every_step(
    fresh: Callable[[], Case], shop: Callable[..., None], flow: Callable[[Case, int], bool], cut: str
) -> None:
    if flow is _start_with_a_trial and cut == "killed":
        pytest.skip("nothing kills a program while the computer starts, and the next start is the case `power`")
    shop("1.3.0")
    number, done = 0, False
    while not done:
        case = fresh()
        done = flow(case, number)
        at = f"{flow.__name__}, step {number}: "
        before = case.found.notes()
        trying = before.trial or before.tried
        if cut == "power":
            off(case)
            assert case.run(-1, command_of("rospider-setup.service")), at
        else:
            assert case.run(-1, command_of("rospider-trial-end.service")), at
        after, running = case.found.notes(), case.found.running()
        assert case.programs() == running != "", at + case.programs()
        if case.found.on_trial():  # only the start after a power cut may try it, and once
            assert cut == "power" and before.trial and after.tried == running, at
            off(case)
            assert start_again(case.computer, case.found) == 0
            after, running = case.found.notes(), case.found.running()
        assert not after.trial and not after.tried and not case.found.on_trial(), at
        assert running == after.good, at
        assert after.good == "1.2.0" or (flow is _judge_well and after.good == "1.3.0"), at
        if trying:
            told = case.last()
            action = "go_back" if flow is _go_back else "install"
            assert (told["action"], told["version"], told["ok"]) == (action, trying, False), at
        elif flow is _judge_well:
            assert (after.good, case.last()["ok"]) == ("1.3.0", True), at
        with case.found.working():  # the next request is not refused
            pass
        calls = case.computer.calls()
        assert case.run(-1, command_of("rospider-trial-end.service")), at
        assert case.computer.calls() == calls, at + "a second time does something"
        number += 1
    assert number > 5


def test_a_killed_update_service_and_judge_are_followed_by_the_way_back() -> None:
    for unit in ("rospider-update@.service", "rospider-trial.service"):
        assert read_unit(HOST_UNITS / unit)["OnFailure"] == ["rospider-trial-end.service"]


def test_the_judge_at_work_is_left_alone(fresh: Callable[[], Case], computer: Computer) -> None:
    """A second request that ends badly says nothing about the release on trial."""
    case = fresh()
    case.add()
    case.found.try_out("1.3.0")
    (computer.root / "tools/systemctl").write_text(SYSTEMCTL.replace("exit 3", "exit 0"))
    assert case.run(-1, command_of("rospider-trial-end.service"))
    assert (case.found.running(), case.found.notes().tried) == ("1.3.0", "1.3.0")


@pytest.mark.parametrize("tried", [True, False])
def test_a_card_that_takes_nothing_any_more_still_starts_the_good_release(
    fresh: Callable[[], Case], monkeypatch: pytest.MonkeyPatch, tried: bool
) -> None:
    case = fresh()
    case.add()
    case.found.note(Notes(good="1.2.0", **{"tried" if tried else "trial": "1.3.0"}))
    off(case)
    inner = Path.replace

    def replace(self: Path, target: Path) -> Path:
        if case.computer.place.host_var in self.parents:
            raise OSError(30, "Read-only file system")
        return inner(self, target)

    monkeypatch.setattr(Path, "replace", replace)
    assert case.found.boot() == 0
    assert case.found.running() == "1.2.0" and not case.found.on_trial()


def test_ten_updates_that_fail_keep_the_owners_files(fresh: Callable[[], Case]) -> None:
    """Q34: 10 of 10 forced failures, and nothing of the owner has changed."""
    case = fresh()
    own = case.computer.root / "etc/rospider/robot.toml"
    own.parent.mkdir(parents=True, exist_ok=True)
    own.write_text("of the owner\n")
    for number in range(10):
        case.add()
        case.found.use("1.3.0")
        assert case.found.running() == "1.3.0"
        if number % 2:
            assert start_again(case.computer, case.found) == 0
        else:
            case.found.give_up("The web program does not answer.")
        assert (case.found.running(), case.found.notes()) == ("1.2.0", OLD)
        assert case.last()["error"] == "trial_failed"
    assert own.read_text() == "of the owner\n"


# ---------------------------------------------------------------- who signed it


def test_without_keys_of_the_project_nothing_is_fetched_and_the_reason_is_told(computer: Computer) -> None:
    """The file as it is delivered. There is no release page here, so any attempt to fetch would say `no_internet`."""
    add(computer, "1.2.0")
    delivered = TREE / "host/files/etc/rospider-host/allowed-signers"
    (computer.place.host_etc / "allowed-signers").write_bytes(delivered.read_bytes())
    (computer.place.host_etc / "release-page").write_text("http://127.0.0.1:9\n")
    guard_locks(computer)
    if any(line and not line.startswith("#") for line in delivered.read_text().splitlines()):
        pytest.skip("the project has its keys now")
    refused = result(computer, {"t": "install", "version": "9.0.0"})
    assert refused.error == "bad_signature" and refused.message
    assert result(computer, {"t": "check"}).ok
    last = status(computer).last
    assert last and last.message == refused.message
    for ordinary in ("signs its releases", "The guide says how"):
        assert ordinary in refused.message


def test_a_page_without_a_release_is_not_called_a_page_that_cannot_be_reached(
    computer: Computer, shop: Callable[..., None]
) -> None:
    add(computer, "1.2.0")
    assert result(computer, {"t": "check"}).ok
    last = status(computer).last
    assert last and last.message == "The release page has no such release for this robot's computer."
