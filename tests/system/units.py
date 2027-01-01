"""The programs of the release, started as systemd starts them: from their unit files.

Each gets the command line, environment and folders of its unit, in name spaces of its own: the root is read-only, only
what the unit names can be seen and written, it has a network of its own and no capability, and `socket` knows only the
families of the unit. What needs more than one account cannot be tried without an administrator: here every account is
the caller's. Whose files are whose is judged by reading the same unit files, in test_security.py.
"""

import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Self

import httpx
import pytest
from websockets.sync.client import ClientConnection, unix_connect

from patience import HANG
from rospider_os import paths, robotfile, settings
from rospider_os.paths import TREE
from rospider_os.sim.hardware import Hardware
from rospider_os.web.access import hash_password

UNITS = TREE / "deploy/units"
HOST_UNITS = TREE / "host/files/etc/systemd/system"
TMPFILES = TREE / "host/files/usr/lib/tmpfiles.d/rospider.conf"
SYSUSERS = TREE / "host/files/usr/lib/sysusers.d/rospider.conf"
CAMERA = TREE / "build/dev/camera/rospider-camera"
VIDEO = TREE / "build/dev/camera/hexodus-video"
HERE = "http://robot"
PASSWORD = "a long password for tests"
OWNER_FILE = 'format = 1\nrobot = "rospider"\nboard = "laptop"\npower = "lipo-3s"\n'

# Arguments: the base (what the host shows), the new root, the unit's lines as shell words. Runs with all rights of its
# own name spaces, and gives them away before the program starts.
ENTER = r"""
set -eu
at=$ROOT
mount -t tmpfs tmpfs "$at"
for name in usr bin sbin lib lib64; do
  [ ! -e "/$name" ] || { mkdir "$at/$name"; mount --rbind "/$name" "$at/$name"; }
done
mkdir -p "$at$TREE" "$at/etc" "$at/tmp" "$at/proc" "$at/dev/rospider" "$at/dev/pts" "$at/dev/shm" "$at/sys" "$at/run" \
  "$at/opt/rospider/venv/bin" "$at/opt/rospider/bin" "$at/opt/rospider/camera" "$at/var/lib" "$at/run/systemd"
mount --rbind "$TREE" "$at$TREE"
cp -r "$BASE/release/." "$at/"
mount --rbind /proc "$at/proc"
mount --rbind /sys "$at/sys"
for name in null zero full random urandom tty; do touch "$at/dev/$name"; mount --bind "/dev/$name" "$at/dev/$name"; done
mount --rbind /dev/pts "$at/dev/pts"
mount -t tmpfs tmpfs "$at/dev/shm"
touch "$at$SIMULATED_TIME"; mount --bind "$SIMULATED_TIME" "$at$SIMULATED_TIME"
cp -a "$BASE/dev/." "$at/dev/rospider/"
ip link set lo up
for pair in $BINDS; do
  from=${pair%%:*} to=${pair#*:}
  [ -d "$BASE$from" ] && mkdir -p "$at$to" || { mkdir -p "$at${to%/*}"; touch "$at$to"; }
  mount --bind "$BASE$from" "$at$to"
  mount -o remount,bind,ro "$at$to"
done
for folder in $WRITABLE; do mount --bind "$BASE$folder" "$at$folder"; done
mount -o remount,bind,ro "$at"
mount -t tmpfs tmpfs "$at/tmp"
exec chroot "$at" setpriv --no-new-privs --bounding-set=-all --inh-caps=-all /usr/bin/python3 -I -c "$FENCE" "$@"
"""
# RestrictAddressFamilies, as systemd does it: a filter on the system call `socket`. Then the environment of the unit.
FENCE = r"""
import ctypes, errno, os, socket, struct, sys
families, environment, command = sys.argv[1].split(), sys.argv[2].split("\n"), sys.argv[3:]
number = {"x86_64": 41, "aarch64": 198}[os.uname().machine]
load, equal, answer = 0x20, 0x15, 0x06
steps = [(load, 0, 0, 0), (equal, 0, len(families) + 2, number), (load, 0, 0, 16)]
steps += [(equal, len(families) - i, 0, getattr(socket, name)) for i, name in enumerate(families)]
steps += [(answer, 0, 0, 0x50000 | errno.EAFNOSUPPORT), (answer, 0, 0, 0x7FFF0000)]
code = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *step) for step in steps))
program = ctypes.create_string_buffer(struct.pack("HxxxxxxP", len(steps), ctypes.addressof(code)))
libc = ctypes.CDLL(None)
assert libc.prctl(38, 1, 0, 0, 0) == 0 and libc.prctl(22, 2, program, 0, 0) == 0
os.execve(command[0], command, dict(line.split("=", 1) for line in environment if line))
"""


