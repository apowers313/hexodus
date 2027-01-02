"""The update service: one request from the web program, one answer (ARCHITECTURE.md, 15.1).

systemd accepts the connection and starts this program for it, with the connection as standard input. An action is
answered as soon as it is accepted; then the connection closes and the work goes on. A lock file lets one action work at
a time, and tells `status` whether one does.
"""

import contextlib
import fcntl
import json
import os
import pwd
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, cast

from rospider_host import HOST, origin, trial
from rospider_host.files import Failed, Place, ToolFailed, read_json, run, write_json
from rospider_host.releases import SIGNED, Releases, copy, free, order

LONGEST_REQUEST = 200
LONGEST_LIST = 65536
ROOTS_WITHIN = 60  # seconds for new keys of Sigstore; without them the last ones do
OFF_BEGINS = 60  # seconds: Ubuntu lets a program hold a shutdown back for 30 (InhibitDelayMaxSec)
LONGEST_LOG = 50 * 1024 * 1024
NOT_FOUND, CANNOT_WRITE = 22, 23  # exit codes of curl
NOT_THERE = "The release page has no such release for this robot's computer."
SPARE = 500 * 1000 * 1000  # stays free on the card
REQUESTS: dict[str, set[str]] = {
    name: {"t"} for name in ("status", "check", "go_back", "restart", "power_off", "logs")
} | {"install": {"t", "version"}}
# The services of each part of the log. What is none of these is the system.
PARTS = {
    "camera": "rospider-camera",
    "lidar": "rospider-lidar",
    "walking": "rospider-motion",
    "safety": "rospider-guard",
    "website": "rospider-web",
    "recorder": "rospider-recorder",
    "wifi": "rospider-network",
}
# The system check is made at the start by the web program: its lines are among those of `system`.
SYSTEM = [
    "rospider.target",
    "rospider-web.service",
    *(f"rospider-{name}*" for name in ("firewall", "name", "setup", "settings", "trial", "update", "mcp", "ros")),
]
# With `lines` the request `logs` is for some lines only.
SOME_LINES = {
    "lines": re.compile("[1-9][0-9]?|[1-4][0-9][0-9]|500"),
    "before": re.compile("[1-9][0-9]{0,16}"),  # microseconds since 1970
    "part": re.compile("|".join([*PARTS, "system"])),
}
LONGEST_TEXT = 1000  # letters of a line; the download has all of them
UNPRINTABLE = re.compile("[\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069\ud800-\udfff]")


def main(place: Place) -> int:
    with socket.socket(fileno=os.dup(0)) as sock:
        return Service(place, sock).serve()


def understand(line: bytes) -> dict[str, str]:
    found: dict[str, Any] = {}
    try:
        found = json.loads(line)
        kind = found["t"]
        right = all(type(value) is str for value in found.values())
        if kind == "logs" and "lines" in found:
            right = right and all(SOME_LINES[key].fullmatch(found[key]) for key in found.keys() - {"t"})
        else:
            right = right and found.keys() == REQUESTS[kind]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        right = False
    if not right or ("version" in found and not SIGNED.fullmatch(found["version"])):
        raise Failed("bad_message")
    return found


def _log_line(entry: dict[str, Any]) -> dict[str, Any]:
    unit = str(entry.get("UNIT") or entry.get("_SYSTEMD_UNIT") or "")  # UNIT: systemd tells something about it
    message = entry.get("MESSAGE")
    if isinstance(message, list):  # journalctl gives bytes when one of them is no plain letter
        message = bytes(cast("list[int]", message)).decode("utf-8", "replace")
    text = "(This line is too long to show here.)" if message is None else UNPRINTABLE.sub("", str(message))
    part = next((part for part, name in PARTS.items() if unit == f"{name}.service"), "system")
    return {"time": int(entry["__REALTIME_TIMESTAMP"]), "part": part, "text": text[:LONGEST_TEXT]}


