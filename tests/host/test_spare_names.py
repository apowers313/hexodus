"""card/put-on-spare from a card on which the kept files have other names than in the new system, as after a rename.

The script itself runs, in the sandbox. The card is a folder: below running/ is what the running system sees as its own.
"""

import json
import re
import shutil
import socket
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

TREE = Path(__file__).parents[2]
NANO = TREE / "boards/jetson-nano"
# The word in the names of this tree, and the one on a card written before a rename. "was:" is that of the script.
OURS, BEFORE = Path("/etc/hexodus").name, Path("was:/etc/rospider").name
NEXT = "newword"  # as if this tree had been renamed once more, so that the names differ in any case
KEPT = {
    "etc/ssh/WORD/ubuntu": "ssh-ed25519 AAAA owner\n",
    "etc/ssh/WORD/WORD-assistant": 'restrict,command="nc -N -U /run/WORD/mcp.sock" ssh-ed25519 BBBB helper\n',
    "etc/ssh/ssh_host_ed25519_key": "host key\n",
    "etc/hostname": "robot-7f3a\n",
    "etc/netplan/60-WORD-wifi.yaml": '{"network": {}}\n',
    "etc/netplan/90-own.yaml": "{}\n",
    "etc/WORD/robot.toml": "format = 1\n",
    "etc/WORD/secrets/web/password": "scrypt$1\n",
    "etc/WORD/secrets/web/program-key": "digest\n",
    "etc/WORD/secrets/web/sessions.json": "{}\n",
    "etc/WORD/secrets/web/certificate.pem": "certificate\n",
    "etc/WORD/secrets/mcp/assistant-key": "secret\n",
    "etc/WORD-host/release-page": "https://github.com/apowers313/WORD-os/releases\n",
    "etc/WORD-host/setup/setup.toml": "page = true\n",
    "opt/WORD/camera/library.so": "library\n",
    "opt/WORD/camera/libWORD_camera_aurora930.so": "compiled on the robot\n",
    "opt/WORD/compute/libWORD_compute_cuda.so": "compiled on the robot\n",
    "var/lib/WORD/web/calibration.toml": "zero\n",
    "var/lib/WORD/web/stops.json": "[]\n",
    "var/lib/WORD/settings/settings-good.json": "{}\n",
    "var/lib/WORD/recordings/media/picture.jpg": "the owner's picture\n",
    "var/lib/WORD-host/setup.json": '{"name": "robot-7f3a", "page": true}\n',
    "var/lib/WORD-host/release": "good 0.1.0\n",
    "var/lib/WORD-host/releases/0.1.0.squashfs": "release\n",
}
RECORDING = "var/lib/WORD/recordings/one.mcap"
TOOLS = {
    "findmnt": 'case "$*" in *PARTLABEL*) echo system-a ;; *SOURCE*) echo /dev/loop0 ;; *) exit 1 ;; esac',
    "lsblk": "echo card",
    "readlink": "echo /dev/loop1",
    "blockdev": "echo 99999999999",
    "mkfs.ext4": 'rm -rf "$CARD/spare"; mkdir "$CARD/spare"',
    "mount": 'case $1 in *rescue) from=rescue ;; *) from=spare ;; esac; rmdir "$2"; ln -s "$CARD/$from" "$2"',
    "umount": 'for at; do rm "$at"; mkdir "$at"; done',
    "sync": ":",
}
CUT = "set -T; steps=0; trap '[ $((++steps)) != \"$STEP\" ] || kill -9 $$' DEBUG\n"  # before the command of that number


# The name of the whole project, by the word: before the rename it ended in "-os".
PROJECT = {
    NEXT: NEXT,
    BEFORE: f"{BEFORE}-os",
    OURS: (TREE / f"host/files/etc/{OURS}-host/release-page").read_text().split("/")[-2],
}


def named(word: str, text: str, project: str = "") -> str:
    return text.replace("WORD-os", project or PROJECT[word]).replace("WORD", word)


