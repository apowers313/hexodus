"""Cuts the power of an emulated computer at many moments, starts it again and looks: tools/check power

    tests/power/run.py [--seed N] [--cuts N] [--story NAME]... [--again] [--at N/HOW] [--at-once N]

The computer has the partitions, the starter, the host services and the recorder of the robot. It runs each story once,
while QEMU keeps a log of every write and every flush of its disk, and is then ended hard. A cut is a point in this log.
The disk at a cut has all that was flushed before it. Of the later writes it has none, some of them, or all, as a real
card may; or all but the end of the last one ("torn"). The computer is started with this disk, looks around, and what it
finds must fit to what its programs had been told by then.

No answer depends on how fast this computer is: the clock of the emulated one follows the instructions it has executed,
and a cut is a place among its writes. So run as many side by side as you like.

--again takes the logs of the last run in place of new ones, so the same seed gives the same disks. --at does one cut.
"""

import argparse
import contextlib
import fcntl
import json
import mmap
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, NamedTuple

from hexodus_robot.web.access import password_fits

TREE = Path(__file__).parents[2]
WORK = TREE / "build/power"
AT_ONCE = min(os.cpu_count() or 1, 8)  # emulated computers. Each keeps one processor busy and takes 1 GB of memory
HANG = 6 * 3600  # seconds. Only ends a computer that will never answer; the longest story is about 15 minutes of work
SECTOR = 512
FLUSH, BESIDE = 1, 2  # flags of a write in the log: everything before it is on the card; it is there itself
HOWS = ("none", "some", "all")  # of the writes after the last flush
TORN = 3 * SECTOR  # so much of the last write is there: a first block of ext4 then has one new and one old half
STARTS = 3  # A new system that fails takes two. What has not come up after so many never does: nothing changes any more
FIRST_PASSWORD, SSH_KEY = "the first password of all", "ssh-ed25519 "


class Wrong(Exception):
    pass


# ---------------------------------------------------------------- the computer


