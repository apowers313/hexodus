"""Moves what programs and library share out of hexodus_robot into the library hexodus, and rewrites every use of it.

    tools/dev python tools/move_into_library.py [FOLDER]

FOLDER is a working tree without uncommitted changes, by default this one. For a branch that began before the move:
first merge, then run this on the result and commit, for the imports that the branch had added. Not before the merge:
the library has changed the same lines since, and then nearly every file is in conflict. It may be run again at any
time. It goes when no branch from before the move is open any more.
"""

import hashlib
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

OURS, LIBRARY = "src/hexodus_robot", "client/src/hexodus"
MESSAGES = ("channels", "common", "guard", "live", "sensors")
MOVES = {
    f"{OURS}/errors.py": f"{LIBRARY}/codes.py",
    f"{OURS}/clock.py": f"{LIBRARY}/wire/clock.py",
    **{f"{OURS}/messages/{name}.py": f"{LIBRARY}/wire/messages/{name}.py" for name in MESSAGES},
    **{f"{OURS}/transport/{name}.py": f"{LIBRARY}/wire/{name}.py" for name in ("lines", "sensors")},
}
LINES, READER = ("BlockingLines", "LineTooLong", "Lines", "Rate"), ("Answer", "SensorReader")
# What hexodus_robot.messages goes on offering: only that knows every channel.
STAYS = ("CHANNELS", "HTTP", "__main__", "http", "media", "network", "update")

WIRE = '''"""How programs talk to those of the robot: messages, lines over local sockets, sensor items, the clock.

Not promised to programs of others: a release may change it.
"""
'''
WIRE_MESSAGES = '''"""The messages that pass between a program and the robot: the only definition (record 0005).

Reading a line:   message = parse("web.sock.in", line)     raises Refusal(code, text)
Writing a line:   Stop(t="stop", v=1).to_line()
"""

from hexodus.wire.messages.channels import adapter, message_types, parse, stop_in
from hexodus.wire.messages.common import (
    MAX_FROM_GUARD,
    MAX_JOINTS,
    MAX_TO_GUARD,
    MAX_UPDATE_REQUEST,
    Message,
    Party,
    Refusal,
    Request,
    explain,
)

__all__ = [
    "MAX_FROM_GUARD",
    "MAX_JOINTS",
    "MAX_TO_GUARD",
    "MAX_UPDATE_REQUEST",
    "Message",
    "Party",
    "Refusal",
    "Request",
    "adapter",
    "explain",
    "message_types",
    "parse",
    "stop_in",
]
'''
OUR_MESSAGES = '''"""The messages that only our own programs use, and HTTP. The others are in hexodus.wire.messages.

Importing this package, or any part of it, teaches `parse` of the library these channels as well.

`python -m hexodus_robot.messages` writes the JSON Schemas and the table of hexodus.codes to contracts/.
"""

from hexodus.wire.messages import Message, guard
from hexodus.wire.messages.channels import CHANNELS
from hexodus_robot.messages import http, media, network, update

CHANNELS.update(
    {
        "recorder.sock.in": media.MediaRequest,
        "recorder.sock.out": media.MediaAnswer,
        "update.sock.in": update.UpdateRequest,
        "update.sock.out": update.UpdateAnswer,
        "network.sock.in": network.NetworkRequest,
        "network.sock.out": network.NetworkAnswer,
    }
)
HTTP: dict[str, type[Message]] = {
    model.__name__: model
    for model in vars(http).values()
    if isinstance(model, type) and issubclass(model, Message) and model.__module__ == http.__name__
} | {model.__name__: model for model in (guard.State, update.UpdateStatus, update.UpdateResult)}

__all__ = ["CHANNELS", "HTTP"]
'''
OUR_TRANSPORT = '''"""The listening ends of our sockets, and systemd. The other ends are in hexodus.wire."""

from hexodus_robot.transport.notify import alive, notify
from hexodus_robot.transport.servers import LineServer, SensorServer

__all__ = ["LineServer", "SensorServer", "alive", "notify"]
'''
# The text of a file, and the beginning of the checksum of the one it replaces.
WRITTEN = {
    f"{LIBRARY}/wire/__init__.py": (WIRE, ""),
    f"{LIBRARY}/wire/messages/__init__.py": (WIRE_MESSAGES, ""),
    f"{OURS}/messages/__init__.py": (OUR_MESSAGES, "4d17cc3b1a0aa745"),
    f"{OURS}/transport/__init__.py": (OUR_TRANSPORT, "241a615bb6432712"),
}

