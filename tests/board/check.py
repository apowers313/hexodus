#!/usr/bin/env python3
"""python3 tests/board/check.py: does this computer keep the promise of its folder in boards/?

Run it on the robot, as administrator, with a release running. The page may be on or off. It changes nothing and moves
nothing. Prints one line for each point; ends with 1 if any point failed. Send what it printed to the project: that is
how a board becomes "reported". Needs only Python's standard library.
"""

import json
import os
import platform
import pwd
import re
import stat
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

TREE = Path(__file__).resolve().parents[2]
RUN = Path("/run/rospider")
OWNERS = {"board": "rospider-guard", "lidar": "rospider-lidar"}
Found = Iterator[tuple[str, str]]  # a point, and what is wrong with it ("" is nothing)


def ask(*command: str) -> str:
    done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=120)
    return done.stdout.strip() if done.returncode == 0 else ""


def differs(found: object, wanted: object) -> str:
    return "" if found == wanted else f"is {found!r}, should be {wanted!r}"


def reachable(sockets: str) -> set[str]:
    """Ports open to other computers, from the output of `ss -Hltn`."""
    ports: set[str] = set()
    for line in sockets.splitlines():
        address, _, port = line.split()[3].rpartition(":")
        address = address.strip("[]").split("%")[0]
        if not address.startswith("127.") and address not in ("::1", "::ffff:127.0.0.1"):
            ports.add(port)
    return ports


def accounts(described: str) -> Iterator[tuple[str, int]]:
    for line in described.splitlines():
        if found := re.match(r"u (\S+)\s+(\d+)", line):
            yield found[1], int(found[2])


def check_ports(board: dict[str, Any], robot: dict[str, Any]) -> Found:
    for name, device in robot.get("device", {}).items():
        if name not in OWNERS or ("port" in device and device["port"] not in board.get("ports", {})):
            continue
        path = Path("/dev/rospider") / name
        if not path.exists():
            yield str(path), "is not there"
            continue
        state = path.stat()
        yield f"{path} is a serial port", "" if stat.S_ISCHR(state.st_mode) else "is something else"
        yield f"{path} owner", differs(pwd.getpwuid(state.st_uid).pw_name, OWNERS[name])
        yield f"{path} rights", differs(oct(state.st_mode & 0o777), "0o600")


def check_accounts(board: dict[str, Any], robot: dict[str, Any]) -> Found:
    del board, robot
    for name, number in accounts((TREE / "host/files/usr/lib/sysusers.d/rospider.conf").read_text()):
        try:
            yield f"account {name}", differs(pwd.getpwnam(name).pw_uid, number)
        except KeyError:
            yield f"account {name}", "is not there"


def check_programs(board: dict[str, Any], robot: dict[str, Any]) -> Found:
    del robot
    yield "release is attached", "" if os.path.ismount(RUN / "release") else "it is not"
    # Every program of the release: what the target lists, so that a new one is not forgotten here.
    for unit in [
        "rospider-firewall.service",
        *sorted(ask("systemctl", "show", "-P", "Wants", "rospider.target").split()),
    ]:
        yield unit.removesuffix(".service"), differs(ask("systemctl", "show", "-P", "ActiveState", unit), "active")
    pid = int(ask("systemctl", "show", "-P", "MainPID", "rospider-guard.service") or 0)
    if not pid:
        yield "real-time priority of the guard", "the guard does not run"
        return
    policies = {os.sched_getscheduler(int(t.name)) for t in Path(f"/proc/{pid}/task").iterdir()}
    real_time = policies & {os.SCHED_FIFO, os.SCHED_RR}
    yield "real-time priority of the guard", "" if real_time else "no thread has it"
    if "control_core" in board.get("run", {}):
        yield "core of the guard", differs(os.sched_getaffinity(pid), {board["run"]["control_core"]})


def check_watchdog(board: dict[str, Any], robot: dict[str, Any]) -> Found:
    del robot
    if not board.get("watchdog", {}).get("hardware"):
        return
    folders = list(Path("/sys/class/watchdog").glob("watchdog*"))
    yield "hardware watchdog", "" if folders else "the kernel shows none"
    states = [(f / "state").read_text().strip() for f in folders if (f / "state").exists()]
    if states:
        yield "hardware watchdog is on", "" if "active" in states else "it is not"
    asked = ask("systemctl", "show", "-P", "RuntimeWatchdogUSec")
    yield "systemd feeds the watchdog", "" if asked not in ("", "0", "infinity") else "it does not"