def start(disk: Path, task: str, folder: Path, log: Path | None = None) -> list[dict[str, Any]]:
    """Starts the computer, gives it its task, and waits for its report. With that it switches itself off, so that this
    computer does not choose the moment."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "task").write_bytes(task.encode().ljust(4096))
    report, console = folder / "report", folder / "console"
    report.unlink(missing_ok=True)

    def inside(path: Path) -> str:
        return f"/src/{path.relative_to(TREE)}"

    # A flush need not reach the real disk here, which would only take time: the log notes it all the same.
    drive = f"driver=file,node-name=file,cache.no-flush=on,filename={inside(disk)}"
    drives = ["-blockdev", drive, "-blockdev", "driver=raw,node-name=card,file=file"]
    if log:
        log.write_bytes(b"")
        drives += ["-blockdev", f"driver=file,node-name=log,cache.no-flush=on,filename={inside(log)}"]
        drives += ["-blockdev", f"driver=blklogwrites,node-name=logged,file=card,log=log,log-sector-size={SECTOR}"]
    command = [
        *("nice", TREE / "tools/sandbox/enter", "qemu-system-x86_64", "-nodefaults", "-machine", "pc"),
        # Each instruction takes 1 ns of the emulated computer's time, about as on a core of the Nano, however long it
        # takes here. Only while all its processors wait does its clock go with ours. With our clock its kernel often
        # found no timer, and it panicked or hung. KVM has only our clock. One thread for all four processors: with one
        # for each, this QEMU can look up a device in a table that another thread has just replaced, and then it ends or
        # uses the wrong device (repaired in QEMU 11 by commit 854cd16e31).
        *("-accel", "tcg,thread=single", "-icount", "shift=0,sleep=on", "-rtc", "clock=vm", "-cpu", "max,la57=off"),
        *("-smp", "4", "-m", "1024", "-display", "none", "-monitor", "none", "-nic", "user,restrict=on,model=virtio"),
        *("-kernel", inside(WORK / "starter")),
        *("-append", "root=PARTLABEL=rescue ro rootfstype=ext4 rootwait init=/sbin/init console=ttyS0 panic=-1"),
        *drives,
        # Its cache may lose what was not flushed, and the kernel is told so. Writes that QEMU merges can be too long
        # for the log, which then says nothing of them.
        *(
            "-device",
            f"virtio-blk-pci,drive={'logged' if log else 'card'},write-cache=on,discard=off,write-zeroes=off,"
            "request-merging=off",
        ),
        *("-drive", f"if=virtio,format=raw,readonly=on,file={inside(folder / 'task')}"),
        *("-serial", f"file:{inside(console)}", "-serial", f"file:{inside(report)}"),
        *("-device", "isa-debug-exit,iobase=0x501,iosize=1"),  # the switch: inside.py
    ]
    with subprocess.Popen(
        command, env=os.environ | {"SANDBOX": str(WORK / "emulator")}, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE
    ) as computer:
        try:
            said = wait(computer, console)
        finally:
            computer.kill()
    if not (report.exists() and report.read_bytes().endswith(b"\n")):
        raise Wrong(f"the emulator ended, see {console}: {said.decode()}")
    return [json.loads(line) for line in report.read_text().splitlines()]


def wait(computer: subprocess.Popen[bytes], console: Path) -> bytes:
    """Until it has switched itself off. Returns what the emulator said."""
    for _ in range(HANG // 10):
        with contextlib.suppress(subprocess.TimeoutExpired):
            return computer.communicate(timeout=10)[1]
        if console.exists() and console.read_bytes().count(b"] Command line: root=PARTLABEL=rescue ") > STARTS:
            raise Wrong(f"it starts again and again, see {console}")
    raise Wrong(f"it did not come up, see {console}")


def tell(disk: Path, story: str, folder: Path, log: Path | None = None) -> None:
    said = start(disk, story, folder, log)
    if said != [{"done": story}]:
        raise Wrong(f"{story} failed without any cut:\n{said[0].get('wrong', said)}")


# ---------------------------------------------------------------- the log and the cuts


class Write(NamedTuple):
    at: int  # bytes from the beginning of the disk
    data: int  # where its bytes are in the log
    length: int
    flags: int


class Log:
    """What the filter blklogwrites of QEMU has written, in the format of the kernel's dm-log-writes."""

    def __init__(self, path: Path) -> None:
        with path.open("rb") as file:
            self.bytes = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ)
        magic, version = struct.unpack_from("<QQ", self.bytes)
        if (magic, version) != (0x6A736677736872, 1):
            raise Wrong(f"{path} is no log of writes")
        self.writes = list(self._read())

    def _read(self) -> Iterator[Write]:
        place = SECTOR
        while place + SECTOR <= len(self.bytes):
            sector, count, flags, _ = struct.unpack_from("<QQQQ", self.bytes, place)
            if not count and not flags:
                break
            yield Write(sector * SECTOR, place + SECTOR, count * SECTOR, flags)
            place += SECTOR + count * SECTOR
        if self.bytes[place:].strip(b"\0"):
            raise Wrong(f"the log of writes has a hole at {place}, so what follows cannot be placed")

    def marks(self, partition: tuple[int, int]) -> list[tuple[int, str, str, Any]]:
        """What the programs noted, each with its place in the log."""
        found: list[tuple[int, str, str, Any]] = []
        for number, write in enumerate(self.writes):
            if partition[0] <= write.at < partition[1] and write.length:
                found.append((number, *json.loads(self.bytes[write.data : write.data + write.length])))
        return found


class Cut(NamedTuple):
    story: str
    at: int  # so many entries of the log happened
    how: str
    seed: int

    def __str__(self) -> str:
        return f"{self.story} at {self.at}/{self.how}"


