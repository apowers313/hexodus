"""Runs in the emulated computer: writes with the real code until the power is cut, or looks at what a cut has left.

The second disk says which of the two, and the second serial line takes the report. What a program was told before the
cut ("stored") is noted on a partition of the same disk, so that run.py sees it in its place among the other writes.
"""

import asyncio
import contextlib
import hashlib
import json
import mmap
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
import tomllib
import traceback
from collections.abc import Callable, Generator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from mcap.reader import make_reader

from hexodus.wire import clock
from hexodus.wire.messages.sensors import Part
from hexodus_host import setup
from hexodus_host.files import Place, read_json
from hexodus_host.releases import Releases
from hexodus_host.setupfile import Wifi
from hexodus_robot import files, paths, settings
from hexodus_robot.messages.http import LEAST_FREE
from hexodus_robot.recorder import webm
from hexodus_robot.recorder.media import Media
from hexodus_robot.recorder.store import Item, Store
from hexodus_robot.settings.model import CalibrationFile
from hexodus_robot.transport import SensorServer
from hexodus_robot.web.access import Access
from hexodus_robot.web.connections import Who

PLACE = Place()
ROUNDS = 5
RECORDINGS = paths.var_dir() / "recordings"
DATA = [Path("/data"), Path("/home"), Path("/srv"), RECORDINGS]  # from the partition of the owner's data
OWNERS = [Path("/home/ubuntu/mine"), Path("/srv/mine"), RECORDINGS / "mine"]
SCHEMAS = {"/state": ("/state", b'{"type":"object"}')}
CAREFUL, CARELESS = Path("/var/lib/careful"), Path("/var/lib/careless")


def report(**what: Any) -> None:
    line = os.open("/dev/ttyS1", os.O_WRONLY | os.O_NOCTTY)
    os.write(line, json.dumps(what).encode() + b"\n")
    os.close(line)  # returns when all of it has been sent
    os.pwrite(os.open("/dev/port", os.O_WRONLY), b"\0", 0x501)  # the switch that run.py has built in: the power is off
    time.sleep(3600)


class Marks:
    """Each goes to the disk directly and brings nothing else there: it asks for no flush."""

    def __init__(self) -> None:
        self._disk = os.open("/dev/disk/by-partlabel/marks", os.O_WRONLY | os.O_DIRECT)
        self._sector = mmap.mmap(-1, 512)
        self._one = threading.Lock()

    def note(self, kind: str, what: str, value: object) -> None:
        with self._one:
            self._sector[:] = json.dumps([kind, what, value]).encode().ljust(512)
            os.pwrite(self._disk, self._sector, 0)

    def begin(self, what: str, value: object) -> None:
        self.note("begin", what, value)

    def done(self, what: str, value: object) -> None:
        self.note("done", what, value)

    @contextlib.contextmanager
    def around(self, what: str, value: object) -> Generator[None]:
        self.begin(what, value)
        yield
        self.done(what, value)


def run(*command: str | Path, check: bool = True) -> str:
    done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
    if check and done.returncode:
        raise RuntimeError(f"{command}: {done.returncode}\n{done.stdout}{done.stderr}")
    return done.stdout.strip()


def running_system() -> str:
    found = re.search(r"root=PARTLABEL=(\S+)", Path("/proc/cmdline").read_text())
    return found[1] if found else ""


@contextlib.contextmanager
def partition(name: str) -> Generator[Path]:
    with tempfile.TemporaryDirectory(dir="/run") as at:
        run("mount", "-o", "ro", f"/dev/disk/by-partlabel/{name}", at)
        try:
            yield Path(at)
        finally:
            run("umount", at)


def wait_until(reached: Callable[[], bool]) -> None:
    """run.py ends the computer when it hangs."""
    while not reached():
        time.sleep(0.5)


# ---------------------------------------------------------------- writing


def first(marks: Marks) -> None:
    """The first start has done it all already: account, keys, setup file, release."""
    marks.done("setup", 1)


def proof(marks: Marks) -> None:
    """Shows that a cut takes away what was not brought to the card, and only that."""
    files.write(CAREFUL, "x" * 5000)
    CARELESS.write_text("x" * 5000)
    marks.done("proof", 1)


def write(marks: Marks) -> None:
    """The owner at the page, the recorder and the camera, all at once."""
    wrong: list[str] = []

    def guarded(work: Callable[[Marks], None]) -> None:
        try:
            work(marks)
        except Exception:
            wrong.append(traceback.format_exc())

    def camera(marks: Marks) -> None:
        pictures = [file.read_bytes() for file in sorted(Path("/power/pictures").iterdir())]
        asyncio.run(photographer(marks, pictures))

    works = (owner, recorder, camera)
    threads = [threading.Thread(target=guarded, args=(work,)) for work in works]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if wrong:
        raise RuntimeError("\n".join(wrong))