def check_compute(board: dict[str, Any], robot: dict[str, Any]) -> Found:
    del robot
    cuda = board.get("compute", {}).get("backend") == "cuda"
    command = ["systemd-run", "--quiet", "--wait", "--pipe", "--collect"]
    command += ["-p", f"RootDirectory={RUN / 'release'}", "-p", "MountAPIVFS=yes", "-p", "PrivateTmp=yes"]
    command += ["-p", f"BindReadOnlyPaths={TREE / 'compute/pictures'}:/tmp/pictures"]
    command += ["-E", "LD_LIBRARY_PATH=/opt/rospider/compute:/opt/rospider/gpu"]
    if cuda:
        libraries = (TREE / "boards" / board["name"] / board["compute"]["host_libraries"]).read_text().split("\n")
        folder = next(line for line in libraries if line.startswith("/"))
        command += ["-p", f"BindReadOnlyPaths={folder}:/opt/rospider/gpu /opt/rospider/compute"]
    command += ["/opt/rospider/bin/rospider-compute-check", *(["--cuda"] if cuda else []), "/tmp/pictures"]
    done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=300)
    last = (done.stdout + done.stderr).strip().splitlines()[-1:] or ["no answer"]
    yield f"compute runs ({'GPU' if cuda else 'processor'})", "" if done.returncode == 0 else last[0]


def check_nano(board: dict[str, Any], robot: dict[str, Any]) -> Found:
    del robot
    if board["name"] != "jetson-nano":
        return
    limit = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq")
    khz = int(limit.read_text()) if limit.exists() else 0
    yield "clock limit of the processor", "" if 0 < khz <= 1479000 else f"is {khz} kHz, should be at most 1479000"
    for gpu in Path("/sys/class/devfreq").glob("*.gpu"):
        hz = int((gpu / "max_freq").read_text())
        yield "clock limit of the GPU", "" if hz <= 614400000 else f"is {hz} Hz, should be at most 614400000"
    yield "voltage watcher", differs(ask("systemctl", "is-active", "nano-power.service"), "active")


def check_network(board: dict[str, Any], robot: dict[str, Any]) -> Found:
    del board, robot
    page = json.loads((RUN / "setup.json").read_text())["page"]
    allowed = {"22", "8443"} if page else {"22"}
    point = f"only SSH{' and the page' if page else ''} can be reached"
    plain = {"8080"} if (RUN / "short-address").exists() else set[str]()  # only sends browsers to https
    others = reachable(ask("ss", "-Hltn")) - allowed - plain
    yield point, f"also open: {', '.join(sorted(others))}" if others else ""
    rules = ask("nft", "list", "table", "inet", "rospider")
    yield "firewall drops the rest", "" if "hook input" in rules and "policy drop" in rules else "it does not"
    yield "firewall lets in", differs(set(re.findall(r"tcp dport (\d+) accept", rules)), allowed)
    rules = ask("sshd", "-T").splitlines()
    yield "SSH with keys only", "" if "passwordauthentication no" in rules else "passwords are accepted"


CHECKS: tuple[Callable[[dict[str, Any], dict[str, Any]], Found], ...] = (
    check_ports,
    check_accounts,
    check_programs,
    check_watchdog,
    check_compute,
    check_nano,
    check_network,
)


def main() -> int:
    if os.geteuid() != 0:
        sys.exit("This needs the administrator.")
    try:
        name = json.loads(Path("/etc/rospider-host/host.json").read_text())["board"]
        robot_name = tomllib.loads(Path("/etc/rospider/robot.toml").read_text())["robot"]
    except FileNotFoundError as missing:
        sys.exit(f"This computer is not the host of a robot: {missing.filename} is missing.")
    board = tomllib.loads((TREE / "boards" / name / "board.toml").read_text())
    robot = tomllib.loads((TREE / "robots" / robot_name / "robot.toml").read_text())
    print(f"{board['title']}, kernel {platform.release()}, robot {robot_name}")
    failed = 0
    for check in CHECKS:
        for point, wrong in check(board, robot):
            print(f"{'FAILED' if wrong else 'ok':7}{point}{': ' + wrong if wrong else ''}")
            failed += bool(wrong)
    print(f"{failed} failed" if failed else "All good")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