class Card:
    def __init__(self, folder: Path, new: str) -> None:
        """new: the word in the names of the new system."""
        self.folder, self.new = folder, new
        for part in ("tools", "nano/card", "running/run", "running/home", "tmp"):
            (folder / part).mkdir(parents=True)
        for tool, text in TOOLS.items():
            (folder / "tools" / tool).write_text(f"#!/bin/sh\n{text}\n")
            (folder / "tools" / tool).chmod(0o755)
        (folder / "cut").write_text(CUT)
        for file in ("common.sh", "versions.env"):
            shutil.copy(NANO / file, folder / "nano")
        script = (NANO / "card/put-on-spare").read_text()
        if new != OURS:  # every name but those after "was:"
            script = re.sub(rf"(was:\S+)|{OURS}(-os)?|{PROJECT[OURS]}", lambda match: match[1] or new, script)
        (folder / "nano/card/put-on-spare").write_text(script)
        for file in ("boot/Image", "boot/start.dtb", "boot/cmdline", f"etc/{new}-host/host.json"):
            self.write(f"work/system/{file}", "new\n")
        self.write(f"work/system/etc/{new}/robot.toml", "of the new system\n")
        self.fresh()

    def write(self, file: str, text: str) -> None:
        (self.folder / file).parent.mkdir(parents=True, exist_ok=True)
        (self.folder / file).write_text(text)

    def fresh(self) -> None:
        """The spare partition with an earlier system, which was never tried."""
        for part in ("rescue", "spare", "tmp"):
            shutil.rmtree(self.folder / part, ignore_errors=True)
            (self.folder / part).mkdir()
        self.write("spare/old", "old\n")
        self.write("rescue/good", "system-a\n")
        self.write("rescue/try", "system-b\n")

    def live(self, word: str) -> None:
        """What the running system keeps, under the names with this word."""
        project = f"{BEFORE}-os" if word == BEFORE else PROJECT[word]
        for file, text in KEPT.items():
            self.write(f"running/{named(word, file, project)}", named(word, text, project))
        self.write(f"running/{named(word, RECORDING)}", "gigabytes\n")
        (self.folder / "running/run" / word).mkdir()

    def run(self, step: int = 0, words: str = "--unsigned") -> int:
        """step: the power is cut before this command of the script."""
        script = f"""set -e
            export CARD=/src/{self.folder.relative_to(TREE)}
            for at in etc var/lib opt run home; do mount --bind $CARD/running/$at /$at; done
            export NANO_WORK=$CARD/work PATH=$CARD/tools:$PATH TMPDIR=$CARD/tmp STEP={step} BASH_ENV=$CARD/cut
            bash $CARD/nano/card/put-on-spare {words} || exit 1 # no exec: the first process cannot be killed"""
        done = subprocess.run([TREE / "tools/sandbox/enter", "sh", "-c", script], capture_output=True, text=True)
        assert step or not done.returncode, done.stderr
        return done.returncode

    def held(self, *parts: str) -> dict[str, tuple[int, bytes]]:
        """Every file below these folders, with its rights and content."""
        return {
            str(file.relative_to(self.folder)): (file.stat().st_mode, file.read_bytes())
            for part in parts
            for file in (self.folder / part).rglob("*")
            if file.is_file()
        }

    def running(self) -> dict[str, tuple[int, bytes]]:
        return self.held("running/etc", "running/var", "running/opt", "running/home")

    def spare(self) -> dict[str, str]:
        return {name.removeprefix("spare/"): text.decode() for name, (_, text) in self.held("spare").items()}


