"""What the scripts for boards and releases promise and can be tested without a board."""

import importlib.util
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType

import pytest
from tests.host.conftest import Computer

from rospider_host.releases import Failed, Releases

TREE = Path(__file__).parents[2]
NANO = TREE / "boards/jetson-nano"


def load(path: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(Path(path).stem, TREE / path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_script_is_free_of_mistakes_in_its_language() -> None:
    files = [f for folder in ("boards", "deploy", "host") for f in (TREE / folder).rglob("*") if f.is_file()]
    checked = 0
    for file in files:
        first = file.read_bytes()[:40].split(b"\n")[0]
        if first.startswith(b"#!") and first.endswith(b"sh"):
            shell = "bash" if b"bash" in first else "sh"
            subprocess.run([shell, "-n", str(file)], check=True)
            assert file.stat().st_mode & 0o111 or file.name.startswith("mkosi."), file
            checked += 1
    assert checked > 10


def test_only_what_other_computers_can_reach_counts() -> None:
    check = load("tests/board/check.py")
    lines = """LISTEN 0 128 0.0.0.0:22 0.0.0.0:*
LISTEN 0 128 127.0.0.53%lo:53 0.0.0.0:*
LISTEN 0 128 [::1]:631 [::]:*
LISTEN 0 128 [::]:22 [::]:*
LISTEN 0 128 *:8443 *:*"""
    assert check.reachable(lines) == {"22", "8443"}


def test_the_board_check_knows_every_account() -> None:
    check = load("tests/board/check.py")
    found = dict(check.accounts((TREE / "host/files/usr/lib/sysusers.d/rospider.conf").read_text()))
    assert found["rospider-guard"] == 870
    assert len(found) == 11


def test_every_board_says_its_status() -> None:
    for board in (TREE / "boards").glob("*/board.toml"):
        assert tomllib.loads(board.read_text())["name"] == board.parent.name
        assert "**Status:" in (board.parent / "README.md").read_text(), board


def test_downloads_are_https_and_have_a_checksum() -> None:
    lines = [x for x in (NANO / "gpu/parts.txt").read_text().splitlines() if not x.startswith("#")]
    assert len(lines) == 16
    for line in lines:
        assert re.fullmatch(r"[0-9a-f]{64}  https://\S+", line), line
    versions = (NANO / "versions.env").read_text()
    for name in re.findall(r"^(\w+)_URL=\S+(?<!\.git)$", versions, re.MULTILINE):
        assert re.search(rf"^{name}_SHA256=[0-9a-f]{{64}}$", versions, re.MULTILINE), name


def test_both_systems_get_the_same_room() -> None:
    a, b = ((NANO / f"card/repart.d/{name}.conf").read_text() for name in ("30-system-a", "40-system-b"))
    sizes = [re.findall(r"^Size\w+=(\S+)$", text, re.MULTILINE) for text in (a, b)]
    assert sizes[0] == sizes[1] == ["14G", "14G"]


def test_actions_are_pinned_by_commit() -> None:
    for file in (TREE / ".github/workflows").glob("*.yml"):
        for line in re.findall(r"uses: .*", file.read_text()):
            assert re.search(r"@[0-9a-f]{40} # v[0-9.]+$", line), line


def test_the_python_packages_of_the_release_are_those_of_the_lock_file() -> None:
    export = "uv export --frozen --no-dev --extra mcp --no-emit-project --format requirements-txt -q --no-header"
    wanted = subprocess.run([str(TREE / "tools/dev"), *export.split()], capture_output=True, text=True, check=True)
    assert (TREE / "deploy/requirements.txt").read_text() == wanted.stdout


def test_the_robot_takes_a_list_that_was_signed_and_no_changed_one(computer: Computer, tmp_path: Path) -> None:
    release = tmp_path / "rospider-os-0.1.0-test-board.squashfs"
    release.write_bytes(b"release")
    command = [sys.executable, str(TREE / "deploy/make_list.py"), "test-board", str(release)]
    environment = os.environ | {"SOURCE_DATE_EPOCH": "1798600000"}
    made = subprocess.run(command, env=environment, capture_output=True, check=True).stdout
    listed, key = tmp_path / "rospider-os-test-board.list", tmp_path / "key"
    listed.write_bytes(made)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    subprocess.run([str(TREE / "deploy/sign-release"), str(key), str(listed)], check=True)

    robot, signature = Releases(computer.place), tmp_path / "rospider-os-test-board.list.sig"
    signers = computer.place.host_etc / "allowed-signers"
    signers.write_text("")
    with pytest.raises(Failed):
        robot.check_list(made, signature)  # a key nobody has allowed
    signers.write_text(f"rospider-os {(tmp_path / 'key.pub').read_text()}")
    assert robot.check_list(made, signature)["size"] == len(b"release")
    with pytest.raises(Failed):
        robot.check_list(made.replace(b"0.1.0", b"0.1.1"), signature)


def test_programs_that_lock_their_memory_may_do_so() -> None:
    for name in ("guard", "motion"):
        assert "\nLimitMEMLOCK=infinity\n" in (TREE / f"deploy/units/rospider-{name}.service").read_text()
