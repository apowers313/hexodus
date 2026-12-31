"""Where the host's files are, writing them whole even when power fails, and running the host's tools."""

import contextlib
import ctypes
import json
import os
import pwd
import re
import secrets
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

TIME_ERROR = 5
BOOT = Path("/proc/sys/kernel/random/boot_id")  # another one at every start of the computer


class Place:
    """All folders, below `root`. Tests give a folder of their own; on a robot it is /."""

    def __init__(self, root: Path = Path("/")) -> None:
        self.root = root
        self.etc = root / "etc/rospider"  # the owner's files; secrets/ in it
        self.run = root / "run/rospider"  # what the programs of the release read; each has a folder of its own in it
        self.host_etc = root / "etc/rospider-host"  # host.json, release-page
        self.lib = root / "usr/lib/rospider-host"  # this package, gh, and whose releases are taken
        self.host_run = root / "run/rospider-host"  # in memory, only for the administrator
        self.host_var = root / "var/lib/rospider-host"  # releases, and what the setup file set
        self.fetched = root / "var/lib/rospider-fetch"  # downloads; the one place that rospider-fetch can reach
        self.secrets = self.etc / "secrets"
        self.release = self.run / "release"  # where the running release is mounted

    def settings(self) -> dict[str, Any]:
        """host.json, written by host/install: `board`, `card` (true: it has the partition of the setup file),
        `owner` (the account of the owner), `wifi` (interface)."""
        return read_json(self.host_etc / "host.json")


def read_json(path: Path) -> dict[str, Any]:
    """Empty when the file is missing or damaged: every reader has a default for what is not there."""
    try:
        found: Any = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}
    return cast(dict[str, Any], found) if isinstance(found, dict) else {}


def write(path: Path, content: str | bytes, mode: int = 0o644, owner: str | None = None) -> bool:
    """In one step, and on the card when it returns. False when the file held the same already.

    Safe in folders where others may create files: a link somebody laid there is replaced, never followed. The new file
    names the start of the computer it belongs to, so that what a power cut left of an earlier one goes: it may hold a
    password or a key.
    """
    start = BOOT.read_text()[:8]
    half = re.compile(rf"\.{re.escape(path.name)}\.([0-9a-f]{{8}})(-[0-9a-f]{{8}})?")
    for old in path.parent.glob(".*"):
        if (left := half.fullmatch(old.name)) and left[1] != start:
            with contextlib.suppress(OSError):  # then it goes another time
                old.unlink()
    data = content.encode() if isinstance(content, str) else content
    account = pwd.getpwnam(owner) if owner and os.geteuid() == 0 else None
    try:
        now = path.lstat()
        same = not path.is_symlink() and now.st_mode & 0o777 == mode and path.read_bytes() == data
        if same and (account is None or now.st_uid == account.pw_uid):
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f".{path.name}.{start}-{secrets.token_hex(4)}")
    file = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(file, "wb") as stream:
            if account:
                os.fchown(file, account.pw_uid, account.pw_gid)
            stream.write(data)
            stream.flush()
            os.fsync(file)
            new.replace(path)
            os.fsync(file)  # on FAT the entry under the new name says only now where the file lies
    except BaseException:
        new.unlink(missing_ok=True)
        raise
    sync_folder(path.parent)
    return True


def write_json(path: Path, content: dict[str, Any], mode: int = 0o644) -> bool:
    return write(path, json.dumps(content) + "\n", mode)


def remove(path: Path) -> None:
    if path.exists() or path.is_symlink():
        path.unlink()
        sync_folder(path.parent)


def sync_folder(folder: Path) -> None:
    file = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(file)
    finally:
        os.close(file)


class Failed(Exception):
    """With a code of the table in rospider_os/errors.py."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code, self.message = code, message


class ToolFailed(Exception):
    """A tool of the host ended with an error: its exit code, and what it complained about."""

    def __init__(self, tool: str, said: str, code: int = -1) -> None:
        super().__init__(f"{tool}: {said}")
        self.said, self.code = said, code


def run(*command: str | Path, give: str | bytes | None = None, env: dict[str, str] | None = None) -> str:
    """Runs a tool and returns what it printed. Raises ToolFailed with what it complained about."""
    data = give.encode() if isinstance(give, str) else give or b""
    try:
        done = subprocess.run(command, input=data, capture_output=True, check=False, env=env)
    except OSError as error:
        raise ToolFailed(str(command[0]), f"cannot be started: {error.strerror}") from None
    if done.returncode:
        said = done.stderr.decode(errors="replace").strip() or f"exit code {done.returncode}"
        raise ToolFailed(" ".join(map(str, command[:2])), said, done.returncode)
    return done.stdout.decode(errors="replace")


def wall_time() -> str | None:
    """RFC 3339. None while nobody has set the clock since the start of the computer."""
    # adjtimex with an empty request only asks.
    if ctypes.CDLL(None).adjtimex(ctypes.create_string_buffer(512)) in (TIME_ERROR, -1):
        return None
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