class Service:
    def __init__(self, place: Place, sock: socket.socket) -> None:
        self.place, self.sock = place, sock
        self.releases = Releases(place)
        self._guard: trial.Line | None = None

    def serve(self) -> int:
        self.sock.settimeout(5)
        try:
            request = understand(self._line())
        except (OSError, Failed):
            self._answer({"t": "result", "ok": False, "error": "bad_message"})
            return 0
        kind = request["t"]
        try:
            if kind == "status":
                self._answer(self.status())
            elif "lines" in request:
                self._log_lines(**{key: value for key, value in request.items() if key != "t"})
            elif kind == "logs":
                self._logs()
            else:
                self._act(kind, request.get("version", ""))
        except Failed as failed:
            self._refuse(failed)
        except (ToolFailed, OSError) as error:
            print(repr(error), file=sys.stderr)
            self._refuse(Failed("internal", str(error)))
        return 0

    def _line(self) -> bytes:
        data = b""
        while b"\n" not in data:
            if len(data) > LONGEST_REQUEST:
                raise Failed("bad_message")
            piece = self.sock.recv(LONGEST_REQUEST + 1)
            if not piece:
                raise Failed("bad_message")
            data += piece
        line = data.partition(b"\n")[0]
        if len(line) >= LONGEST_REQUEST:
            raise Failed("bad_message")
        return line

    def _answer(self, message: dict[str, Any]) -> None:
        with contextlib.suppress(OSError):  # whoever asked has gone; what was accepted is done all the same
            self.sock.sendall(json.dumps(message).encode() + b"\n")

    def _refuse(self, failed: Failed) -> None:
        told = {"t": "result", "ok": False, "error": failed.code}
        self._answer({**told, "message": failed.message} if failed.message else told)

    def _accept(self) -> None:
        self._answer({"t": "result", "ok": True})
        # systemd gave us this connection as standard input too: closing ours alone would leave it open.
        with contextlib.suppress(OSError):
            self.sock.shutdown(socket.SHUT_RDWR)
        self.sock.close()

    # ---- without changing anything

    def status(self) -> dict[str, Any]:
        notes, var = self.releases.notes(), self.place.host_var
        running = self.releases.running() or notes.good
        found: dict[str, Any] = {
            "t": "status",
            "ok": True,
            "running": running,
            "good": notes.good or running,
            "host": HOST,
        }
        if comes_from := self.releases.origin(running):
            found["origin"] = comes_from
        if system := read_json(self.place.host_etc / "system.json"):  # written by card/put-on-spare
            found["system"] = system
        if notes.previous:
            found["previous"] = notes.previous
            if comes_from := self.releases.origin(notes.previous):
                found["previous_origin"] = comes_from
        if newest := read_json(var / "newest.json"):
            found["newest"] = newest
        if last := read_json(var / "last.json"):
            found["last"] = last
        if trying := notes.trial or notes.tried:
            found |= {"trial": trying, "doing": self.releases.trial_action(notes), "step": "on_trial"}
        if self._busy():
            found |= read_json(self.place.host_run / "doing.json")
        return found

    def _busy(self) -> bool:
        try:
            with (self.place.host_run / "lock").open("rb") as file:
                fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except FileNotFoundError:
            return False
        except BlockingIOError:
            return True
        return False

    def _logs(self) -> None:
        """Of our programs, and of what the board adds. The newest lines, when there are too many."""
        with tempfile.TemporaryFile(dir=self.place.host_run) as file:
            command = [
                "journalctl",
                "--no-pager",
                "-o",
                "short-iso",
                "--since",
                "-7d",
                *self._units("rospider*"),
                "-n",
                "400000",
            ]
            subprocess.run(command, stdout=file, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, check=False)
            size = file.tell()
            if size > LONGEST_LOG:
                file.seek(size - LONGEST_LOG)
                file.readline()
            else:
                file.seek(0)
            self._answer({"t": "result", "ok": True, "bytes": size - file.tell()})
            self.sock.settimeout(60)
            try:
                while piece := file.read(65536):
                    self.sock.sendall(piece)
            except OSError:
                pass  # the reader has gone

    def _units(self, *ours: str) -> list[str]:
        return [word for unit in (*ours, *self.place.settings().get("services", [])) for word in ("-u", unit)]

    def _log_lines(self, lines: str, before: str = "", part: str = "") -> None:
        """The newest lines, or the newest before a time, one JSON object each. Work and answer stay small however
        long the log is: nothing older than these lines is read."""
        command = ["journalctl", "--no-pager", "-q", "-r", "-o", "json", "--output-fields=MESSAGE,UNIT,_SYSTEMD_UNIT"]
        if part in PARTS:
            command += ["-u", f"{PARTS[part]}.service"]
        else:
            command += self._units(*(SYSTEM if part else ["rospider*"]))

        def read(*which: str) -> list[dict[str, Any]]:
            done = subprocess.run([*command, *which], capture_output=True, stdin=subprocess.DEVNULL, check=False)
            return [_log_line(json.loads(entry)) for entry in done.stdout.splitlines()]

        def at(time: int) -> str:
            return "@{}.{:06}".format(*divmod(time, 10**6))

        found = read("-n", lines, "--since", "-7d", *(("--until", at(int(before) - 1)) if before else ()))
        if len(found) == int(lines) and found[0]["time"] == found[-1]["time"]:
            # Lines written at once have one time, and who reads on asks for what is before it. So these come whole,
            # even when they are more than asked for.
            found = read("--since", at(found[0]["time"]), "--until", at(found[0]["time"]))
        text = b"".join(json.dumps(line).encode() + b"\n" for line in found)
        self._answer({"t": "result", "ok": True, "bytes": len(text)})
        with contextlib.suppress(OSError):  # the reader has gone
            self.sock.sendall(text)

    # ---- actions

    def _act(self, kind: str, version: str) -> None:
        with self.releases.working():
            self._doing(kind)
            try:
                match kind:
                    case "check":
                        self._check()
                    case "install":
                        self._install(version)
                    case "go_back":
                        self._go_back()
                    case "restart":
                        self._restart()
                    case _:
                        self._power_off()
            finally:
                if self._guard:
                    self._guard.close()
                (self.place.host_run / "doing.json").unlink(missing_ok=True)

    def _doing(self, kind: str, step: str = "") -> None:
        write_json(self.place.host_run / "doing.json", {"doing": kind, **({"step": step} if step else {})})

    def _lock_guard(self) -> None:
        self._guard = trial.lock(self.place)

    def _later(self, action: str, version: str, failed: Exception) -> None:
        """A failure after the answer: told by the next `status`."""
        code = failed.code if isinstance(failed, Failed) else "internal"
        message = failed.message if isinstance(failed, Failed) else str(failed)
        self.releases.last(action, version, code, message)

    def _check(self) -> None:
        self._accept()
        try:
            self._renew_roots()
            found, _, comes_from = self._fetch_list(None)
        except (Failed, ToolFailed, OSError) as error:
            self._later("check", "", error)
            return
        notes = found.get("notes")
        newest = {"version": found["version"], "notes": notes if isinstance(notes, str) else "", "host": found["host"]}
        newest["origin"] = comes_from
        write_json(self.place.host_var / "newest.json", newest)
        self.releases.last("check")

    def _install(self, version: str) -> None:
        highest = self.releases.highest()  # a signed release may repair a hole of the ones below it
        if version in (self.releases.notes().good, self.releases.running()):
            raise Failed("not_newer")
        if highest and order(version) < order(highest):
            raise Failed("not_newer", f"This robot had release {highest} already. An older one may have known holes.")
        self._lock_guard()
        self._doing("install", "fetching")
        found, data, comes_from = self._fetch_list(version)
        if free(self.place.host_var) < 2 * found["size"] + SPARE:
            raise Failed("no_space")
        self._accept()
        try:
            name = f"rospider-os-{version}-{found['board']}.squashfs"
            with self._incoming() as folder:
                file = self._fetch(f"download/v{version}/{name}", folder, found["size"])
                self._doing("install", "checking")
                self.releases.take(file, data, found, comes_from)
            if mistake := self.releases.settings_mistake(version):
                raise Failed("settings_refused", mistake)
            trial.remember_sensors(self.place)
            self._doing("install", "starting")
            self.releases.try_out(version, anew=True)
        except (Failed, ToolFailed, OSError) as error:
            self._later("install", version, error)
            self.releases.clean()

    def _go_back(self) -> None:
        version = self.releases.notes().previous
        if not version or not self.releases.file(version).exists():
            raise Failed("no_previous")
        self._lock_guard()
        self._doing("go_back", "checking")
        if mistake := self.releases.settings_mistake(version):
            raise Failed("settings_refused", mistake)
        self._accept()
        try:
            trial.remember_sensors(self.place)
            self._doing("go_back", "starting")
            self.releases.try_out(version)
        except (ToolFailed, OSError) as error:
            self._later("go_back", version, error)

    def _restart(self) -> None:
        self._lock_guard()
        self._accept()
        try:
            self.releases.stop()
            if self.releases.boot():
                raise Failed("internal", "No release on this computer can be started.")
        except (Failed, ToolFailed, OSError) as error:
            self._later("restart", "", error)
        else:
            self.releases.last("restart", self.releases.running())

    def _power_off(self) -> None:
        self._lock_guard()
        self._accept()
        try:
            run("systemctl", "poweroff", "--no-block")
            # That only queued it. Until the guard ends this connection keeps everybody from arming; systemd ends this
            # service after the guard (Before= in rospider-update@.service).
            while self._guard and not self._guard.ended(OFF_BEGINS):
                asked = ["systemctl", "is-system-running"]
                done = subprocess.run(asked, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)
                if done.stdout.strip() in ("running", "degraded", "starting"):  # no answer proves nothing
                    raise Failed("internal", "The computer did not begin to shut down.")
        except (Failed, ToolFailed, OSError) as error:
            self._later("power_off", "", error)

    # ---- fetching

    def _renew_roots(self) -> None:
        """A safety net: the keys of Sigstore change rarely, and what was signed before a change stays valid."""
        with self._incoming() as folder:
            try:
                done = self._as_fetcher(
                    [str(self.place.lib / "gh"), "attestation", "trusted-root"], folder, ROOTS_WITHIN
                )
            except (OSError, subprocess.TimeoutExpired) as error:
                print(f"New keys of Sigstore were not fetched: {error}", file=sys.stderr)
                return
        origin.renew(self.place, done.stdout if done.returncode == 0 else "")

    def _fetch_list(self, version: str | None) -> tuple[dict[str, Any], bytes, dict[str, Any]]:
        """The list, the same as it was signed, and where it comes from."""
        name = f"rospider-os-{self.place.settings().get('board')}.list"
        where = f"download/v{version}" if version else "latest/download"
        with self._incoming() as folder:
            data = self._small(self._fetch(f"{where}/{name}", folder, LONGEST_LIST))
            bundle = None
            try:
                bundle = self._small(self._fetch(f"{where}/{name}{origin.BUNDLE}", folder, LONGEST_LIST))
            except Failed as failed:
                if failed.message != NOT_THERE:
                    raise
            found, comes_from = self.releases.check_list(data, bundle, version)
            return found, data, comes_from

    def _small(self, file: Path) -> bytes:
        """A copy, because the account that downloads can change its own files at any time, also into a link."""
        own = self.place.host_run / "fetched"
        copy(file, own)
        return own.read_bytes()

    def _incoming(self) -> tempfile.TemporaryDirectory[str]:
        """A folder of the account that downloads. It can write nowhere else."""
        self.place.fetched.mkdir(mode=0o711, parents=True, exist_ok=True)
        for left in self.place.fetched.iterdir():  # by a download that a power cut or a kill ended
            shutil.rmtree(left)
        folder = tempfile.TemporaryDirectory(dir=self.place.fetched)
        if os.geteuid() == 0:
            account = pwd.getpwnam("rospider-fetch")
            os.chown(folder.name, account.pw_uid, account.pw_gid)
        return folder

    def _as_fetcher(
        self, command: list[str], folder: str, within: float | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Whatever speaks with the internet has no rights here but to this folder."""
        account = "rospider-fetch" if os.geteuid() == 0 else None
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
            env={"PATH": os.defpath, "HOME": folder, "GH_TELEMETRY": "false"},
            user=account,
            group=account,
            extra_groups=[] if account else None,
            timeout=within,
        )

    def _fetch(self, what: str, folder: str, largest: int) -> Path:
        page = (self.place.host_etc / "release-page").read_text(encoding="ascii").strip().rstrip("/")
        if not re.match("https?://", page):
            raise Failed("internal", "The file release-page on the host names no address.")
        file = Path(folder) / what.rpartition("/")[2]
        scheme = page.partition(":")[0]
        command = ["curl", "--silent", "--show-error", "--fail", "--location", "--proto", f"={scheme}",
            "--proto-redir", f"={scheme}", "--connect-timeout", "15", "--speed-time", "60", "--speed-limit", "1000",
            "--max-filesize", str(largest), "--output", str(file), f"{page}/{what}"]  # fmt: skip
        done = self._as_fetcher(command, folder)
        if done.returncode:
            said = done.stderr.strip()[:300]
            print(said, file=sys.stderr)
            if done.returncode == CANNOT_WRITE:
                raise Failed("internal", said)
            raise Failed("no_internet", NOT_THERE if done.returncode == NOT_FOUND else "")
        return file
