"""A computer in a folder: the host's files below it, and fakes of the tools that would change a real computer.

openssl, ssh-keygen and curl are the real ones. A fake writes what it was asked to do into `calls`. The file `gh` here
stands in for the program that checks signatures.
"""

import json
import os
import shutil
import socket
import tempfile
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rospider_host.files import Place

TREE = Path(__file__).parents[2]
STAND_IN = Path(__file__).with_name("gh")
# "mount" unpacks a tar file, so a release in these tests is a tar file under the name of a squashfs file.
# "umount" moves what was unpacked aside.
MOUNT = """#!/bin/sh
echo "mount $*" >> "$CALLS"
for word; do file=$at; at=$word; done
[ ! -e "$at/mounted" ] || { echo "already mounted" >&2; exit 32; }
tar -xf "$file" -C "$at" && touch "$at/mounted"
"""
UMOUNT = """#!/bin/sh
echo "umount $*" >> "$CALLS"
for word; do at=$word; done
[ -e "$at/mounted" ] || exit 32
mv "$at" "$CALLS.unmounted.$$" && mkdir "$at"
"""
MOUNTPOINT = """#!/bin/sh
for word; do at=$word; done
[ -e "$at/mounted" ] || exit 32
"""
SYSTEMCTL = """#!/bin/sh
[ "$1" != is-active ] || exit 3
echo "systemctl $*" >> "$CALLS"
"""
NOTE = """#!/bin/sh
echo "$(basename "$0") $*" >> "$CALLS"
"""
NFT = """#!/bin/sh
echo "nft $(tr '\\n' ';')" >> "$CALLS"
"""
CHECKER = """#!/bin/sh
echo "systemd-run $*" >> "$CALLS"
[ ! -s "$CALLS.mistake" ] || { cat "$CALLS.mistake" >&2; exit 1; }
"""
NOTHING = "#!/bin/sh\nexit 1\n"


class Computer:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.place = Place(root)
        self.calls_file = root / "calls"
        self.calls_file.touch()
        own = [self.place.run / name for name in ("guard", "settings", "web", "sensors/lidar")]
        for folder in (*own, self.place.host_run, self.place.host_var, self.place.host_etc):
            folder.mkdir(parents=True)
        shutil.copytree(TREE / "host/files/usr/lib/rospider-host", self.place.lib)
        shutil.copy(STAND_IN, self.place.lib / "gh")
        (self.place.host_etc / "host.json").write_text(json.dumps({"board": "test-board", "owner": "owner"}))
        self.listeners: list[socket.socket] = []

    def calls(self) -> list[str]:
        return self.calls_file.read_text().splitlines()

    def serve(self, path: Path, answer: Callable[[dict[str, Any]], list[dict[str, Any]]]) -> None:
        """A program of the release that answers each line with some lines."""
        path.unlink(missing_ok=True)
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(path))
        listener.listen()
        self.listeners.append(listener)

        def one(sock: socket.socket) -> None:
            with sock, sock.makefile("rb") as lines:
                try:
                    for line in lines:
                        for message in answer(json.loads(line)):
                            sock.sendall(json.dumps(message).encode() + b"\n")
                except OSError:
                    pass

        def accept() -> None:
            while True:
                try:
                    sock, _ = listener.accept()
                except OSError:
                    return
                threading.Thread(target=one, args=(sock,), daemon=True).start()

        threading.Thread(target=accept, daemon=True).start()

    def close(self) -> None:
        for server in self.listeners:
            server.shutdown(socket.SHUT_RDWR)
            server.close()


@pytest.fixture
def computer(monkeypatch: pytest.MonkeyPatch) -> Iterator[Computer]:
    fakes = {
        "mount": MOUNT,
        "umount": UMOUNT,
        "mountpoint": MOUNTPOINT,
        "systemctl": SYSTEMCTL,
        "netplan": NOTE,
        "nft": NFT,
        "systemd-run": CHECKER,
    }
    fakes |= {"findmnt": NOTHING, "blkid": NOTHING, "journalctl": NOTHING, "fsck.fat": NOTE}
    # A short path: that of a socket has at most 107 characters.
    with tempfile.TemporaryDirectory(prefix="host-") as folder:
        tools = Path(folder) / "tools"
        tools.mkdir()
        for name, text in fakes.items():
            (tools / name).write_text(text)
            (tools / name).chmod(0o755)
        found = Computer(Path(folder))
        monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
        monkeypatch.setenv("CALLS", str(found.calls_file))
        yield found
        found.close()