def read_unit(path: Path) -> dict[str, list[str]]:
    """Name -> every value given to it."""
    found: dict[str, list[str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            name, _, value = line.partition("=")
            found.setdefault(name, []).append(value)
    return found


def tmpfiles() -> list[list[str]]:
    """The folders that the host makes: kind, path, mode, account, group."""
    return [line.split() for line in TMPFILES.read_text(encoding="utf-8").splitlines() if line[:1] in ("d", "D")]


def words(found: dict[str, list[str]], name: str) -> list[str]:
    return [word for value in found.get(name, []) for word in value.split()]


def usable() -> str:
    """Why the units cannot be started here; empty when they can."""
    try:
        paths.guard_program()
    except FileNotFoundError:
        return "the guard is not built: tools/check cpp"
    if not CAMERA.is_file():
        return "the camera program is not built: tools/check cpp"
    done = subprocess.run(["unshare", "--map-root-user", "--mount", "--pid", "--fork", "true"], capture_output=True)
    return "this computer lets nobody make name spaces of his own" if done.returncode else ""


class Computer:
    """A robot's computer in a folder: what the host shows to the programs of the release, and a simulated board."""

    def __init__(self, folder: Path) -> None:
        self.base = folder
        self.run, self.etc, self.var = folder / "run/rospider", folder / "etc/rospider", folder / "var/lib/rospider"
        self.secrets = self.etc / "secrets/web"
        for _, path, *_ in tmpfiles():
            (folder / path.lstrip("/")).mkdir(parents=True, exist_ok=True)
        for name in ("dev", "roots", "run/systemd"):
            (folder / name).mkdir(parents=True)
        (self.etc / "robot.toml").write_text(OWNER_FILE)
        self._release(folder / "release")
        self._told = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self._told.bind(str(folder / "run/systemd/notify"))
        self.ready = 0  # programs that have said so
        self.fed = 0  # how often one has said that it lives
        self._listener = threading.Thread(target=self._listen, daemon=True)
        self._listener.start()
        self.hardware: Hardware | None = None
        self.started: dict[str, subprocess.Popen[bytes]] = {}

    def _listen(self) -> None:
        """As systemd does: a program that says that it lives must never wait for somebody to hear it."""
        while told := self._told.recv(4096):
            self.ready += b"READY=1" in told
            self.fed += b"WATCHDOG=1" in told

    @staticmethod
    def _release(folder: Path) -> None:
        """The places of the release that the command lines name, with the programs of this tree."""
        venv, own = folder / "opt/rospider/venv/bin", folder / "opt/rospider/bin"
        for place in (venv, own, folder / "etc"):
            place.mkdir(parents=True)
        python = f'#!/bin/sh\nPYTHONPATH={TREE}/src:{TREE}/client/src exec {sys.executable} "$@"\n'
        (venv / "python").write_text(python)
        (venv / "python").chmod(0o755)
        shutil.copy(TREE / "deploy/bin/show-robot", own)
        (own / "rospider-guard").symlink_to(paths.guard_program())
        (own / "rospider-camera").symlink_to(CAMERA)
        (own / "hexodus-video").symlink_to(VIDEO)
        names = re.findall(r"^([ug]) (rospider\S*)", SYSUSERS.read_text(), re.M)
        # Every group has the one number that exists here, so that the guard can give its sockets away.
        (folder / "etc/group").write_text("root:x:0:\n" + "".join(f"{name}:x:0:\n" for _, name in names))
        (folder / "etc/passwd").write_text("root:x:0:0::/:/bin/sh\n")

    # ---------------------------------------------------------------- what the setup service leaves

    def set_up(self, *, page: bool = False, password: str = PASSWORD, message: str = "") -> None:
        told = {"format": 1, "page": page, "ok": not message, "message": message}
        (self.run / "setup.json").write_text(json.dumps(told))
        if password:
            (self.secrets / "password").write_text(hash_password(password) + "\n")

    def board(self) -> Hardware:
        """The simulated control board on /dev/rospider/board."""
        robot = robotfile.load_robot("rospider")
        joined = settings.defaults(self.etc / "robot.toml")
        self.hardware = Hardware(robot, robotfile.urdf_text("rospider"), joined, self.base / "dev", physics=False)
        self.hardware.start()
        return self.hardware

    # ---------------------------------------------------------------- programs

    def command(self, unit: str, number: int = 0, *, instance: str = "") -> tuple[list[str], dict[str, str]]:
        """The whole command that starts ExecStart number `number` of a unit, and its environment."""
        found = read_unit(UNITS / unit)
        line = found["ExecStart"][number].removeprefix("-").replace("%i", instance)
        given = [word.replace("$$", "$") for word in shlex.split(line)]
        binds = [w.lstrip("-") for w in words(found, "BindPaths") + words(found, "BindReadOnlyPaths")]
        for name in words(found, "RuntimeDirectory"):
            (self.base / "run" / name).mkdir(exist_ok=True)
        shown: list[str] = []
        for bind in binds:
            source, _, target = bind.removesuffix(":norbind").partition(":")
            if (self.base / source.lstrip("/")).exists():  # not the journal: nobody listens to it here
                shown.append(f"{source}:{target or source}")
        time = {name: os.environ[name] for name in ("LD_PRELOAD", "SIMULATED_TIME")}
        environment = ["PATH=/usr/sbin:/usr/bin", *(f"{k}={v}" for k, v in time.items())]
        environment += [*(v.strip('"') for v in found.get("Environment", []))]
        if found["Type"] == ["notify"]:
            environment.append("NOTIFY_SOCKET=/run/systemd/notify")
        spaces = ["--map-root-user", "--mount", "--pid", "--fork", "--kill-child", "--net"]
        root = tempfile.mkdtemp(dir=self.base / "roots")
        env = {
            "PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "ROOT": root, "BASE": str(self.base), "TREE": str(TREE),
            "BINDS": " ".join(shown), "WRITABLE": " ".join(words(found, "ReadWritePaths")),
            "FENCE": FENCE,
        } | time  # fmt: skip
        families = " ".join(words(found, "RestrictAddressFamilies"))
        return ["unshare", *spaces, "sh", "-c", ENTER, "sh", families, "\n".join(environment), *given], env

    def log(self, unit: str) -> str:
        file = self.base / f"{unit}.log"
        return file.read_text(errors="replace") if file.exists() else ""

    def once(self, unit: str) -> None:
        """A unit of the type oneshot: every ExecStart, one after the other."""
        for number in range(len(read_unit(UNITS / unit)["ExecStart"])):
            command, env = self.command(unit, number)
            may_fail = read_unit(UNITS / unit)["ExecStart"][number].startswith("-")
            with (self.base / f"{unit}.log").open("ab") as log:
                done = subprocess.run(command, env=env, stderr=log, timeout=HANG)
            assert may_fail or done.returncode == 0, self.log(unit)

    def start(self, unit: str, *, wait: bool = True, stdin: int = subprocess.DEVNULL) -> subprocess.Popen[bytes]:
        """Returns when the program says that it is ready."""
        command, env = self.command(unit)
        before = self.ready
        with (self.base / f"{unit}.log").open("ab") as log:
            output = stdin if stdin != subprocess.DEVNULL else log
            program = subprocess.Popen(command, env=env, stdin=stdin, stdout=output, stderr=log)
        self.started[unit] = program
        if wait:
            until(lambda: self.ready > before or program.poll() is not None, f"{unit} is not ready")
            assert program.poll() is None, self.log(unit)
        return program

    def inside(self, unit: str) -> int:
        """The process number of the program itself."""
        number = self.started[unit].pid
        while children := Path(f"/proc/{number}/task/{number}/children").read_text().split():
            number = int(children[0])
        return number

    def end(self, unit: str) -> None:
        program = self.started.pop(unit)
        program.kill()  # with it the first process of its name space ends, and with that all others
        program.wait()

    # ---------------------------------------------------------------- the page

    def http(self, **headers: str) -> httpx.Client:
        """Somebody who has not signed in."""
        return httpx.Client(
            transport=httpx.HTTPTransport(uds=str(self.run / "web/api.sock")),
            base_url=HERE,
            headers=headers,
            timeout=HANG,
        )

    def sign_in(self) -> dict[str, str]:
        """The headers of a page after the password."""
        with self.http(Origin=HERE) as client:
            answer = client.post("/api/v1/login", json={"password": PASSWORD, "name": "Desktop"})
            assert answer.status_code == 204, answer.text
            return {"Origin": HERE, "Cookie": "; ".join(f"{k}={v}" for k, v in client.cookies.items())}

    def live(self, headers: dict[str, str] | None = None) -> ClientConnection:
        return unix_connect(str(self.run / "web/api.sock"), "ws://robot/api/v1/live", additional_headers=headers)

    def arm(self) -> dict[str, Any]:
        """The guard's answer to somebody on the page who takes control and turns the motors on."""
        with self.live(self.sign_in()) as live:
            live.send('{"t":"hello","v":1}')
            seen, sent, lease = 0, False, ""
            while True:
                message: dict[str, Any] = json.loads(live.recv(10))
                seen = max(seen, message.get("round", 0))
                known = message["t"] == "state" and (message["status"], message["supply"]) == ("watching", "on")
                if known and not sent:
                    live.send(json.dumps({"t": "take", "v": 1, "id": 1, "seen": seen}))
                    sent = True
                if message["t"] == "result" and message.get("id") == 1:
                    assert message["ok"], message
                    lease = message["lease"]
                    live.send(json.dumps({"t": "arm", "v": 1, "id": 2, "seen": seen, "lease": lease}))
                if message["t"] == "result" and message.get("id") == 2:
                    return message

    def close(self) -> None:
        for unit in list(self.started):
            self.end(unit)
        if self.hardware:
            self.hardware.close()
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as last:
            last.sendto(b"", str(self.base / "run/systemd/notify"))
        self._listener.join()
        self._told.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


@pytest.fixture
def computer() -> Iterator[Computer]:
    if why := usable():
        pytest.skip(why)
    # Short: the path of a socket has at most 107 characters.
    folder = Path(tempfile.mkdtemp(prefix="unit-"))
    try:
        with Computer(folder) as found:
            yield found
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def until(true: Callable[[], object], what: str = "it did not happen") -> None:
    end = time.monotonic() + HANG
    while not true():
        assert time.monotonic() < end, what
        time.sleep(0.02)
