"""What the scripts for boards and releases promise and can be tested without a board."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Iterator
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


@pytest.mark.parametrize("page", [False, True])
def test_the_board_check_passes_on_a_right_computer_with_the_page_on_or_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, page: bool
) -> None:
    check = load("tests/board/check.py")
    (tmp_path / "setup.json").write_text(json.dumps({"format": 1, "page": page, "ok": True}))
    monkeypatch.setattr(check, "RUN", tmp_path)
    base = "chain input {\ntype filter hook input priority filter; policy drop;\ntcp dport 22 accept\n"
    answers = {
        "ss": "LISTEN 0 128 0.0.0.0:22 0.0.0.0:*" + "\nLISTEN 0 128 *:8443 *:*" * page,
        "nft": base + "tcp dport 8443 accept\n" * page,
        "sshd": "passwordauthentication no",
        "systemctl": "active",
    }

    def ask(*command: str) -> str:
        return answers[command[0]]

    monkeypatch.setattr(check, "ask", ask)

    def failed() -> list[str]:
        return [point for point, wrong in check.check_network({}, {}) if wrong]

    assert failed() == []
    answers["ss"] += "\nLISTEN 0 128 0.0.0.0:80 0.0.0.0:*"
    answers["nft"] += "tcp dport 80 accept\n"
    assert len(failed()) == 2
    answers["nft"] = answers["sshd"] = ""
    assert len(failed()) == 4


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


# Fakes for a card with the partitions rescue, system-a and system-b, of which system-a runs. "mount" shows a folder.
FAKE_CARD = {
    "findmnt": 'case "$*" in *PARTLABEL*) echo system-a ;; *SOURCE*) echo /dev/loop0 ;; *) exit 1 ;; esac',
    "lsblk": "echo card",
    "readlink": "echo /dev/loop1",
    "blockdev": "echo 99999999999",
    "mkfs.ext4": 'echo erased >> "$CARD/calls"; rm -rf "$CARD/spare"; mkdir "$CARD/spare"',
    "mount": 'case $1 in *rescue) from=rescue ;; *) from=spare ;; esac; rmdir "$2"; ln -s "$CARD/$from" "$2"',
    "umount": 'for at; do rm "$at"; mkdir "$at"; done',
    "sync": ":",
}


@pytest.fixture
def card() -> Iterator[Path]:
    if not (TREE / ".tools/sandbox/root/usr").exists():
        pytest.skip("needs tools/setup --sandbox")
    (TREE / "tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TREE / "tmp") as name:
        folder = Path(name)
        for part in ("tools", "rescue", "spare", "work/system/boot", "work/system/etc/rospider-host"):
            (folder / part).mkdir(parents=True)
        (folder / "spare/old").touch()
        for file in ("boot/Image", "boot/start.dtb", "boot/cmdline", "etc/rospider-host/host.json"):
            (folder / "work/system" / file).write_text("new")
        for tool, text in FAKE_CARD.items():
            (folder / "tools" / tool).write_text(f"#!/bin/sh\n{text}\n")
            (folder / "tools" / tool).chmod(0o755)
        yield folder


def put_on_spare(card: Path, change: str = "") -> subprocess.CompletedProcess[str]:
    """In the sandbox, as if on the robot. Every tool that could write to a disk is a fake."""
    script = f"""set -e
        for at in /run /etc/ssh /var/lib; do mount -t tmpfs tmpfs $at; done
        mkdir -p /run/rospider /etc/ssh/rospider /var/lib/rospider/recordings /var/lib/rospider-host
        echo key > /etc/ssh/rospider/owner
        echo zero > /var/lib/rospider/calibration.toml
        export CARD=/src/{card.relative_to(TREE)}
        export NANO_WORK=$CARD/work PATH=$CARD/tools:$PATH
        {change}
        /src/boards/jetson-nano/card/put-on-spare
        test ! -d /run/rospider || test -e /run/rospider/host-update"""
    command = [TREE / "tools/sandbox/enter", "sh", "-c", script]
    return subprocess.run(command, capture_output=True, text=True)


def test_a_new_system_is_written_beside_the_good_one_and_tried_once(card: Path) -> None:
    (card / "rescue/good").write_text("system-a\n")
    done = put_on_spare(card)
    assert done.returncode == 0, done.stderr
    assert (card / "rescue/good").read_text() == "system-a\n"
    assert (card / "rescue/try").read_text() == "system-b\n"
    assert not (card / "spare/old").exists()
    assert (card / "spare/boot/Image").read_text() == "new"
    assert (card / "spare/etc/ssh/rospider/owner").read_text() == "key\n"
    assert (card / "spare/var/lib/rospider/calibration.toml").read_text() == "zero\n"
    assert not (card / "spare/var/lib/rospider/recordings").exists()


@pytest.mark.parametrize("built, noted", [("0.2.0", "good 0.2.0\nprevious 0.1.0\n"), ("0.1.0", "good 0.1.0\n")])
def test_a_new_system_starts_the_release_it_was_built_with(card: Path, built: str, noted: str) -> None:
    """Not the one of the running system, which stays on the card as the previous one."""
    ours = card / "work/system/var/lib/rospider-host"
    (ours / "releases").mkdir(parents=True)
    (ours / "release").write_text(f"good {built}\n")
    (ours / f"releases/{built}.squashfs").write_text("new")
    running = """mkdir /var/lib/rospider-host/releases
        printf 'good 0.1.0\\nprevious 0.0.9\\n' > /var/lib/rospider-host/release
        echo old > /var/lib/rospider-host/releases/0.1.0.squashfs"""
    done = put_on_spare(card, running)
    assert done.returncode == 0, done.stderr
    there = card / "spare/var/lib/rospider-host"
    assert (there / "release").read_text() == noted
    assert (there / f"releases/{built}.squashfs").read_text() == "new"
    assert (there / "releases/0.1.0.squashfs").exists()


def test_a_new_system_without_a_release_keeps_the_running_one(card: Path) -> None:
    done = put_on_spare(card, "echo good 0.1.0 > /var/lib/rospider-host/release")
    assert done.returncode == 0, done.stderr
    assert (card / "spare/var/lib/rospider-host/release").read_text() == "good 0.1.0\n"


def test_a_system_from_before_the_host_services_can_be_replaced(card: Path) -> None:
    done = put_on_spare(card, "rmdir /run/rospider")
    assert done.returncode == 0, done.stderr


def test_nothing_is_written_when_nobody_could_log_in(card: Path) -> None:
    done = put_on_spare(card, ": > /etc/ssh/rospider/owner")
    assert done.returncode == 1
    assert "Nothing was changed: there is no SSH key" in done.stderr
    assert not (card / "calls").exists()


def test_the_good_system_is_never_erased(card: Path) -> None:
    """The running one is on trial, or was not healthy enough to be marked."""
    (card / "rescue/good").write_text("system-b\n")
    (card / "rescue/try").write_text("system-b\n")
    done = put_on_spare(card)
    assert done.returncode == 1
    assert "Nothing was changed: system-b is noted as the good system" in done.stderr
    assert (card / "spare/old").exists() and not (card / "calls").exists()
    assert (card / "rescue/try").exists()


def test_a_power_cut_while_writing_leaves_the_good_system_and_no_try(card: Path) -> None:
    (card / "rescue/good").write_text("system-a\n")
    (card / "rescue/try").write_text("system-b\n")
    (card / "tools/cp").write_text("#!/bin/sh\nexit 1\n")
    (card / "tools/cp").chmod(0o755)
    assert put_on_spare(card).returncode == 1
    assert (card / "calls").exists()
    assert (card / "rescue/good").read_text() == "system-a\n"
    assert not (card / "rescue/try").exists()


def test_a_release_is_built_with_the_tools_of_the_build_only(tmp_path: Path) -> None:
    """The robot has no mksquashfs. What the script itself needs is named at once."""
    build = (TREE / "deploy/build-release").read_text()
    for tool in ("mksquashfs", "python3"):
        assert re.findall(rf"^.*\b{tool} (?=/)", build, re.MULTILINE) == [f'inside "$work/build" {tool} ']
    for tool in ("bash", "dirname", "curl"):
        found = shutil.which(tool)
        assert found
        (tmp_path / tool).symlink_to(found)
    command = [tmp_path / "bash", TREE / "deploy/build-release", "--board", "laptop"]
    done = subprocess.run(command, env={"PATH": str(tmp_path)}, capture_output=True, text=True)
    assert (done.returncode, done.stderr) == (1, "Missing on this computer: git\n")
