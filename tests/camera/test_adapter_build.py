"""camera/sources/aurora930/build, with a file in place of the maker's library and a script in place of the compiler."""

import os
import stat
import subprocess
from pathlib import Path

import pytest

from hexodus_robot.paths import TREE

BUILD = TREE / "camera/sources/aurora930/build"
LIBRARY = "libdeptrum_stream_aurora900.so"
ADAPTER = "libhexodus_camera_aurora930.so"


@pytest.fixture
def build(tmp_path: Path) -> list[str]:
    """The command; its last word is the output folder."""
    (tmp_path / "sdk/include/deptrum").mkdir(parents=True)
    (tmp_path / "sdk/include/deptrum/aurora900_series.h").touch()
    (tmp_path / "sdk/lib").mkdir()
    (tmp_path / f"sdk/lib/{LIBRARY}.1").write_text("one")
    (tmp_path / f"sdk/lib/{LIBRARY}.1").chmod(0o600)
    (tmp_path / f"sdk/lib/{LIBRARY}").symlink_to(f"{LIBRARY}.1")
    compiler = tmp_path / "compiler"
    compiler.write_text('#!/bin/sh\nwhile [ "$1" != -o ]; do shift; done\necho compiled > "$2"\nexit "${FAILS:-0}"\n')
    compiler.chmod(0o755)
    # umask 077: as an administrator may have it.
    script = 'umask 077; exec "$0" "$@"'
    return [
        "env",
        f"CXX={compiler}",
        "sh",
        "-c",
        script,
        str(BUILD),
        str(tmp_path / "sdk"),
        str(tmp_path / "opt/camera"),
    ]


def test_everybody_may_read_the_result(build: list[str]) -> None:
    subprocess.run(build, check=True)
    folder = Path(build[-1])
    assert sorted(p.name for p in folder.iterdir()) == [LIBRARY, f"{LIBRARY}.1", ADAPTER]
    assert (folder / LIBRARY).read_text() == "one"
    modes = {p.name: stat.S_IMODE(p.stat().st_mode) for p in (folder.parent, folder, *folder.iterdir())}
    assert modes == {"opt": 0o755, "camera": 0o755, LIBRARY: 0o644, f"{LIBRARY}.1": 0o644, ADAPTER: 0o644}


def test_a_library_in_use_is_not_changed_in_place(build: list[str], tmp_path: Path) -> None:
    subprocess.run(build, check=True)
    folder = Path(build[-1])
    with (folder / f"{LIBRARY}.1").open() as in_use:
        (tmp_path / f"sdk/lib/{LIBRARY}.1").write_text("two")
        subprocess.run(build, check=True)
        assert in_use.read() == "one"
    assert (folder / LIBRARY).read_text() == "two"


def test_a_failed_compiler_changes_nothing(build: list[str], tmp_path: Path) -> None:
    subprocess.run(build, check=True)
    (tmp_path / f"sdk/lib/{LIBRARY}.1").write_text("two")
    assert subprocess.run(build, env=os.environ | {"FAILS": "1"}, check=False).returncode != 0
    folder = Path(build[-1])
    assert (folder / LIBRARY).read_text() == "one"
    assert len(list(folder.iterdir())) == 3