def disk_after(cut: Cut, before: Path, log: Log, to: Path) -> None:
    """The card as this cut leaves it."""
    subprocess.run(["cp", "--sparse=always", "--reflink=auto", before, to], check=True)
    happened = log.writes[: cut.at]
    flushed = max((n for n, write in enumerate(happened) if write.flags & FLUSH), default=-1)
    chance = random.Random(f"{cut.seed} {cut}")
    with to.open("r+b") as disk:
        for number, write in enumerate(happened):
            length = write.length
            if cut.how == "torn" and number == cut.at - 1:
                length = min(length, TORN)
            elif number > flushed and not write.flags & BESIDE and cut.how in ("none", "some"):
                # A write is kept, lost, or cut off after one of its sectors: a sector is whole or not there.
                kept = 0 if cut.how == "none" else chance.choice((0, 1, chance.random()))
                length = int(length // SECTOR * kept) * SECTOR
            if length:
                os.pwrite(disk.fileno(), view(log, write.data, length), write.at)


def view(log: Log, at: int, length: int) -> memoryview:
    return memoryview(log.bytes)[at : at + length]


def choose(story: "Story", count: int, seed: int) -> list[Cut]:
    """In turn anywhere, around a flush, around what a program was told, around a write to the partition of the starter,
    where two systems depend on a few bytes, and in the middle of a write to the first block of a file system."""
    chance, writes = random.Random(f"{seed} {story.name}"), story.log.writes
    first, last = partition(story.before, "rescue")
    flushes = [number for number, write in enumerate(writes) if write.flags & FLUSH]
    starter = [number for number, write in enumerate(writes) if write.length and first <= write.at < last]
    firsts = {partition(story.before, name)[0] for name in ("rescue", "system-a", "system-b", "robot-data")}
    blocks = [number for number, write in enumerate(writes) if write.length > TORN and write.at in firsts]
    told = [mark[0] for mark in story.marks]
    places: list[Sequence[int]] = [range(1, len(writes) + 1), flushes, told, starter, blocks]
    places = [place for place in places if len(place) > 1]
    found: list[Cut] = []
    for number in range(count):
        kind = number % len(places)
        if places[kind] is blocks:
            found.append(Cut(story.name, chance.choice(blocks) + 1, "torn", seed))
            continue
        at = chance.choice(places[kind]) + (chance.choice((0, 1, 2)) if kind else 0)
        found.append(Cut(story.name, min(at, len(writes)), chance.choice(HOWS), seed))
    return list(dict.fromkeys(found))


# ---------------------------------------------------------------- what must hold


class Before:
    """What the programs had been told, and what they were at, when the power went."""

    def __init__(self, marks: list[tuple[int, str, str, Any]], at: int) -> None:
        self.done: dict[str, list[Any]] = {}
        self.begun: dict[str, Any] = {}
        for number, kind, what, value in marks:
            if number >= at:
                break
            if kind == "begin":
                self.begun[what] = value
            else:
                self.done.setdefault(what, []).append(value)
                self.begun.pop(what, None)

    def allowed(self, what: str, never: Any) -> list[Any]:
        """The last value that was stored, and the one that was just being stored."""
        stored = self.done.get(what, [never])[-1]
        return [stored, *([self.begun[what]] if what in self.begun else [])]


def judge(before: Before, found: dict[str, Any], tried: bool = False) -> list[str]:
    """What is wrong. Empty: nothing. `tried`: the new system has had its one start already."""
    broken = [f"{name}: {part['wrong']}" for name, part in found.items() if isinstance(part, dict) and "wrong" in part]
    if broken:
        return broken
    wrong: list[str] = []

    def must(holds: bool, *what: object) -> None:
        if not holds:
            wrong.append(" ".join(map(str, what)))

    must(found["state"] == "running", "systemd says", found["state"], found["failed"])
    options = found["root"].split(",")  # after an error the kernel still says "rw", and adds the other
    must("rw" in options and "emergency_ro" not in options, "the system is not open for writing:", found["root"])
    must(found["left"] == [], "left behind:", found["left"])

    must(found["data"]["away"] == [], "not from the partition of the owner's data:", found["data"]["away"])
    must("owners" not in before.done or found["data"]["lost"] == [], "the owner's files:", found["data"]["lost"])

    # The starter and the two systems.
    good, now = str(found["starter"]["good"]).strip(), found["system"]
    # A trial that lasted a minute until it was cut, on a loaded computer, may have ended well: then mark-good noted it.
    must(good in before_good(before) or (tried and good == now == "system-b"), "good is", good)
    must(found["starter"]["try"] is None, "the starter would try again:", found["starter"])
    if "spare" not in before.begun and "spare" not in before.done:
        must(now == "system-a", now, "runs")
    elif "good" in before.done or ("spare" in before.done and "trial" not in before.begun and not tried):
        must(now == "system-b", now, "runs, and not the new one")
    must(found["same"] == "", "the new system is not whole:", found["same"])

    # First start: whoever switches on again gets the robot that the setup file describes.
    login, done = found["login"], found["setup"]
    must(login["sshd"] == "" and login["keys"] >= 3 and login["socket"] == "active", "SSH:", login)
    must(login["owner"].startswith(SSH_KEY), "the owner's key:", login["owner"])
    must(len(login["machine"].strip()) == 32, "machine-id:", login["machine"])
    must(done["secrets"] == ["", ""], "passwords are still in setup.toml")
    must("was applied" in done["result"] and done["name"] == "robot-in-the-dark", "setup:", done)
    must(done["unfinished"] == [], "not finished:", done["unfinished"])

    # The release.
    release, notes = found["release"], found["release"]["notes"]
    must(release["whole"], "the good release is damaged")
    built_in = re.fullmatch(r"1\.0\.0-own\.[0-9a-f]{8}", notes["good"])  # nobody signed it
    must(notes["good"] in before.allowed("release", built_in and built_in[0]), "release:", notes)
    must(release["running"] == notes["good"], "release:", release)
    must(release["answers"] == notes["good"].partition("-own.")[0], "release:", release)
    must(release["origin"].get("signed") is (not built_in), "origin:", release)
    must(release["highest"] == "1.1.0" or "1.1.0" not in before.done.get("release", []), "highest:", release)
    must(not (notes["trial"] or notes["tried"] or release["on_trial"]), "still on trial:", release)

    # Password, Wi-Fi and settings: the old ones or the new ones, and never less than what was called stored.
    stored = found["settings"]
    passwords = before.allowed("password", 0)
    fitting = [number for number in passwords if password_fits(password(number), stored["password"].strip())]
    must(bool(fitting), "the password is none of", passwords)
    must("home" in done["networks"], "Wi-Fi:", done["networks"])
    networks = [n for n in range(1, 100) if f"net-{n}" in done["networks"]]
    must(networks[-1:] in [[n] if n else [] for n in before.allowed("wifi", 0)], "Wi-Fi:", done["networks"])
    if "wifi" in before.begun and fitting:  # typed together
        together = (fitting[0] == before.begun["password"]) == (before.begun["wifi"] in networks)
        must("password" not in before.begun or together, "only one of password and Wi-Fi:", fitting, networks)
    must(stored["refused"] == [], "settings:", stored["refused"])
    must(stored["battery"] in before.allowed("battery", stored["battery"]), "battery:", stored)
    must(stored["zero"] in before.allowed("zero", 0), "calibration:", stored)
    chimes = [f"C6:0.{10 + n}" if n else stored["chime"] for n in before.allowed("chime", 0)]
    must(stored["chime"] in chimes, "chime:", stored)

    # What the owner recorded.
    ring = found["recordings"]["ring"]
    must(ring == list(range(ring[0], ring[-1] + 1)) if ring else True, "gaps in the recording:", ring)
    must((ring[-1] if ring else 0) in before.allowed("recorded", 0), "recorded up to", ring[-1:])
    for name, numbers in found["recordings"]["faults"].items():
        must(bool(numbers) and numbers == sorted(set(numbers)), "fault", name, numbers)
    media, gone = found["media"], before.allowed("deleted", None)
    for name, about in before.done.get("picture", []):
        must(media.get(name) == about or name in gone, "picture", name, "is", media.get(name))
    for name, seconds in before.done.get("video", []):
        must(media.get(name) == seconds or name in gone, "video", name, "is", media.get(name))
    must(before.done.get("deleted", [None])[-1] not in media, "a deleted file is back")
    must(all(media.values()), "a video without an end:", media)

    return wrong


def before_good(before: Before) -> list[str]:
    if "good" in before.done:
        return ["system-b"]
    return ["system-a", *(["system-b"] if "good" in before.begun else [])]


def password(number: int) -> str:
    return f"password number {number} of the owner" if number else FIRST_PASSWORD


# ---------------------------------------------------------------- the whole


class Story:
    """One recorded run of the computer."""

    def __init__(self, name: str, before: Path, again: bool) -> None:
        self.name, self.before, self.after = name, before, WORK / f"{name}.after"
        folder, log = WORK / "runs" / name, WORK / f"{name}.log"
        if not again:
            subprocess.run(["cp", "--sparse=always", "--reflink=auto", before, self.after], check=True)
            tell(self.after, name, folder, log)
        elif not log.exists() or log.stat().st_mtime < before.stat().st_mtime:
            raise SystemExit(f"--again needs the log of a run with this {before.name}: leave it out")
        self.log = Log(log)
        self.marks = self.log.marks(partition(before, "marks"))


def partition(disk: Path, name: str) -> tuple[int, int]:
    """Where it begins and ends, in bytes, as the table (GPT) at the beginning of the disk says."""
    with disk.open("rb") as file:
        table = file.read(34 * SECTOR)[2 * SECTOR :]
    for entry in range(0, len(table), 128):
        first, last = struct.unpack_from("<QQ", table, entry + 32)
        if table[entry + 56 : entry + 128].decode("utf-16-le").rstrip("\0") == name:
            return first * SECTOR, (last + 1) * SECTOR
    raise Wrong(f"{disk} has no partition {name}")


def try_cut(cut: Cut, story: Story) -> list[str]:
    folder = WORK / "runs" / f"{cut.story}-{cut.at}-{cut.how}"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    disk = folder / "card.img"
    disk_after(cut, story.before, story.log, disk)
    before = Before(story.marks, cut.at)
    try:
        found = look(disk, folder)
        wrong = judge(before, found)
        if found["system"] != str(found["starter"]["good"]).strip():
            # Cut once more, during the trial of the new system: the good one must still be there.
            second = look(disk, folder)
            wrong += [f"after the trial: {what}" for what in judge(before, second, tried=True)]
            if second["system"] != str(second["starter"]["good"]).strip():
                wrong.append(f"after the trial {second['system']} runs")
    except Wrong as error:
        wrong = [str(error)]
    if wrong:
        (folder / "wrong").write_text("\n".join(wrong))
    else:
        shutil.rmtree(folder)
    return wrong


def look(disk: Path, folder: Path, task: str = "look") -> dict[str, Any]:
    [said] = start(disk, task, folder)
    if "found" not in said:
        raise Wrong(said["wrong"])
    (folder / "found.json").write_text(json.dumps(said["found"], indent=1))
    return said["found"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=random.randrange(10**6))
    parser.add_argument("--cuts", type=int, default=12, help="for each story")
    parser.add_argument("--story", action="append", choices=("first", "write", "release", "spare"))
    parser.add_argument("--again", action="store_true")
    parser.add_argument("--at", help="with one --story: only this cut, as the last run named it")
    parser.add_argument("--at-once", type=int, default=AT_ONCE, help="emulated computers")
    given = parser.parse_args()
    names = given.story or ["spare", "write", "release", "first"]  # the longest first
    print(f"Seed {given.seed}. {given.at_once} emulated computers at once.", flush=True)
    begun = time.monotonic()
    lock = (WORK / "lock").open("w")  # held until the end: a second run would take away the disks of this one
    fcntl.flock(lock, fcntl.LOCK_EX)
    shutil.rmtree(WORK / "runs", ignore_errors=True)

    first = Story("first", WORK / "card.img", given.again)
    said, tried = threading.Lock(), list[Future[int]]()
    with ThreadPoolExecutor(given.at_once) as pool:

        def one(cut: Cut, story: Story) -> int:
            wrong = try_cut(cut, story)
            with said:
                print(f"{cut}: {'WRONG' if wrong else 'good'}", *wrong, sep="\n    ", flush=True)
            return bool(wrong)

        def cut_up(story: Story) -> None:
            flushes = sum(1 for write in story.log.writes if write.flags & FLUSH)
            about = f"{len(story.log.writes)} writes, {flushes} flushes, {len(story.marks)} marks"
            print(f"{story.name}: {about}", flush=True)
            cuts = choose(story, given.cuts, given.seed)
            if given.at:
                at, _, how = given.at.partition("/")
                cuts = [Cut(story.name, int(at), how, given.seed)]
            tried.extend(pool.submit(one, cut, story) for cut in cuts)

        others = [*(name for name in names if name != "first"), "proof"]
        telling = [pool.submit(Story, name, first.after, given.again) for name in others]
        extra = [pool.submit(side_load, first.after), pool.submit(long_check, first.after)]
        if "first" in names:
            cut_up(first)
        for told in as_completed(telling):  # the cuts of a story need not wait for the others
            if told.result().name == "proof":
                extra.append(pool.submit(prove, told.result()))
            else:
                cut_up(told.result())
        failed = sum(wrong.result() for wrong in tried) + sum(not good.result() for good in extra)
    minutes = (time.monotonic() - begun) / 60
    print(f"{len(tried)} cuts, {failed} wrong, {minutes:.0f} minutes. Seed {given.seed}.")
    return 1 if failed else 0


def side_load(before: Path) -> bool:
    """No cuts: only that an owner's own computer can bring a release over SSH."""
    folder = WORK / "runs/side_load"
    folder.mkdir(parents=True, exist_ok=True)
    disk = folder / "card.img"
    subprocess.run(["cp", "--sparse=always", "--reflink=auto", before, disk], check=True)
    tell(disk, "side_load", folder)
    disk.unlink()
    print("side-load: good", flush=True)
    return True


def prove(story: Story) -> bool:
    """That a cut loses what was written without a flush, or all of the above would prove nothing."""
    folder = WORK / "runs/proof-cut"
    folder.mkdir(parents=True, exist_ok=True)
    disk = folder / "card.img"
    disk_after(Cut("proof", story.marks[-1][0] + 1, "none", 0), story.before, story.log, disk)
    careful, careless = look(disk, folder)["proof"]
    print(f"proof: of two files of 5000 bytes, the flushed one has {careful}, the other one {careless}", flush=True)
    disk.unlink()
    return careful == 5000 and careless in (0, None)


def long_check(before: Path) -> bool:
    """After a cut, or on a worn card, the check of the system's own partition may take minutes. The owner's data must
    be there all the same: a robot that started without it would show empty folders and record into them."""
    folder = WORK / "runs/long-check"
    folder.mkdir(parents=True, exist_ok=True)
    disk = folder / "card.img"
    subprocess.run(["cp", "--sparse=always", "--reflink=auto", before, disk], check=True)
    away = look(disk, folder, "look after a long check")["data"]["away"]
    print(f"a check of 100 s: {f'WRONG, without the partition of the data: {away}' if away else 'good'}", flush=True)
    disk.unlink()
    return not away


if __name__ == "__main__":
    sys.exit(main())
