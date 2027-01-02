#!/usr/bin/env python3
"""python3 tests/board/check.py: does this computer keep the promise of its folder in boards/?

Run it on the robot, as administrator, with a release running. The page may be on or off. It changes nothing and moves
nothing. Prints one line for each point; ends with 1 if any point failed. Send what it printed to the project: that is
how a board becomes "reported". Needs only Python's standard library.

It also measures the times that the robot's computer must keep (ARCHITECTURE.md, section 19). The tests of the project
run on any computer and do not measure them. Walk with the page meanwhile, with the
arm at rest: then the times count for a robot that walks.

--minutes N  how long it listens to the guard, instead of one minute. 30 with everything in use is trial 7.
--kill       kills the programs of lidar, camera and page, one after the other, and measures when each works again
             (Q20). Only with a robot that lies.
"""

import argparse
import contextlib
import itertools
import json
import os
import platform
import pwd
import re
import socket
import stat
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import Any

TREE = Path(__file__).resolve().parents[2]
RUN = Path("/run/rospider")
OWNERS = {"board": "rospider-guard", "lidar": "rospider-lidar"}
HALF_A_COUNT = 0.0021  # radians of a servo
Found = Iterator[tuple[str, str | None]]  # a point, and what is wrong with it: "" is nothing, None is not checked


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
    command += ["/opt/rospider/bin/hexodus-compute-check", *(["--cuda"] if cuda else []), "/tmp/pictures"]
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


# ---------------------------------------------------------------- times


def over(found: float, most: float, unit: str = "s") -> str:
    return "" if found <= most else f"is {found:.3g} {unit}, should be at most {most:g}"


