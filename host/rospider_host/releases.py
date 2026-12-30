"""The releases on the card: which is good, which is on trial, and starting one (ARCHITECTURE.md, 15.1).

`/var/lib/rospider-host/release` says it in a few lines:

    good 1.2.0
    previous 1.1.0
    trial 1.3.0

`trial` becomes `tried` before that release is started, so it starts once. Only a passed check makes it good.
"""

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import sys
from collections.abc import Generator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from rospider_host import HOST
from rospider_host.files import Place, ToolFailed, read_json, remove, run, wall_time, write, write_json

VERSION = re.compile(r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})")
UNIT = re.compile(r"rospider(-[a-z]+)*@?\.(service|socket|target)")
UNITS = "usr/lib/rospider/units"  # in the release
TARGET = "rospider.target"
SIGNED_BY, PURPOSE = "rospider-os", "rospider-os release"


def order(version: str) -> tuple[int, ...]:
    return tuple(int(number) for number in version.split("."))


class Failed(Exception):
    """With a code of the table in rospider_os/errors.py."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code, self.message = code, message


@dataclass(frozen=True)
class Notes:
    good: str = ""
    previous: str = ""
    trial: str = ""  # to be started once
    tried: str = ""  # was started; not yet judged


class Releases:
    def __init__(self, place: Place) -> None:
        self.place = place
        self.folder = place.host_var / "releases"

    # ---- what is on the card

    def notes(self) -> Notes:
        try:
            text = (self.place.host_var / "release").read_text(encoding="ascii")
        except (OSError, UnicodeDecodeError):
            return Notes()
        found = dict(line.split() for line in text.splitlines() if len(line.split()) == 2)
        return Notes(**{k: v for k, v in found.items() if k in Notes.__dataclass_fields__ and VERSION.fullmatch(v)})

    def note(self, notes: Notes) -> None:
        text = "".join(f"{name} {version}\n" for name, version in vars(notes).items() if version)
        write(self.place.host_var / "release", text)

    def file(self, version: str) -> Path:
        return self.folder / f"{version}.squashfs"

    def list(self, version: str) -> dict[str, Any]:
        return read_json(self.folder / f"{version}.list")

    def good_list(self) -> dict[str, Any]:
        return self.list(self.notes().good)

    def running(self) -> str:
        try:
            return (self.place.host_run / "running").read_text(encoding="ascii").strip()
        except OSError:
            return ""

    def on_trial(self) -> bool:
        return (self.place.run / "on-trial").exists()

    def clean(self) -> None:
        """Keeps what the notes name, at most three."""
        keep = set(vars(self.notes()).values()) | {self.running()}
        for file in self.folder.glob("*"):
            if file.stem not in keep:
                file.unlink()

    def last(self, action: str, version: str = "", error: str = "", message: str = "") -> None:
        """What `status` tells about the last action."""
        told = {"action": action, "ok": not error, "version": version, "error": error, "message": message}
        told["time"] = wall_time() or ""
        write_json(self.place.host_var / "last.json", {k: v for k, v in told.items() if v or k == "ok"})
        print(f"{action} {version}: {error or 'done'} {message}".strip())

    @contextlib.contextmanager
    def working(self) -> Generator[None]:
        """One change at a time, and none while a release is on trial."""
        self.place.host_run.mkdir(parents=True, exist_ok=True)
        with (self.place.host_run / "lock").open("ab") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Failed("busy", "Another change of the release is at work.") from None
            notes = self.notes()
            if notes.trial or notes.tried:
                raise Failed("busy", f"Release {notes.trial or notes.tried} is on trial.")
            yield

    # ---- checking a list

    def check_list(self, data: bytes, signature: Path | None, version: str | None = None) -> dict[str, Any]:
        """The signed list, checked. Without a signature only for the administrator's own build."""
        if signature:
            try:
                run("ssh-keygen", "-Y", "verify", "-f", self.place.host_etc / "allowed-signers", "-I", SIGNED_BY,
                    "-n", PURPOSE, "-s", signature, give=data)  # fmt: skip
            except ToolFailed as error:
                raise Failed("bad_signature", str(error)) from None
        try:
            found = json.loads(data)
            types = {"name": str, "version": str, "board": str, "host": int, "size": int, "sha256": str, "made": str}
            if any(type(found.get(key)) is not kind for key, kind in types.items()) or found["name"] != "rospider-os":
                raise ValueError
            if not VERSION.fullmatch(found["version"]) or not re.fullmatch("[0-9a-f]{64}", found["sha256"]):
                raise ValueError
        except (ValueError, AttributeError):
            raise Failed("bad_signature", "The list of the release is damaged.") from None
        board = self.place.settings().get("board")
        if version not in (None, found["version"]) or found["board"] != board:
            raise Failed(
                "bad_signature", f"This is release {found['version']} for {found['board']}, not the one asked for."
            )
        if found["host"] > HOST:
            raise Failed("needs_host")
        return found

    # ---- mounting and starting

    def mount(self, version: str, at: Path) -> None:
        at.mkdir(parents=True, exist_ok=True)
        run("mount", "-t", "squashfs", "-o", "loop,ro,nodev,nosuid", self.file(version), at)

    def unmount(self, at: Path) -> None:
        try:
            run("umount", at)
        except ToolFailed:  # somebody still looks at a file in it
            run("umount", "--lazy", at)

    def settings_mistake(self, version: str) -> str:
        """What the checker of that release says against today's settings. Empty: nothing."""
        at = self.place.host_run / "checked"
        self.mount(version, at)
        try:
            run("systemd-run", "--quiet", "--wait", "--pipe", "--collect", "-p", f"RootDirectory={at}",
                "-p", "MountAPIVFS=yes", "-p", "User=rospider-settings", "-p", "PrivateNetwork=yes",
                "-p", "NoNewPrivileges=yes", "-p", "CapabilityBoundingSet=",
                "-p", "BindReadOnlyPaths=/etc/rospider /var/lib/rospider",
                "/opt/rospider/venv/bin/python", "-m", "rospider_os.settings", "check")  # fmt: skip
        except ToolFailed as error:
            if error.code != 1:
                raise
            return error.said
        finally:
            self.unmount(at)
        return ""

    def start(self, version: str, trial: bool) -> None:
        """Mounts it, links its unit files, and starts its programs without waiting for them."""
        place = self.place
        self.mount(version, place.release)
        write(place.host_run / "running", version + "\n")
        if trial:
            write(place.run / "on-trial", version + "\n")
        else:
            remove(place.run / "on-trial")
        links = place.root / "run/systemd/system"
        links.mkdir(parents=True, exist_ok=True)
        for unit in sorted((place.release / UNITS).iterdir()):
            if UNIT.fullmatch(unit.name):
                (links / unit.name).unlink(missing_ok=True)
                (links / unit.name).symlink_to(unit)
        run("systemctl", "daemon-reload")
        run("systemctl", "start", "--no-block", TARGET)
        if trial:
            run("systemctl", "start", "--no-block", "rospider-trial.service")

    def stop(self) -> None:
        """Waits until every program has ended: the guard may first lay the robot down."""
        links = self.place.root / "run/systemd/system"
        ours = [
            link
            for link in links.glob("rospider*")
            if link.is_symlink() and self.place.release in link.readlink().parents
        ]
        if ours:
            names = [TARGET, *(link.name.replace("@.", "@*.") for link in sorted(ours) if link.name != TARGET)]
            run("systemctl", "stop", *names)
        for link in ours:
            link.unlink()
        if self.running():
            self.unmount(self.place.release)
            remove(self.place.host_run / "running")

    # ---- the ways a release comes into use

    def boot(self) -> int:
        """At the start of the computer: the good release, or once the one on trial."""
        if self.running():
            print(f"Release {self.running()} runs already.")
            return 0
        notes = self.notes()
        if notes.tried:  # power failed, or the computer restarted, before it had passed its check
            self.last(self.trial_action(notes), notes.tried, "trial_failed")
            notes = replace(notes, tried="")
            self.note(notes)
        tries = [(notes.trial, True)] if notes.trial else []
        for version, trial in [*tries, (notes.good, False), (notes.previous, False)]:
            if not version:
                continue
            if trial:
                self.note(replace(notes, trial="", tried=version))
            try:
                self.start(version, trial)
            except (ToolFailed, OSError) as error:
                print(f"Release {version} cannot be started: {error}", file=sys.stderr)
                self.stop()
                if trial:
                    tried = replace(notes, trial="", tried=version)
                    self.last(self.trial_action(tried), version, "trial_failed", f"It cannot be started: {error}")
                    self.note(replace(tried, tried=""))
                continue
            self.clean()
            return 0
        if notes == Notes():  # a new computer; nothing is wrong with it
            print("There is no release on this computer yet. docs/how-to/own-release.md says how to add one.")
            return 0
        print("No release on this computer can be started. SSH works.", file=sys.stderr)
        return 1

    def try_out(self, version: str) -> None:
        """Ends the running programs and starts this release once."""
        notes = replace(self.notes(), trial=version, tried="")
        self.note(notes)
        self.stop()
        self.note(replace(notes, trial="", tried=version))
        try:
            self.start(version, trial=True)
        except (ToolFailed, OSError) as error:
            self.give_up(f"It cannot be started: {error}")

    def trial_action(self, notes: Notes) -> str:
        return "go_back" if notes.tried == notes.previous else "install"

    def accept(self) -> None:
        """The release on trial has passed its check."""
        notes = self.notes()
        action = self.trial_action(notes)
        # Going back leaves no earlier release: the newer one was left for a reason, and can be installed again.
        self.note(Notes(good=notes.tried, previous="" if action == "go_back" else notes.good))
        remove(self.place.run / "on-trial")
        self.last(action, notes.tried)
        self.clean()

    def give_up(self, why: str) -> None:
        """Back to the good release."""
        notes = self.notes()
        self.stop()
        self.note(replace(notes, trial="", tried=""))
        self.last(self.trial_action(notes), notes.tried, "trial_failed", why)
        self.start(notes.good, trial=False)
        self.clean()

    def finish_trial(self) -> None:
        """After the judge itself was ended: without a verdict the release has failed. Changes nothing after one."""
        notes = self.notes()
        if notes.tried:
            self.give_up("Its check was ended before it had a result.")
        elif not self.running():
            self.boot()
        elif self.running() == notes.good:
            remove(self.place.run / "on-trial")

    # ---- for the administrator, over SSH

    def add(self, file: Path) -> str:
        """Puts a release on the card, given its `.list` with the `.squashfs` beside it. Without a signature too:
        whoever is administrator needs no permission of the project for an own build."""
        signature = file.with_name(file.name + ".sig")
        data = file.read_bytes()
        found = self.check_list(data, signature if signature.exists() else None)
        if not signature.exists():
            print("This release is not signed by the project.")
        self.take(file.with_name(f"rospider-os-{found['version']}-{found['board']}.squashfs"), data, found)
        return found["version"]

    def take(self, file: Path, data: bytes, found: dict[str, Any]) -> None:
        """Copies a release into the folder that only the administrator can write, and checks the copy."""
        self.folder.mkdir(parents=True, exist_ok=True)
        own = self.file(found["version"])
        part = own.with_suffix(".part")
        try:
            sum_, size = copy(file, part)
            if (sum_, size) != (found["sha256"], found["size"]):
                raise Failed("bad_signature", "The file does not match the list of the release.")
            write(own.with_suffix(".list"), data)
            part.replace(own)
        except OSError as error:
            raise Failed("no_space" if error.errno == 28 else "internal", str(error)) from None
        finally:
            part.unlink(missing_ok=True)

    def use(self, version: str) -> None:
        """The first release becomes the good one at once; every other goes on trial."""
        if not self.file(version).exists():
            raise Failed("no_previous", f"Release {version} is not on this computer. Add it first.")
        with self.working():
            good = self.notes().good
            if version == good:
                raise Failed("not_newer", f"Release {version} is the good one already.")
            if good:
                self.try_out(version)
            else:
                self.note(Notes(good=version))
                self.start(version, trial=False)


def copy(source: Path, to: Path) -> tuple[str, int]:
    """SHA-256 and size of what was written, which may not be what somebody else can still change in `source`."""
    digest = hashlib.sha256()
    file = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(file, "rb") as old, to.open("wb") as new:
        while piece := old.read(1 << 20):
            digest.update(piece)
            new.write(piece)
        new.flush()
        os.fsync(new.fileno())
        return digest.hexdigest(), new.tell()


def free(folder: Path) -> int:
    return shutil.disk_usage(folder).free
