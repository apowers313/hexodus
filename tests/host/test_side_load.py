"""deploy/side-load up to the robot's answer. tests/power/inside.py runs all of it, through SSH and sudo."""

import os
import subprocess
from pathlib import Path

import pytest
from tests.host.test_releases import make_release

from hexodus_robot.paths import TREE

SSH = """#!/bin/sh
echo ssh >> "$HOME/calls"
cd "$HOME" && exec sh -c "$3"
"""
SUDO = """#!/bin/sh
echo "$*" >> "$HOME/calls"
ls .cache/hexodus-side-load >> "$HOME/calls"
case "$*" in *" add "*) [ ! -e "$HOME/refuses" ] ;; esac
"""


@pytest.mark.parametrize("refuses", [True, False])
def test_what_was_copied_goes_whatever_the_robot_says(tmp_path: Path, refuses: bool) -> None:
    listed, home = make_release(tmp_path / "made", "1.3.0"), tmp_path / "home"
    (tmp_path / "bin").mkdir()
    home.mkdir()
    for name, text in {"ssh": SSH, "sudo": SUDO}.items():
        (tmp_path / "bin" / name).write_text(text)
        (tmp_path / "bin" / name).chmod(0o755)
    if refuses:
        (home / "refuses").touch()

    def load(*words: str) -> subprocess.CompletedProcess[str]:
        env = os.environ | {"HOME": str(home), "PATH": f"{tmp_path}/bin:{os.environ['PATH']}"}
        command = [TREE / "deploy/side-load", *words, listed, "ubuntu@robot"]
        return subprocess.run(command, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)

    assert load().returncode == refuses
    calls = (home / "calls").read_text()
    assert "hexodus-robot-1.3.0-test-board.squashfs" in calls  # it was there
    assert (" use " in calls) is not refuses
    assert not (home / ".cache/hexodus-side-load").exists()

    listed.with_name(listed.name + ".sigstore.json").unlink()
    (home / "calls").unlink()
    done = load()
    assert done.returncode and "--unsigned" in done.stderr
    assert not (home / "calls").exists()  # nothing was copied only to be refused
    assert load("--unsigned").returncode == refuses