def owner(marks: Marks) -> None:
    web = PLACE.secrets / "web"
    settings.joined_path().parent.mkdir(parents=True, exist_ok=True)
    joined = settings.join_and_store()
    joint = next(iter(joined.joint))
    for n in range(1, ROUNDS + 1):
        # Typed in a browser: both or none. The first setup waits for its owner before it stores the Wi-Fi; the cuts of
        # that are in tests/host/test_network.py.
        with marks.around("password", 2 * n), marks.around("wifi", n):
            setup.save(PLACE, setup.hash_password(password(2 * n)), Wifi(f"net-{n}", f"secret of {n}", ""))
        with marks.around("battery", 10 + n):
            settings.store_battery_warning(10 + n, joined)
        with marks.around("chime", n):
            settings.store_chime("ready", f"C6:0.{10 + n}")
        with marks.around("zero", n):
            own = {"range": joined.joint[joint].limits, "zero": n / 1000}
            settings.store_calibration(CalibrationFile.model_validate({"format": 1, "joint": {joint: own}}))
        with marks.around("password", 2 * n + 1):
            asyncio.run(Access(web).change_password(Who("page", "owner"), password(2 * n), password(2 * n + 1)))


def password(number: int) -> str:
    return f"password number {number} of the owner"


def recorder(marks: Marks) -> None:
    """The robot's time runs faster here than the clock: a new file every 30 portions."""
    store = Store(RECORDINGS, 12_000_000, SCHEMAS, free=lambda _: 10 * LEAST_FREE)
    store.start()
    for n in range(1, 100):
        now = 2.0 * n
        marks.begin("recorded", n)
        filler = os.urandom(50_000).hex()
        if not store.write([Item("/state", now, json.dumps({"n": n, "x": filler}).encode())], now):
            raise RuntimeError(f"{n} was not recorded")
        marks.done("recorded", n)
        if n % 15 == 0:
            store.set_aside("joint_blocked", now)
        time.sleep(0.1)
    store.close()


async def photographer(marks: Marks, pictures: list[bytes]) -> None:

    def item(value: bytes, _kind: str, _form: str) -> tuple[Part, bytes]:
        about = {"kind": "color", "as": "jpeg", "bytes": len(value), "width": 640, "height": 480}
        return Part.model_validate(about), value

    where = paths.sensor_socket("camera.sock")
    where.parent.mkdir(parents=True, exist_ok=True)
    camera = SensorServer[bytes](where, "camera_link", {"color": ("jpeg",)}, item)
    await camera.start()

    async def shows() -> None:
        while True:
            for picture in pictures:
                camera.publish(picture, clock.now())
                await asyncio.sleep(0.1)

    showing = asyncio.create_task(shows())
    media = Media(paths.media_dir(), where, lambda: LEAST_FREE)
    media.start()
    for _ in range(3):
        await media.begin(None)
        for _ in range(3):
            taken = await media.picture()
            marks.done("picture", [taken.name, digest(paths.media_dir() / taken.name)])
            await asyncio.sleep(1)
        ended = (await media.end()).last
        assert ended
        [video] = [file for file in media.files() if file.name == ended.name]
        marks.done("video", [video.name, video.seconds])
    gone = media.files()[-1].name
    with marks.around("deleted", gone):
        await media.delete(gone)
    await media.close()
    showing.cancel()
    await camera.close()


def digest(file: Path) -> str:
    return hashlib.sha256(file.read_bytes()).hexdigest()


def release(marks: Marks) -> None:
    """As the page installs one and goes back, and then as the administrator does it by hand."""

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None: ...

    page = ThreadingHTTPServer(("127.0.0.1", 9080), partial(Quiet, directory="/power/page"))
    threading.Thread(target=page.serve_forever, daemon=True).start()

    def ask(**request: str) -> None:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.connect(str(PLACE.run / "update.sock"))
            sock.sendall(json.dumps(request).encode() + b"\n")
            answer = json.loads(sock.makefile().readline())
        if not answer["ok"]:
            raise RuntimeError(f"{request}: {answer}")

    def accepted(version: str) -> None:
        def ended() -> bool:
            notes = Releases(PLACE).notes()
            return not notes.trial and not notes.tried

        wait_until(lambda: read_json(PLACE.host_var / "last.json").get("version") == version and ended())
        if Releases(PLACE).notes().good != version:
            raise RuntimeError((PLACE.host_var / "last.json").read_text())
        wait_until(lambda: not run("systemctl", "list-units", "--no-legend", "--state=active", "hexodus-update@*"))

    built_in = Releases(PLACE).notes().good
    with marks.around("release", "1.1.0"):
        ask(t="install", version="1.1.0")
        accepted("1.1.0")
    with marks.around("release", built_in):
        ask(t="go_back")
        accepted(built_in)
    with marks.around("release", "1.1.0"):
        for words in (["add", "/power/page/download/v1.1.0/hexodus-robot-jetson-nano.list"], ["use", "1.1.0"]):
            run("env", "PYTHONPATH=/usr/lib/hexodus-host", "python3", "-m", "hexodus_host", *words)
        accepted("1.1.0")