# A comment that the move makes untrue.
NOTE = re.compile(r"^# ponytail: still files of hexodus_robot, so this module needs it installed\..*\n", re.MULTILINE)
IMPORT = re.compile(r"^([ \t]*)from (hexodus_robot(?:\.[\w.]+)?) import (\([^)]*\)|[^\n(]+)$", re.MULTILINE)
CODES = re.compile(r"\berrors\.([A-Z]\w*)")


def target(module: str, name: str) -> tuple[str, str]:
    """Where a name is after the move: module and name."""
    path = f"{OURS}/{module.removeprefix('hexodus_robot').removeprefix('.').replace('.', '/')}".rstrip("/")
    if found := MOVES.get(f"{path}.py"):
        return dotted(found), name
    if found := MOVES.get(f"{path}/{name}.py"):
        package, _, last = dotted(found).rpartition(".")
        return package, last
    if (module, name) == ("hexodus_robot", "messages"):
        return "hexodus.wire", name
    if module == "hexodus_robot.messages" and name not in STAYS:
        return "hexodus.wire.messages", name
    if module == "hexodus_robot.transport" and name in LINES + READER:
        return f"hexodus.wire.{'lines' if name in LINES else 'sensors'}", name
    return module, name


def dotted(path: str) -> str:
    return path.removeprefix("client/src/").removesuffix(".py").replace("/", ".")


def moved_imports(text: str) -> str:
    used = sorted(set(CODES.findall(text)))
    tables = False

    def change(found: re.Match[str]) -> str:
        nonlocal tables
        indent, module, names = found.groups()
        assert "#" not in names, f"a comment inside an import: {found[0]}"
        wanted: dict[str, list[str]] = {}
        for entry in filter(None, (part.strip() for part in names.strip("()").split(","))):
            name, *rest = entry.split(" as ")
            if (module, entry) == ("hexodus_robot", "errors"):  # errors.ERRORS becomes ERRORS
                tables = True
                wanted.setdefault("hexodus.codes", []).extend(used)
                continue
            there, called = target(module, name)
            wanted.setdefault(there, []).append(" as ".join([called, *rest]))
        if list(wanted) == [module]:
            return found[0]
        return "\n".join(f"{indent}from {there} import {', '.join(called)}" for there, called in wanted.items())

    text = IMPORT.sub(change, text)
    return CODES.sub(r"\1", text) if tables else text


def files(tree: Path) -> Iterator[Path]:
    command = ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"]
    listed = subprocess.run(command, cwd=tree, capture_output=True, check=True).stdout
    for name in listed.decode().split("\0"):
        # What was decided and what happened stays as it was written; contracts/ is made again below.
        if name and not name.startswith(("docs/decisions/", "contracts/", "CHANGELOG.md", "tools/move_into_library")):
            yield tree / name


def main() -> int:
    tree = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]

    def run(*command: str) -> None:
        subprocess.run(command, cwd=tree, check=True, env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"})

    for name, (_, before) in WRITTEN.items():
        here = (tree / name).read_bytes() if (tree / name).exists() else None
        if here and before and hashlib.sha256(here).hexdigest()[:16] != before and b"hexodus.wire" not in here:
            raise SystemExit(f"{name} is not as it was before the move. Put its change into this script first.")
    for before, after in MOVES.items():
        if (tree / before).exists():
            (tree / after).parent.mkdir(parents=True, exist_ok=True)
            run("git", "mv", before, after)
    for name, (text, before) in WRITTEN.items():
        if not (tree / name).exists() or (before and b"hexodus.wire" not in (tree / name).read_bytes()):
            (tree / name).write_text(text, encoding="ascii")
            run("git", "add", name)

    changed: list[str] = []
    for path in files(tree):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_bytes().decode()
        except UnicodeDecodeError:
            continue
        new = moved_imports(NOTE.sub("", text))
        for before, after in MOVES.items():
            new = new.replace(before, after).replace(before.removeprefix("src/"), after.removeprefix("client/src/"))
            new = new.replace(f'"{dotted(before.removeprefix("src/"))}.', f'"{dotted(after)}.')
        if new != text:
            path.write_bytes(new.encode())
            if path.suffix in (".py", ".hpp"):
                changed.append(str(path.relative_to(tree)))
    if headers := [name for name in changed if name.endswith(".hpp")]:
        run("tools/dev", "clang-format", "-i", *headers)
    if python := [name for name in changed if name.endswith(".py")]:
        run("tools/dev", "ruff", "check", "-q", "--select", "I", "--fix", *python)
        run("tools/dev", "ruff", "format", "-q", *python)
    run("tools/dev", "python", "-m", "hexodus_robot.messages")
    run("tools/dev", "python", "tools/reference.py")
    print(f"{len(changed)} source files changed. Now run tools/check contracts python cpp docs, and ros.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