@pytest.fixture
def folder() -> Iterator[Path]:
    if not (TREE / ".tools/sandbox/root/usr").exists():
        pytest.skip("needs tools/setup --sandbox")
    (TREE / "tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TREE / "tmp") as name:
        yield Path(name)


def expected(word: str) -> dict[str, str]:
    """What the new system has then: everything that is kept, under its own names, and what it was built with."""
    built = dict.fromkeys(("boot/Image", "boot/start.dtb", "boot/cmdline", f"etc/{word}-host/host.json"), "new\n")
    own = {"origin": {"signed": False, "by": f"root@{socket.gethostname()}"}}
    built[f"etc/{word}-host/system.json"] = json.dumps(own) + "\n"
    built["etc/system-written"] = ""
    return built | {named(word, file): named(word, text) for file, text in KEPT.items()}


@pytest.mark.parametrize(("new", "card"), [(OURS, BEFORE), (NEXT, BEFORE), (OURS, OURS), (NEXT, NEXT)])
def test_everything_kept_arrives_under_the_names_of_the_new_system(folder: Path, new: str, card: str) -> None:
    there = Card(folder, new)
    there.live(card)
    before = there.running()
    there.run()
    assert there.spare() == expected(new)
    assert there.running() == before
    assert (folder / "running/run" / card / "host-update").exists()  # where the running page looks for it
    assert (folder / "rescue/good").read_text() == "system-a\n"
    assert (folder / "rescue/try").read_text() == "system-b\n"

    first = there.held("spare", "rescue")
    there.run()
    assert there.held("spare", "rescue") == first and there.running() == before


def test_the_name_of_the_new_system_counts_when_both_are_there(folder: Path) -> None:
    """Above all for the networks: under both names they would count twice."""
    there = Card(folder, NEXT)
    there.live(BEFORE)
    for file in KEPT:
        there.write(f"running/{named(BEFORE, file)}", "of long ago\n")
    there.live(NEXT)
    there.run()
    assert there.spare() == expected(NEXT)


def test_a_power_cut_at_any_step_leaves_the_running_system_as_it_was(folder: Path) -> None:
    there = Card(folder, NEXT)
    there.live(BEFORE)
    before, step, erased, tried = there.running(), 0, 0, 0
    while True:
        step += 1
        there.fresh()
        ended = there.run(step) == 0
        assert there.running() == before, step
        assert (folder / "rescue/good").read_text() == "system-a\n", step
        old = (folder / "spare/old").exists()
        if (folder / "rescue/try").exists() and not old:  # then nothing may be missing in the new system
            assert there.spare() == expected(NEXT), step
            tried += 1
        erased += not old
        if ended:
            break
    assert step > 100 and erased > tried > 1  # it was cut before, while and after the new system was written


@pytest.mark.parametrize("card", [BEFORE, OURS])
def test_a_packed_system_is_checked_by_the_host_part_of_the_running_system(folder: Path, card: str) -> None:
    """Under its name on that card: there it has no other."""
    there = Card(folder, OURS)
    there.live(card)
    (folder / "work/system").rename(folder / "packed")
    (folder / "tools/mount").write_text("""#!/bin/sh
case $1 in *rescue) from=rescue ;; -o) from=packed; shift 2 ;; *) from=spare ;; esac
rmdir "$2"; ln -s "$CARD/$from" "$2"
""")
    (folder / "tools/python3").write_text("""#!/bin/sh
echo "$PYTHONPATH $*" > "$CARD/asked"
printf '%s\\n' /there/packed.squashfs '{"version": "1.3.0"}'
""")
    (folder / "tools/python3").chmod(0o755)
    script = folder / "nano/card/put-on-spare"
    script.write_text(script.read_text().replace("/usr/lib/", "/home/"))  # a folder of the card made here
    there.write(f"running/home/{card}-host/{card}_host/__main__.py", "")
    there.run(words="new.list")
    assert (folder / "asked").read_text() == f"/home/{card}-host -m {card}_host check-system new.list\n"
    assert json.loads((folder / f"spare/etc/{OURS}-host/system.json").read_text()) == {"version": "1.3.0"}


@pytest.mark.parametrize(("card", "offered"), [(BEFORE, ""), (OURS, "previous 0.1.0\n")])
def test_a_release_with_other_names_is_not_offered_to_go_back_to(folder: Path, card: str, offered: str) -> None:
    there = Card(folder, OURS)
    there.live(card)
    there.write(f"work/system/var/lib/{OURS}-host/release", "good 0.2.0\n")
    there.run()
    assert there.spare()[f"var/lib/{OURS}-host/release"] == f"good 0.2.0\n{offered}"