def side_load(_: Marks) -> None:
    """deploy/side-load as an owner runs it, through SSH and sudo, only that the robot is this computer itself."""
    home = Path.home() / ".ssh"
    home.mkdir(mode=0o700, exist_ok=True)
    run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", home / "id_ed25519")
    with Path("/etc/ssh/hexodus/ubuntu").open("a") as allowed:
        allowed.write("\n" + (home / "id_ed25519.pub").read_text())
    (home / "config").write_text("StrictHostKeyChecking accept-new\n")
    releases, work = Releases(PLACE), Path("/run/own-build")
    signed = Path("/power/page/download/v1.1.0/hexodus-robot-jetson-nano.list")
    work.mkdir()
    for file in signed.parent.iterdir():
        if not file.name.endswith(".sigstore.json"):
            (work / file.name).symlink_to(file)
    unsigned = work / signed.name
    own = f"1.1.0-own.{json.loads(signed.read_text())['sha256'][:8]}"

    def load(*words: str | Path) -> subprocess.Popen[str]:
        command = ["/power/side-load", *words, "ubuntu@127.0.0.1"]
        return subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )

    def said(good: bool, *words: str | Path) -> str:
        with load(*words) as loading:
            text = loading.communicate()[0]
        if (loading.returncode == 0) != good:
            raise RuntimeError(f"side-load {words}: {loading.returncode}\n{text}")
        return text

    def cut_off_when(reached: Callable[[], bool], *words: str | Path) -> None:
        """The connection ends: the ssh client is killed, and sshd finds nobody at the other end."""
        with load(*words) as loading:
            wait_until(lambda: reached() or loading.poll() is not None)
            if loading.poll() is not None:
                raise RuntimeError(f"it ended before it was cut off: {loading.communicate()[0]}")
            run("sh", "-c", "kill -9 $(pidof ssh)")

    def kept(version: str) -> None:
        wait_until(lambda: not releases.notes().trial and not releases.notes().tried)
        if releases.notes().good != version or releases.running() != version:
            raise RuntimeError(f"{version} was not kept: {releases.notes()} {run('journalctl', '-b', '-n', '60')}")

    before = releases.notes()
    there = Path("/home/ubuntu/.cache/hexodus-side-load")
    if "not signed" not in (text := said(False, unsigned)):
        raise RuntimeError(f"without a signature: {text}")
    (work / f"{signed.name}.sigstore.json").write_text("{}")
    if "not this project's" not in (text := said(False, unsigned)) or there.exists():
        raise RuntimeError(f"with a wrong signature: {text}")
    if releases.notes() != before or releases.file("1.1.0").exists():
        raise RuntimeError(f"it was put there: {releases.notes()}")

    cut_off_when(lambda: releases.notes().tried == own or releases.notes().trial == own, "--unsigned", unsigned)
    kept(own)
    if "over SSH" not in releases.origin(own)["by"]:
        raise RuntimeError(str(releases.origin(own)))
    if "is the good one already" not in said(False, "--unsigned", unsigned):
        raise RuntimeError("a second run does not say that it is there")

    cut_off_when(lambda: there.exists(), signed)
    wait_until(lambda: not run("pidof", "tar", check=False))
    said(True, signed)
    kept("1.1.0")
    if not releases.origin("1.1.0")["signed"] or releases.highest() != "1.1.0" or there.exists():
        raise RuntimeError(f"{releases.origin('1.1.0')} {releases.highest()}")
    if "apowers313/hexodus" not in run(
        "env", "PYTHONPATH=/usr/lib/hexodus-host", "python3", "-m", "hexodus_host", "status"
    ):
        raise RuntimeError("status does not say who built it")


