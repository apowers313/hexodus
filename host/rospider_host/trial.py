"""Judges a release on trial: does it work here? Moves nothing and needs no internet (ARCHITECTURE.md, 15.1)."""

import json
import socket
import time
from pathlib import Path
from typing import Any, cast

from rospider_host.files import Failed, Place, read_json, write_json
from rospider_host.releases import Releases, number

WITHIN = 300.0  # seconds from the start of the trial to a passed check
STEADY = 10.0  # all is well for so long without a break
EVERY = 2.0
LONGEST_LINE = 65536
JOINTS = "joints"  # stands among the names of the sensors when the control board told of every joint


def main(place: Place) -> int:
    releases = Releases(place)
    version = releases.notes().tried
    if not version or releases.running() != version:
        print("No release is on trial.")
        return 0
    before = read_json(place.host_var / "sensors.json").get("present", [])
    end, well_since, why = time.monotonic() + WITHIN, None, ""
    while time.monotonic() < end:
        wrong = check(place, version, before)
        if wrong != why:
            print(wrong or "All is well.", flush=True)
            why = wrong
        if wrong:
            well_since = None
        elif well_since is None:
            well_since = time.monotonic()
        elif time.monotonic() - well_since >= STEADY:
            with releases.alone():
                releases.accept()
            return 0
        time.sleep(EVERY)
    with releases.alone():
        releases.give_up(why or "It did not stay well for ten seconds.")
    return 0  # going back is a result of the judge, not a fault of the system: a new system must still count as healthy


def healthy(place: Place) -> str:
    """What is wrong with the robot's programs in a new system. Empty: nothing, or no release is on this computer.

    systemd cannot tell: its units start again for ever, so none ever counts as failed.
    """
    releases = Releases(place)
    if not releases.notes().good:
        return ""
    if not (version := releases.running()):
        return "No release runs."
    return check(place, version, [])


def check(place: Place, version: str, sensors_before: list[str]) -> str:
    """What is wrong. Empty: nothing.

    The programs asked here are the ones on trial. Whatever they answer, also what no program should, is a reason to go
    back and never ends the judge.
    """
    try:
        joints = guard(place.run / "guard/watch.sock", version)
    except Refused as refused:
        return str(refused)
    except (OSError, ValueError) as error:
        return f"The safety program does not answer: {error}"
    except Exception as error:
        return f"The safety program gives an answer that nobody understands: {error!r}"
    if not joints and JOINTS in sensors_before:
        return "Not every joint answers, though the servos may have power."
    if not web(place.run / "web/api.sock"):
        return "The web program does not answer."
    if missing := [name for name in sensors_before if name != JOINTS and name not in sensors(place)]:
        return f"These sensors sent data before and send none now: {', '.join(missing)}"
    return ""


class Refused(Exception):
    """The safety program answers properly, but is not the one on trial."""


def guard(path: Path, version: str | None = None) -> bool:
    """Whether every joint answers, or the servos have no power."""
    with Line(path) as line:
        line.send({"t": "hello", "v": 1, "name": "update service"})
        hello, state = line.until("hello"), line.until("state")
    if version is not None and hello.get("release") != number(version):
        raise Refused(f"The safety program is of release {hello.get('release')}.")
    return state["supply"] == "off" or (bool(state["measured"]) and None not in state["measured"])


def web(path: Path) -> bool:
    """Any proper answer counts: without a key it is "Sign in first"."""
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(5)
            sock.connect(str(path))
            sock.sendall(b"GET /api/v1/robot HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            words = sock.recv(64).split()
    except OSError:
        return False
    return len(words) > 1 and words[0].startswith(b"HTTP/1.") and words[1] < b"500"


def sensors(place: Place) -> list[str]:
    """Names of the sensors that deliver something now. robot.json is the description of the running robot."""
    found: list[str] = []
    described: Any = read_json(place.run / "settings/robot.json").get("sensor")
    for sensor in cast(list[Any], described) if isinstance(described, list) else []:
        try:
            with Line(place.run / "sensors" / Path(sensor["socket"]).stem / sensor["socket"], 12) as line:
                line.send({"want": {sensor["kinds"][0]: "raw"}, "wait_ms": 5000})
                if "number" in line.read():
                    found.append(sensor["name"])
        except Exception:  # not there, or not described as we know it: it delivers nothing
            continue
    return found


def remember_sensors(place: Place) -> None:
    """What works now must work with the next release. What is silent now, such as a board without power, need not."""
    present = sensors(place)
    try:
        if guard(place.run / "guard/watch.sock"):
            present.append(JOINTS)
    except Exception:  # the running release may be the broken one
        pass
    write_json(place.host_var / "sensors.json", {"present": present})


class Line:
    """Lines of JSON over a socket file. Raises OSError or ValueError when the other side does not do its part.

    `seconds` are for the whole conversation: a program that sends a byte now and then holds nobody up.
    """

    def __init__(self, path: Path, seconds: float = 5) -> None:
        self._end = time.monotonic() + seconds
        self._sock = socket.socket(socket.AF_UNIX)
        self._sock.settimeout(seconds)
        try:
            self._sock.connect(str(path))
        except OSError:
            self._sock.close()
            raise
        self._come = b""

    def __enter__(self) -> "Line":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._sock.close()

    def send(self, message: dict[str, Any]) -> None:
        self._sock.sendall(json.dumps(message).encode() + b"\n")

    def read(self) -> dict[str, Any]:
        while b"\n" not in self._come:
            if len(self._come) > LONGEST_LINE:
                raise ValueError("the line is too long")
            self._sock.settimeout(self._left())
            piece = self._sock.recv(65536)
            if not piece:
                raise ConnectionError("it closed the connection")
            self._come += piece
        self._left()
        line, _, self._come = self._come.partition(b"\n")
        found: Any = json.loads(line)
        if not isinstance(found, dict):
            raise ValueError("this is no message")
        return cast(dict[str, Any], found)

    def _left(self) -> float:
        left = self._end - time.monotonic()
        if left <= 0:
            raise TimeoutError("no answer in time")
        return left

    def ended(self, seconds: float) -> bool:
        """Reads on, whatever comes, for so long at most. Whether the other side closed the connection meanwhile."""
        end = time.monotonic() + seconds
        try:
            while (left := end - time.monotonic()) > 0:
                self._sock.settimeout(left)
                if not self._sock.recv(65536):
                    return True
        except TimeoutError:
            pass
        except OSError:
            return True
        return False

    def until(self, kind: str) -> dict[str, Any]:
        while (found := self.read()).get("t") != kind:
            pass
        return found


def lock(place: Place) -> Line:
    """Only the guard knows whether a servo holds. The lock ends with this connection, or with the guard."""
    line = None
    try:
        line = Line(place.run / "guard/service.sock")
        line.send({"t": "hello", "v": 1, "name": "update service", "state": False})
        line.send({"t": "lock", "v": 1, "id": 1})
        while (answer := line.until("result")).get("id") != 1:
            pass
    except (OSError, ValueError):
        if line:
            line.close()
        raise Failed("guard_silent") from None
    if not answer.get("ok"):
        line.close()
        raise Failed(answer.get("error") or "motors_on")
    return line