def talk(path: Path, say: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """The lines that a program of the robot answers. The bytes that follow a line are left out."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(10)
        sock.connect(str(path))
        with sock.makefile("rwb") as lines:
            while True:
                lines.write(json.dumps(say).encode() + b"\n")
                lines.flush()
                message = json.loads(lines.readline())
                lines.read(sum(part["bytes"] for part in message.get("parts", [])))
                yield message
                while say.get("t") == "hello":
                    yield json.loads(lines.readline())


def listen(minutes: float) -> list[dict[str, Any]]:
    """Every state of the guard for so long."""
    end = time.monotonic() + 60 * minutes
    found: list[dict[str, Any]] = []
    with contextlib.suppress(OSError, ValueError):  # the guard is missing or ends
        for message in talk(RUN / "guard/watch.sock", {"t": "hello", "v": 1}):
            if message["t"] == "state":
                found.append(message)
            if time.monotonic() > end:
                break
    return found


def rhythm(states: list[dict[str, Any]]) -> Found:
    """What the guard counted and knew."""
    first, last = states[0], states[-1]
    rounds = last["round"] - first["round"]
    late, missed = (last["counters"][name] - first["counters"][name] for name in ("rounds_late", "plans_missed"))
    yield f"rounds begin within 5 ms (Q21): {late} of {rounds} did not", over(late, rounds / 1000, "rounds")
    longest = last["counters"]["longest_round_us"] / 1000
    yield f"longest round since the guard started (Q21): {longest:.1f} ms", over(longest, 66, "ms")
    yield f"plans in time: {missed} of {rounds} were not", over(missed, 2 + rounds / 9000, "plans")
    known = [s for s in states if s["status"] != "not_known"]
    if not known:
        yield "ages of positions and temperatures", "the control board does not answer"
        return
    oldest = max(s["now"] - min(s["health_taken"]) for s in known)
    yield f"oldest temperature (Q4): {oldest:.1f} s", over(oldest, 5)
    walking = [s for s in known if s["status"] == "moving"]
    if not walking:
        yield "ages of positions: nobody walked meanwhile", None
        return
    way, lost, still = oldest_positions(walking)
    yield f"oldest position of a joint on its way: {way:.2f} s", over(way, 0.25)
    if lost:  # its next turn is 0.14 s later
        yield f"the same where its servo left a question open: {lost:.2f} s", over(lost, 0.35)
    yield f"oldest position of a joint that hardly moves, while the robot walks: {still:.2f} s", over(still, 0.75)


def oldest_positions(walking: list[dict[str, Any]]) -> tuple[float, float, float]:
    """Of joints whose targets moved on all the time since they were read: where every question was answered, and where
    one was not. And of all other joints. A leg can be one of these: aside, two hips hardly move, and the guard reads
    them as seldom as the arm (8.1)."""
    way = lost = still = 0.0
    for i, state in enumerate(walking):
        for joint, taken in enumerate(state["taken"]):
            age, since = state["now"] - taken, i
            while since and walking[since]["now"] > taken:
                since -= 1
            at = [s["commanded"][joint] for s in walking[since : i + 1]]
            if len(at) > 1 and None not in at and all(abs(b - a) > HALF_A_COUNT for a, b in itertools.pairwise(at)):
                if state["lost"][joint] == walking[since]["lost"][joint]:
                    way = max(way, age)
                else:
                    lost = max(lost, age)
            else:
                still = max(still, age)
    return way, lost, still


def check_times(board: dict[str, Any], robot: dict[str, Any], minutes: float = 1) -> Found:
    states = listen(minutes)
    if len(states) < 2:
        yield "times of the guard", "it says nothing"
        return
    yield from rhythm(states)

    core = board.get("run", {}).get("control_core")
    command = ["systemd-run", "--quiet", "--wait", "--pipe", "--collect", "-p", f"RootDirectory={RUN / 'release'}"]
    command += ["-p", "MountAPIVFS=yes", *([] if core is None else ["-p", f"CPUAffinity={core}"])]
    said = ask(*command, "/opt/rospider/venv/bin/python", "-m", "rospider_os.motion.check", "--robot", robot["name"])
    taken = re.search(r"99 of 100 plans take less than ([\d.]+) ms", said)
    half = 500 / robot.get("rounds_per_second", 30)
    yield (
        f"99 of 100 plans within half a round: {taken[1] if taken else '?'} ms",
        (over(float(taken[1]), half, "ms") if taken else "the test of the gait gave no answer"),
    )

    camera = RUN / "sensors/camera/camera.sock"
    if camera.exists():
        asked = talk(camera, {"want": {"gray": "raw"}, "wait_ms": 5000})
        ages = [m["now"] - m["taken"] for m, _ in zip(asked, range(20), strict=False) if "taken" in m][1:]
        yield f"age of a picture (Q25): {max(ages, default=0):.2f} s", over(max(ages), 0.2) if ages else "none came"


def works(name: str) -> bool:
    with contextlib.suppress(OSError, ValueError):
        if name == "web":
            with socket.socket(socket.AF_UNIX) as sock:
                sock.settimeout(1)
                sock.connect(str(RUN / "web/api.sock"))
                sock.sendall(b"GET /api/v1/session HTTP/1.1\r\nHost: robot\r\nConnection: close\r\n\r\n")
                return b" 200 " in sock.recv(100)
        want = {"scan": "raw"} if name == "lidar" else {"gray": "raw"}
        return "number" in next(talk(RUN / f"sensors/{name}/{name}.sock", {"want": want, "wait_ms": 500}))
    return False


def check_killed(board: dict[str, Any], robot: dict[str, Any]) -> Found:
    """Q20."""
    del board, robot
    for name, most in (("lidar", 10), ("camera", 30), ("web", 10)):
        unit = f"rospider-{name}.service"
        if ask("systemctl", "is-active", unit) != "active" or not works(name):
            yield f"{name} killed: it did not work before", None
            continue
        ask("systemctl", "kill", "--signal=KILL", unit)
        killed = time.monotonic()
        time.sleep(0.2)
        while not works(name) and time.monotonic() < killed + 60:
            time.sleep(0.1)
        took = time.monotonic() - killed
        yield f"{name} killed, works again after {took:.1f} s (Q20)", over(took, most)


CHECKS: tuple[Callable[[dict[str, Any], dict[str, Any]], Found], ...] = (
    check_ports,
    check_accounts,
    check_programs,
    check_watchdog,
    check_compute,
    check_nano,
    check_network,
)


def verdict(wrong: str | None) -> str:
    return "not checked" if wrong is None else "FAILED" if wrong else "ok"


def main() -> int:
    arguments = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    arguments.add_argument("--minutes", type=float, default=1)
    arguments.add_argument("--kill", action="store_true")
    given = arguments.parse_args()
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
    failed = unknown = 0
    times = partial(check_times, minutes=given.minutes)
    for check in (*CHECKS, times, *([check_killed] if given.kill else [])):
        for point, wrong in check(board, robot):
            print(f"{verdict(wrong):13}{point}{': ' + wrong if wrong else ''}")
            failed += bool(wrong)
            unknown += wrong is None
    print((f"{failed} failed" if failed else "Nothing failed" if unknown else "All good"), end="")
    print(f", {unknown} not checked" if unknown else "")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