def spare(marks: Marks) -> None:
    """Writes this system to the other partition, starts it on trial, and waits until it is the good one."""
    if running_system() == "system-a":
        # A packed system from the release page; tests/host tries a folder. This one has nothing
        # of NVIDIA in it, and the robot has.
        program, listed = "/power/jetson-nano/card/put-on-spare", Path("/power/packed/hexodus-system-jetson-nano.list")
        Path("/usr/lib/nvidia-l4t").mkdir()
        Path("/usr/lib/nvidia-l4t/library").write_text("fetched by the owner\n")
        changed = Path("/run/changed")
        changed.mkdir()
        for file in listed.parent.iterdir():
            (changed / file.name).symlink_to(file)
        [packed] = changed.glob("*.squashfs")
        packed.unlink()
        packed.write_text("something else")
        os.environ["NANO_WORK"] = "/run/nano"
        refused = subprocess.run([program, changed / listed.name], capture_output=True, text=True, check=False)
        said = refused.stderr
        if "does not match its list" not in said or "Nothing was changed" not in said:
            raise RuntimeError(f"a changed file: {said}")
        for file in OWNERS:
            files.write(file, "the owner's")
        marks.done("owners", 1)
        with marks.around("spare", 1):
            run(program, listed)
        marks.begin("trial", 1)
        run("systemctl", "reboot")
        time.sleep(3600)
    marks.begin("good", 1)
    wait_until(lambda: run("systemctl", "is-active", "mark-good", check=False) != "active")
    with partition("rescue") as rescue:
        if (rescue / "good").read_text() != "system-b\n":
            raise RuntimeError(run("journalctl", "-b", "-u", "mark-good"))
    marks.done("good", 1)


# ---------------------------------------------------------------- looking


def look() -> dict[str, Any]:
    """Everything that run.py judges. What cannot be read is a finding, never the end of the look."""
    found: dict[str, Any] = {}
    for name, part in {
        "system": running_system,
        "state": lambda: run("systemctl", "is-system-running", "--wait", check=False),
        "failed": lambda: run("systemctl", "--failed", "--no-legend", "--plain"),
        "root": lambda: run("findmnt", "-no", "OPTIONS", "/"),
        "data": lambda: {
            "away": [str(at) for at in DATA if not at.is_mount()],
            "lost": [str(f) for f in OWNERS if not whole(f)],
        },
        "starter": starter,
        "same": same_as_the_other,
        "login": login,
        "setup": setup_done,
        "release": which_release,
        "settings": stored_settings,
        "recordings": recordings,
        "media": pictures_and_videos,
        "left": left_over,
        "proof": lambda: [file.stat().st_size if file.exists() else None for file in (CAREFUL, CARELESS)],
        "seconds": lambda: round(time.monotonic()),
    }.items():
        try:
            found[name] = part()
        except Exception:
            found[name] = {"wrong": traceback.format_exc()}
    return found


def whole(file: Path) -> bool:
    return file.exists() and file.read_text() == "the owner's"


def starter() -> dict[str, str | None]:
    with partition("rescue") as rescue:
        return {name: (rescue / name).read_text() if (rescue / name).exists() else None for name in ("good", "try")}


def same_as_the_other() -> str:
    """A new system that runs must have every file of the one it was copied from."""
    if running_system() == "system-a":
        return ""
    with partition("system-a") as other:
        both = [("/usr", other / "usr"), ("/boot", other / "boot"), ("/power", other / "power")]
        return "".join(run("diff", "-rq", "--no-dereference", "-x", "packed", *pair, check=False) for pair in both)


def login() -> dict[str, Any]:
    """Whether the owner gets in over SSH."""
    Path("/run/sshd").mkdir(exist_ok=True)
    tried = subprocess.run(["/usr/sbin/sshd", "-t"], capture_output=True, text=True, check=False)
    return {
        "sshd": tried.stderr if tried.returncode else "",
        "keys": len([run("ssh-keygen", "-l", "-f", key) for key in Path("/etc/ssh").glob("ssh_host_*_key.pub")]),
        "socket": run("systemctl", "is-active", "ssh.socket", check=False),
        "owner": Path("/etc/ssh/hexodus/ubuntu").read_text(),
        "machine": Path("/etc/machine-id").read_text(),
    }


