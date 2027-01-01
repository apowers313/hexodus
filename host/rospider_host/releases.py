"""The releases on the card: which is good, which is on trial, and starting one (ARCHITECTURE.md, 15.1).

`/var/lib/rospider-host/release` says it in a few lines:

    good 1.2.0
    previous 1.1.0
    trial 1.3.0
    highest 1.2.0

`trial` becomes `tried` before that release is started, so it starts once. Only a passed check makes it good.
`highest` is the highest signed release that was ever good here: the web program can install none below it.

An own build of 1.3.0 is called 1.3.0-own.3f2a91c0, with the beginning of its checksum, so it never passes for the
signed one. Beside each release, NAME.squashfs, lie its list, NAME.list, and where it comes from, NAME.origin.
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
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from rospider_host import HOST, origin
from rospider_host.files import (
    Failed,
    Place,
    ToolFailed,
    read_json,
    remove,
    run,
    sync_folder,
    wall_time,
    write,
    write_json,
)

SIGNED = re.compile(r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})")
OWN = "-own."
VERSION = re.compile(rf"{SIGNED.pattern}({re.escape(OWN)}[0-9a-f]{{8}})?")
BY = re.compile(r"[ -~]{1,100}")  # who put an own build here
RELEASE, SYSTEM = "rospider-os", "hexodus-system"  # what a list is about. One workflow signs both
UNIT = re.compile(r"rospider(-[a-z]+)*@?\.(service|socket|target)")
UNITS = "usr/lib/rospider/units"  # in the release
TARGET = "rospider.target"
NO_SIGNATURE = "This release is not signed, so nobody can tell who built it. Nothing was installed."


def number(version: str) -> str:
    """What the programs of the release call themselves: they do not know whether somebody signed them."""
    return version.partition(OWN)[0]


def order(version: str) -> tuple[int, ...]:
    """A signed release comes after an own build of the same number."""
    return *(int(part) for part in number(version).split(".")), OWN not in version


@dataclass(frozen=True)
class Notes:
    good: str = ""
    previous: str = ""
    trial: str = ""  # to be started once
    tried: str = ""  # was started; not yet judged
    highest: str = field(default="", compare=False)  # no release that is there, but a limit
    anew: str = field(default="", compare=False)  # the previous one, on trial because somebody installs it again

    def names(self) -> set[str]:
        return {self.good, self.previous, self.trial, self.tried} - {""}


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

    def origin(self, version: str) -> dict[str, Any]:
        """Where it comes from. Empty when nobody noted it: it came before this was recorded."""
        found = read_json(self.folder / f"{version}.origin")
        fits = found.pop("sha256", "") == self.list(version).get("sha256")
        return found if fits and found.get("signed") is (OWN not in version) else {}

    def limits(self, version: str) -> bool:
        """Whether the page may install nothing below it: any but an own build, also from before origins were noted."""
        return bool(version) and self.origin(version).get("signed", OWN not in version)

    def highest(self) -> str:
        notes = self.notes()
        good = {version for version in (notes.good, notes.previous) if self.limits(version)}
        return max((good | {notes.highest}) - {""}, key=order, default="")

    def mark_good(self, version: str, previous: str = "") -> None:
        signed = {version} if self.limits(version) else set[str]()
        highest = max((signed | {self.highest()}) - {""}, key=order, default="")
        self.note(Notes(good=version, previous=previous, highest=highest))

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
        keep = self.notes().names() | {self.running()}
        for file in self.folder.glob("*"):
            if file.stem not in keep:
                with contextlib.suppress(OSError):  # a card that takes nothing any more
                    file.unlink()

    def last(self, action: str, version: str = "", error: str = "", message: str = "") -> None:
        """What `status` tells about the last action."""
        told = {"action": action, "ok": not error, "version": version, "error": error, "message": message}
        told["time"] = wall_time() or ""
        try:
            write_json(self.place.host_var / "last.json", {k: v for k, v in told.items() if v or k == "ok"})
        except OSError as failed:  # a card that takes nothing is no reason to start nothing
            print(f"The result cannot be written: {failed}", file=sys.stderr)
        print(f"{action} {version}: {error or 'done'} {message}".strip())

    @contextlib.contextmanager
    def alone(self, wait: bool = True) -> Generator[None]:
        """One change at a time. The end of a trial waits for its turn; a request does not."""
        self.place.host_run.mkdir(parents=True, exist_ok=True)
        with (self.place.host_run / "lock").open("ab") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            except BlockingIOError:
                raise Failed("busy", "Another change of the release is at work.") from None
            yield

    @contextlib.contextmanager
    def working(self) -> Generator[None]:
        """For a request: refused while another works, and while a release is on trial."""
        with self.alone(wait=False):
            notes = self.notes()
            if notes.trial or notes.tried:
                raise Failed("busy", f"Release {notes.trial or notes.tried} is on trial.")
            yield

    # ---- checking a list

    def check_list(
        self,
        data: bytes,
        bundle: bytes | None,
        version: str | None = None,
        own: dict[str, Any] | None = None,
        name: str = RELEASE,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """The list of a release, and where it comes from. Refused unless the project has signed it for this version.

        `own`: the administrator says so in so many words, and who that is. Then no signature is asked for.
        """
        try:
            found = json.loads(data)
            types = {"name": str, "version": str, "board": str, "host": int, "size": int, "sha256": str, "made": str}
            if any(type(found.get(key)) is not kind for key, kind in types.items()) or found["name"] != name:
                raise ValueError
            if not SIGNED.fullmatch(found["version"]) or not re.fullmatch("[0-9a-f]{64}", found["sha256"]):
                raise ValueError
        except (ValueError, AttributeError):
            raise Failed("bad_signature", "The list of the release is damaged.") from None
        if own is None:
            if bundle is None:
                raise Failed("bad_signature", NO_SIGNATURE)
            own = origin.check(self.place, data, bundle, str(found.get("repository", "")), found["version"])
        board = self.place.settings().get("board")
        if version not in (None, found["version"]) or found["board"] != board:
            raise Failed(
                "bad_signature", f"This is release {found['version']} for {found['board']}, not the one asked for."
            )
        if found["host"] > HOST and name == RELEASE:  # a system brings its own
            raise Failed("needs_host")
        return found, own

    # ---- mounting and starting

    def mount(self, version: str, at: Path) -> None:
        at.mkdir(parents=True, exist_ok=True)
        self.unmount(at)  # what somebody left who was killed
        run("mount", "-t", "squashfs", "-o", "loop,ro,nodev,nosuid", self.file(version), at)

    def unmount(self, at: Path) -> None:
        try:
            run("mountpoint", "--quiet", at)
        except ToolFailed:
            return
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
        """Mounts it, links its unit files, and starts its programs without waiting for them.

        It counts as running when all that is done: who finds less after somebody was killed begins again.
        """
        place = self.place
        self.mount(version, place.release)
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
        write(place.host_run / "running", version + "\n")
        if trial:
            run("systemctl", "start", "--no-block", "rospider-trial.service")

    def stop(self) -> None:
        """Waits until every program has ended: the guard may first lay the robot down."""
        remove(self.place.host_run / "running")
        links = self.place.root / "run/systemd/system"
        ours = [
            link
            for link in links.glob("rospider*")
            if link.is_symlink() and self.place.release in link.readlink().parents
        ]
        if ours:
            names = [TARGET, *(link.name.replace("@.", "@*.") for link in sorted(ours) if link.name != TARGET)]
            try:
                run("systemctl", "stop", *names)
            except ToolFailed as error:  # whatever is to run next is still to be started
                print(error, file=sys.stderr)
        for link in ours:
            link.unlink()
        self.unmount(self.place.release)

    # ---- the ways a release comes into use

    def boot(self) -> int:
        """At the start of the computer: the good release, or once the one on trial."""
        if self.running():
            print(f"Release {self.running()} runs already.")
            return 0
        notes = self.notes()
        if notes.tried:  # power failed, or the computer restarted, before it had passed its check
            notes = self.failed(notes, "The robot was switched off or restarted before its check was done. Try again.")
        if not notes.good:  # new, or the file was lost: a release that is there is better than none
            notes = self.found()
            if notes.good:
                print(f"Nothing says which release is the good one. The newest is taken: {notes.good}")
                with contextlib.suppress(OSError):  # then the next start finds the same once more
                    self.note(notes)
        tries = [(notes.trial, True)] if notes.trial else []
        for version, trial in [*tries, (notes.good, False), (notes.previous, False)]:
            if not version:
                continue
            try:
                if trial:  # only when that can be noted: it must not start twice
                    self.note(replace(notes, trial="", tried=version))
                self.start(version, trial)
            except (ToolFailed, OSError) as error:
                print(f"Release {version} cannot be started: {error}", file=sys.stderr)
                self.stop()
                if trial:
                    self.failed(notes, f"It cannot be started: {error}")
                continue
            self.clean()
            return 0
        if notes == Notes():  # a new computer; nothing is wrong with it
            print("There is no release on this computer yet. docs/how-to/own-release.md says how to add one.")
            return 0
        print("No release on this computer can be started. SSH works.", file=sys.stderr)
        return 1

    def found(self) -> Notes:
        """The newest complete releases on the card, for when nothing says which one is good."""
        there = [file.stem for file in self.folder.glob("*.squashfs") if VERSION.fullmatch(file.stem)]
        newest = sorted((v for v in there if self.list(v)), key=order, reverse=True)
        signed = [version for version in newest if self.limits(version)]
        return Notes(*newest[:2], highest=signed[0] if signed else "")

    def try_out(self, version: str, anew: bool = False) -> None:
        """Ends the running programs and starts this release once. `anew`: also the previous one is an update then."""
        notes = replace(self.notes(), trial=version, tried="", anew=version if anew else "")
        self.note(notes)
        try:
            self.stop()
            self.note(replace(notes, trial="", tried=version))
            self.start(version, trial=True)
        except (ToolFailed, OSError) as error:
            self.give_up(f"It cannot be started: {error}")

    def trial_action(self, notes: Notes) -> str:
        return "go_back" if (notes.tried or notes.trial) == notes.previous != notes.anew else "install"

    def failed(self, notes: Notes, why: str = "") -> Notes:
        """The trial is over. First the result, so that a power cut between the two loses nothing."""
        self.last(self.trial_action(notes), notes.tried or notes.trial, "trial_failed", why)
        after = replace(notes, trial="", tried="", anew="")
        try:
            self.note(after)
        except OSError as error:  # then this is said and done once more at the next start
            print(f"The end of the trial cannot be written: {error}", file=sys.stderr)
        return after

    def accept(self) -> None:
        """The release on trial has passed its check."""
        notes = self.notes()
        if not notes.tried:
            return  # somebody else has ended the trial
        action = self.trial_action(notes)
        self.last(action, notes.tried)
        # Going back leaves no earlier release: the newer one was left for a reason, and can be installed again.
        self.mark_good(notes.tried, "" if action == "go_back" else notes.good)
        remove(self.place.run / "on-trial")
        self.clean()

    def give_up(self, why: str) -> None:
        """Back to the good release."""
        notes = self.notes()
        if notes.trial or notes.tried:
            self.failed(notes, why)
            self.stop()
            self.boot()

    def finish_trial(self) -> None:
        """After the judge or the update service was ended: whatever it left half done is brought to an end.

        Without a verdict the release has failed. Changes nothing when nothing is left to do.
        """
        with self.alone():
            notes, running = self.notes(), self.running()
            if notes.trial or notes.tried:
                if not self.judged():
                    self.give_up("Its check was ended before it had a result.")
            elif not running or (self.on_trial() and running != notes.good):
                self.stop()
                self.boot()
            elif running == notes.good:
                remove(self.place.run / "on-trial")

    def judged(self) -> bool:
        """Whether the judge is at work: then the end of an update service means nothing."""
        try:
            run("systemctl", "is-active", "--quiet", "rospider-trial.service")
        except ToolFailed:
            return False
        return True

    # ---- for the administrator, over SSH

    def add(self, file: Path, unsigned_by: str = "") -> str:
        """Puts a release on the card, given its `.list` with the `.squashfs` and the signature beside it. Returns its
        name. `unsigned_by`: an own build, and who brings it. Then a signature is not looked at."""
        data, found, comes_from = self._read(file, unsigned_by, RELEASE)
        return self.take(beside(file, found), data, found, comes_from)

    def check_system(self, file: Path, unsigned_by: str = "") -> tuple[Path, dict[str, Any]]:
        """The packed system that this `.list` is about, and its number and origin. For card/put-on-spare."""
        _, found, comes_from = self._read(file, unsigned_by, SYSTEM)
        packed = beside(file, found)
        with packed.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != found["sha256"]:
                raise Failed("bad_signature", "The packed system does not match its list.")
        return packed, {"version": name_of(found, comes_from), "origin": comes_from}

    def _read(self, file: Path, unsigned_by: str, name: str) -> tuple[bytes, dict[str, Any], dict[str, Any]]:
        bundle, own = file.with_name(file.name + origin.BUNDLE), None
        if unsigned_by:
            if not BY.fullmatch(unsigned_by):
                raise Failed("bad_message", "Who brings it is told in at most 100 plain letters and signs.")
            own = {"signed": False, "by": unsigned_by} | ({"time": now} if (now := wall_time()) else {})
        data = file.read_bytes()
        found, comes_from = self.check_list(data, bundle.read_bytes() if bundle.exists() else None, own=own, name=name)
        return data, found, comes_from

    def take(self, file: Path, data: bytes, found: dict[str, Any], comes_from: dict[str, Any]) -> str:
        """Copies a release into the folder that only the administrator can write, and checks the copy."""
        version = name_of(found, comes_from)
        own, another = self.file(version), found["sha256"] != self.list(version).get("sha256")
        # Laid over it, another build would start at the next switching on, without a trial and without a way back.
        if own.exists() and another and version in self.notes().names() | {self.running()}:
            raise Failed("not_newer", f"Another build of {version} is in use on this robot, and is not replaced.")
        self.folder.mkdir(parents=True, exist_ok=True)
        part = own.with_name(f"{version}.part")
        try:
            sum_, size = copy(file, part)
            if (sum_, size) != (found["sha256"], found["size"]):
                raise Failed("bad_signature", "The file does not match the list of the release.")
            if another:
                remove(own)  # or a power cut would leave it with the list and the origin of this one
            write(self.folder / f"{version}.list", data)
            write_json(self.folder / f"{version}.origin", comes_from | {"sha256": sum_})
            part.replace(own)
            sync_folder(self.folder)
        except OSError as error:
            raise Failed("no_space" if error.errno == 28 else "internal", str(error)) from None
        finally:
            part.unlink(missing_ok=True)
        return version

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
                self.mark_good(version)
                self.start(version, trial=False)


def beside(file: Path, found: dict[str, Any]) -> Path:
    """The large file that this list is about."""
    return file.with_name(f"{found['name']}-{found['version']}-{found['board']}.squashfs")


def name_of(found: dict[str, Any], comes_from: dict[str, Any]) -> str:
    return found["version"] + ("" if comes_from["signed"] else OWN + found["sha256"][:8])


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