def setup_done() -> dict[str, Any]:
    with partition("ROBOT-SETUP") as folder:
        found = {file.name: file.read_text() for file in folder.iterdir() if file.suffix in (".toml", ".txt")}
    typed = tomllib.loads(found["setup.toml"])
    netplan = read_json(setup.netplan_file(PLACE))
    run("netplan", "generate")
    certificate = PLACE.secrets / "web/certificate.pem"
    run("openssl", "x509", "-noout", "-in", certificate)
    return {
        "secrets": [typed.get("sign_in_password"), typed["wifi"].get("password")],
        "result": found["result.txt"],
        "name": Path("/etc/hostname").read_text().strip(),
        "networks": [name for one in netplan["network"]["wifis"].values() for name in one["access-points"]],
        "unfinished": [n for n in ("saving.json", "erasing.json") if (PLACE.host_var / n).exists()],
    }


def which_release() -> dict[str, Any]:
    releases = Releases(PLACE)
    wait_until(lambda: not releases.judged())  # a release that was to be tried at this start is being tried
    notes, version = releases.notes(), releases.running()
    listed = releases.list(notes.good)
    with socket.socket(socket.AF_UNIX) as guard:
        wait_until(lambda: (PLACE.run / "guard/watch.sock").exists())
        guard.connect(str(PLACE.run / "guard/watch.sock"))
        guard.sendall(b'{"t": "hello"}\n')
        answers = json.loads(guard.makefile().readline())["release"]
    whole = digest(releases.file(notes.good)) == listed["sha256"]
    return {
        "notes": vars(notes),
        "running": version,
        "answers": answers,
        "whole": whole,
        "origin": releases.origin(notes.good),
        "highest": releases.highest(),
        "on_trial": releases.on_trial(),
    }


def stored_settings() -> dict[str, Any]:
    settings.joined_path().parent.mkdir(parents=True, exist_ok=True)
    joined = settings.join_and_store()
    joints = settings.load_calibration().joint.values()
    return {
        "refused": [str(mistake) for mistake in (*settings.mistakes(joined), *settings.ignored(joined))],
        "password": (PLACE.secrets / "web/password").read_text(),
        "battery": joined.owner.battery_warning,
        "chime": settings.next_chimes(joined)["ready"],
        "zero": next((round(joint.zero * 1000) for joint in joints), 0),
    }


def recordings() -> dict[str, Any]:
    if not RECORDINGS.exists():
        return {"ring": [], "faults": {}}
    store = Store(RECORDINGS, 12_000_000, SCHEMAS, free=lambda _: 10 * LEAST_FREE)
    store.start()
    faults = {folder.name: numbers(folder) for folder in (RECORDINGS / "faults").iterdir()}
    return {"ring": numbers(RECORDINGS), "faults": faults}


def numbers(folder: Path) -> list[int]:
    """Of all portions in the files of this folder, read as the owner's own tools read them."""
    found: list[int] = []
    for path in sorted(folder.glob("*.mcap")):
        with path.open("rb") as file:
            found += [json.loads(message.data)["n"] for _, _, message in make_reader(file).iter_messages()]
    return found


def pictures_and_videos() -> dict[str, Any]:
    if not paths.media_dir().exists():
        return {}
    media = Media(paths.media_dir(), None, lambda: LEAST_FREE)
    media.start()
    # Every one that the page would offer: what its picture holds, or how long it is.
    return {
        file.name: digest(path) if file.kind == "picture" else webm.seconds(path)
        for file in media.files()
        for path in [paths.media_dir() / file.name]
    }


def left_over() -> list[str]:
    """Half-written files that are still there although their file has been written again: one more for every cut."""
    folders = ["/etc", "/var/lib/hexodus", "/var/lib/hexodus-host"]
    pattern = r".*/(\.[^/]*\.[0-9a-f]{8}(-[0-9a-f]{8})?|[^/]*\.new|[^/]*\.part)"
    found = run("find", *folders, "-regextype", "posix-extended", "-type", "f", "-regex", pattern).splitlines()

    def written_since(left: Path) -> bool:
        name = re.sub(r"^\.(.*)\.[0-9a-f-]+$|\.(new|part)$", r"\1", left.name)
        file = left.with_name(name)
        return file.exists() and file.stat().st_mtime > left.stat().st_mtime

    return [left for left in found if written_since(Path(left))]


def main() -> None:
    with Path("/dev/vdb").open("rb") as disk:
        task = disk.read(512).decode().strip("\0 \n")
    try:
        run("systemctl", "is-system-running", "--wait", check=False)
        if task.startswith("look"):
            report(found=look())
            return
        tasks = {
            "first": first,
            "proof": proof,
            "write": write,
            "release": release,
            "spare": spare,
            "side_load": side_load,
        }
        tasks[task](Marks())
    except Exception:
        journal = run("journalctl", "-b", "--no-pager", "-n", "80", check=False)
        report(wrong=traceback.format_exc() + journal)
    else:
        report(done=task)


if __name__ == "__main__":
    main()
