"""The setup service: applies setup.toml at every start of the computer, whole or not at all (ARCHITECTURE.md, 13.1).

A power cut at any point leads to the same steps again at the next start: the passwords leave the file only after
everything they set is safely on the card.
"""

import base64
import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import sys
from collections.abc import Collection, Generator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rospider_host import certificate, network, setupfile
from rospider_host.files import Place, ToolFailed, read_json, remove, run, wall_time, write, write_json
from rospider_host.releases import Releases
from rospider_host.setupfile import Mistake, Refused, Setup, Wifi

LABEL = "ROBOT-SETUP"
KEEP = {setupfile.NAME, "result.txt", "certificate.pem", "certificate-for-browsers.crt"}
ASSISTANT = 'restrict,command="nc -N -U /run/rospider/mcp.sock"'
PAGE_RULES = """add rule inet rospider input tcp dport 8443 accept
add rule inet rospider input udp dport 5353 accept
"""
# The ports that a browser takes by itself. `web` has no right to them, so they are sent to the ones it listens on. 8080
# is open for what came to 80 only.
SHORT_RULES = """add chain inet rospider arrive { type nat hook prerouting priority dstnat; }
add rule inet rospider arrive tcp dport 443 redirect to :8443
add rule inet rospider arrive tcp dport 80 redirect to :8080
add rule inet rospider input tcp dport 8080 ct original proto-dst 80 accept
"""


def main(place: Place) -> int:
    before = netplan_file(place)
    old = before.read_bytes() if before.exists() else b""
    with setup_folder(place) as folder:
        try:
            finish_saving(place)
        except (OSError, ToolFailed) as error:
            print(error, file=sys.stderr)  # tried again at the next start
        apply(place, folder)
    tried = network.begin(place)  # before the programs start: the web program shows the code
    now = before.read_bytes() if before.exists() else b""
    if now != old or tried:
        # The network has not started yet. Lets systemd see the units that netplan has just made for it.
        run("systemctl", "daemon-reload")
        unit = f"netplan-wpa-{wifi_interface(place)}.service"
        if now or tried:
            run("systemctl", "start", "--no-block", unit)
        else:
            with contextlib.suppress(ToolFailed):  # netplan has removed it, and it may never have run
                run("systemctl", "stop", "--no-block", unit)
    run("systemctl", "restart", "--no-block", "rospider-network.service")
    return 0


@contextlib.contextmanager
def setup_folder(place: Place) -> Generator[Path]:
    """The small partition of the card this computer started from; never one of a USB stick.

    A computer whose card is not made with such a partition has the folder /etc/rospider-host/setup, for the
    administrator only.
    """
    device = partition(place)
    if device is None and not place.settings().get("card"):
        folder = place.host_etc / "setup"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        yield folder
        return
    folder = place.host_run / "setup"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if device is None:
        print(f"The partition {LABEL} was not found", file=sys.stderr)
        yield folder  # empty, so the file counts as missing: the one in the other folder is not the owner's
        return
    with contextlib.suppress(ToolFailed):  # after a power cut; what it cannot repair shows when mounting
        run("fsck.fat", "-a", device)
    try:
        run("mount", "-t", "vfat", "-o", "nosuid,nodev,noexec,umask=077", device, folder)
    except ToolFailed as error:
        print(error, file=sys.stderr)  # the empty folder is then refused as a missing file
        yield folder
        return
    try:
        yield folder
    finally:
        os.sync()
        run("umount", folder)


def partition(place: Place) -> str | None:
    """Reads the labels from the partitions themselves: so early in the start nothing else knows them yet."""
    try:
        root = Path(run("findmnt", "-n", "-o", "SOURCE", "/").strip()).name
        found = run("blkid", "-c", "/dev/null", "-o", "device", "-t", f"LABEL={LABEL}").split()
    except ToolFailed:
        return None
    blocks = place.root / "sys/class/block"
    disk = (blocks / root).resolve().parent
    return next(
        (d for d in found if (blocks / Path(d).name).resolve().parent == disk and (blocks / root).exists()), None
    )


def apply(place: Place, folder: Path) -> bool:
    """True when the file was applied. A file with a mistake changes nothing."""
    file, state = folder / setupfile.NAME, place.host_var / "setup.json"
    wrong: list[Mistake] = []
    begun, old_names, about_wifi = False, (), list[str]()
    try:
        raw = finish_erasing(place, file, file.read_bytes())
        setup, text = setupfile.read(raw)
        old_names = setup.old_names
        check(place, setup, text)
        gone, about = to_forget(place, setup)
        if setup.wifi or gone:
            wifi(place, setup.wifi, gone)  # first: the one step that can still be refused, and then it leaves no trace
        begun, about_wifi = True, about
        carry_out(place, setup, read_json(state))
        erase(place, file, raw)
        tidy(folder)
    except OSError as error:
        if isinstance(error, FileNotFoundError) and error.filename == str(file):
            wrong = [Mistake(None, "the file is missing", "file is missing")]
        else:
            wrong = [Mistake(None, f"could not be applied: {error.strerror}")]
            print(repr(error), file=sys.stderr)
    except ToolFailed as error:
        print(error, file=sys.stderr)  # may name a file, never a password: those go to a tool only over standard input
        wrong = [Mistake(None, "could not be applied. The log says more")]
    except Refused as refused:
        wrong = refused.mistakes
    now = read_json(state)
    tell(place, folder, now, wrong, begun, old_names, about_wifi, short=firewall(bool(now.get("page"))))
    return not wrong


def check(place: Place, setup: Setup, text: str) -> None:
    """What only this robot can know: what was given earlier, and stays when the file leaves it out."""
    wrong: list[Mistake] = []
    name = setup.name or read_json(place.host_var / "setup.json").get("name", "")
    if setup.sign_in_password and (reason := setupfile.too_easy(setup.sign_in_password, name, *network.codes(place))):
        line = setupfile.line_of(text, "sign_in_password") or setupfile.line_of(text, "page_password")
        wrong.append(Mistake(line, f"sign_in_password {reason}", "password too easy"))
    if setup.wifi and not setup.wifi.password and setup.wifi.network not in networks(place):
        line = setupfile.line_of(text, "wifi", "password") or setupfile.line_of(text, "wifi", "network")
        reason = "wifi.password is needed for a network this robot does not know yet"
        wrong.append(Mistake(line, reason, "no Wi-Fi password"))
    known, (gone, _) = networks(place).keys(), to_forget(place, setup)
    if gone and not known - gone and not setup.only_cable:
        reason = "wifi.forget takes away the last Wi-Fi this robot knows, and then only a network cable reaches it. "
        if setup.wifi:  # its name or password may be mistyped
            reason = (
                "wifi.forget takes away every Wi-Fi this robot has been in. Leave it out until the robot is in the new "
                "one, or only a network cable may reach it. "
            )
        reason += "If you want that, write only_cable = true on the next line"
        wrong.append(Mistake(setupfile.line_of(text, "wifi", "forget"), reason, "the last Wi-Fi?"))
    owners = stored(owner_keys(place)) if setup.ssh_keys is None else "\n".join(setup.ssh_keys)
    assistants = stored(assistant_keys(place)) if setup.assistant_key is None else setup.assistant_key
    if setupfile.fingerprints(owners) & setupfile.fingerprints(assistants):
        name, other = "assistant_key", "an SSH key of the owner"
        if not setup.assistant_key:
            name, other = "ssh_keys", "the key of the assistant"
        reason = f"{name} holds {other}, which would give the assistant the owner's rights"
        wrong.append(Mistake(setupfile.line_of(text, name), reason, "one key used twice"))
    if wrong:
        raise Refused(wrong)


def to_forget(place: Place, setup: Setup) -> tuple[set[str], list[str]]:
    """Which known Wi-Fis go now, and what result.txt says about each name. Once for each name: the line stays in the
    file, and one that somebody joined again later must not be gone after the next start."""
    known, done = networks(place), read_json(place.host_var / "setup.json").get("forgotten", [])
    said: list[str] = []
    for name in setup.forget:
        if name in known and name in done:
            said.append(f'The Wi-Fi "{name}" was added again later, so it stays.')
        elif name in known or name in done:
            said.append(f'The robot does not know the Wi-Fi "{name}" now.')
        else:
            said.append(f'The robot did not know a Wi-Fi "{name}". Is the name right?')
    gone = {name for name in setup.forget if name in known and name not in done}
    if gone and (left := known.keys() - gone):
        said.append(f"It still knows: {', '.join(f'"{name}"' for name in sorted(left))}.")
    return gone, said


def owner_keys(place: Place) -> Path:
    return place.root / "etc/ssh/rospider" / place.settings().get("owner", "ubuntu")


def assistant_keys(place: Place) -> Path:
    return place.root / "etc/ssh/rospider/rospider-assistant"


def stored(file: Path) -> str:
    return file.read_text(encoding="utf-8", errors="replace") if file.exists() else ""


def carry_out(place: Place, setup: Setup, before: dict[str, Any]) -> None:
    """Every file in one step, and each only when it changes. The record of it all comes last."""
    name = setup.name or before.get("name") or f"robot-{secrets.token_hex(2)}"
    page = bool(before.get("page", True)) if setup.web_server is None else setup.web_server

    if setup.sign_in_password:
        store_password(place, hash_password(setup.sign_in_password))
    if setup.ssh_keys is not None:
        write(owner_keys(place), "".join(" ".join(key.split()) + "\n" for key in setup.ssh_keys))
    if setup.assistant_key is not None:
        assistant(place, setup.assistant_key)
    computer_name(place, name)
    certificate.ensure(place, name, released(place))
    forgotten = {"forgotten": setup.forget} if setup.forget else {}
    write_json(place.host_var / "setup.json", {"name": name, "page": page} | forgotten, 0o600)


def hash_password(password: str) -> str:
    """The line that `web` reads (section 13.3)."""
    salt = os.urandom(16)
    n, r, p = 2**14, 8, 5
    found = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)
    return "$".join(["scrypt", str(n), str(r), str(p), *(base64.b64encode(b).decode() for b in (salt, found))])


def store_password(place: Place, hashed: str) -> None:
    write(place.secrets / "web/password", hashed + "\n", 0o600, "rospider-web")
    remove(place.secrets / "web/sessions.json")  # signs out every browser


def first_wifi(place: Place) -> Path:
    return place.host_var / "first-wifi.json"


def save_first(place: Place, hashed: str, given: Wifi) -> None:
    """Password and Wi-Fi of a new robot, until it is known whether its owner reaches it there (settle_first)."""
    note = {"password": hashed, "network": given.network, "wifi_password": given.password}
    write_json(first_wifi(place), note, 0o600)
    store_password(place, hashed)


def settle_first(place: Place) -> Wifi | None:
    """At each start, as long as no signed-in page came through the first Wi-Fi. Nobody signed in: nobody reached the
    robot, as in many guest networks, and it is a new robot again that opens its own Wi-Fi. Somebody did, or the
    password is another by now: he came by cable, or the power went before the page came. Then this Wi-Fi is the
    answer, to be tried from memory once more, unless the robot knows another one."""
    if not (note := read_json(first_wifi(place))):
        return None
    password = place.secrets / "web/password"
    if (place.secrets / "web/sessions.json").exists() or stored(password) not in ("", note["password"] + "\n"):
        if not networks(place):
            return Wifi(note["network"], note["wifi_password"], "")
    else:
        remove(password)
    remove(first_wifi(place))
    return None


def has_password(place: Place) -> bool:
    """A file that is there but cannot be used counts: a damaged one must not open the robot to anybody."""
    return (place.secrets / "web/password").exists()


def save(place: Place, hashed: str = "", given: Wifi | None = None) -> None:
    """What was typed in a browser: password and Wi-Fi, both or none. From the first line on they count; a power cut
    in the rest is made good at the next start."""
    note = {"password": hashed} | ({"network": given.network, "wifi_password": given.password} if given else {})
    write_json(place.host_var / "saving.json", note, 0o600)
    finish_saving(place)


def finish_saving(place: Place) -> None:
    note = read_json(place.host_var / "saving.json")
    if hashed := note.pop("password", ""):
        store_password(place, hashed)
        write_json(place.host_var / "saving.json", note, 0o600)  # never stored again over a newer one
    if note.get("network"):
        wifi(place, Wifi(note["network"], note["wifi_password"], ""))
    remove(place.host_var / "saving.json")


def assistant(place: Place, key: str) -> None:
    """Lets the assistant's SSH key in, and gives its program a key of its own for `web`. Or takes both away."""
    door = assistant_keys(place)
    secret, digest = place.secrets / "mcp/assistant-key", place.secrets / "web/assistant-key"
    if not key:
        for file in (door, digest, secret):
            remove(file)
        return
    if not secret.exists():
        write(secret, secrets.token_urlsafe(32) + "\n", 0o600, "rospider-mcp")
    write(digest, hashlib.sha256(secret.read_text().strip().encode()).hexdigest() + "\n", 0o600, "rospider-web")
    write(door, f"{ASSISTANT} {' '.join(key.split())}\n")


def netplan_file(place: Place) -> Path:
    return place.root / "etc/netplan/60-rospider-wifi.yaml"


def networks(place: Place) -> dict[str, Any]:
    """Those set by earlier setup files. The file holds JSON, which is YAML too: no reader for YAML is needed."""
    interface = read_json(netplan_file(place)).get("network", {}).get("wifis", {})
    return {name: point for one in interface.values() for name, point in one.get("access-points", {}).items()}


def wifi_content(place: Place, given: Wifi | None, gone: Collection[str] = (), *, alone: bool = False) -> str:
    """The content of netplan's file with this network and without those that go. `alone`: without all earlier ones,
    to try it. Empty: no network is left."""
    points = {} if alone else {name: point for name, point in networks(place).items() if name not in gone}
    if given and given.password:
        # hidden: the robot asks for it by name, so that a network that hides its name is found too
        points[given.network] = {"password": given.password, "hidden": True}
    if not points:
        return ""
    before = read_json(netplan_file(place)).get("network", {}).get("wifis", {}).get(wifi_interface(place), {})
    interface: dict[str, Any] = before | {"dhcp4": True, "optional": True, "access-points": points}
    if given and given.country:
        interface["regulatory-domain"] = given.country
    content = {"network": {"version": 2, "wifis": {wifi_interface(place): interface}}}
    return json.dumps(content, indent=1, ensure_ascii=False) + "\n"


def wifi(place: Place, given: Wifi | None, gone: Collection[str] = ()) -> None:
    """Added beside the earlier networks, so a mistyped one takes nothing away. `gone`: names of those that go."""
    content = wifi_content(place, given, gone)
    file = netplan_file(place)
    old = file.read_bytes() if file.exists() else None
    if not content:
        remove(file)
    if write(file, content, 0o600) if content else old:
        try:
            run("netplan", "generate")
        except ToolFailed:
            write(file, old, 0o600) if old else remove(file)
            raise


def wifi_interface(place: Place) -> str:
    return place.settings().get("wifi", "wlan0")


def computer_name(place: Place, name: str) -> None:
    changed = write(place.root / "etc/hostname", name + "\n")
    hosts = place.root / "etc/hosts"
    old = hosts.read_text() if hosts.exists() else "127.0.0.1 localhost\n"
    kept = [line for line in old.splitlines() if not re.match(r"127\.0\.1\.1\s", line)]
    write(hosts, "\n".join([*kept, f"127.0.1.1 {name}"]) + "\n")
    if (changed or socket.gethostname() != name) and os.geteuid() == 0:
        socket.sethostname(name)


def released(place: Place) -> datetime | None:
    """The day on which the release in use was made: no clock can be right that shows less."""
    try:
        return datetime.strptime(Releases(place).good_list()["made"], "%Y-%m-%d").replace(tzinfo=UTC)
    except (KeyError, ValueError):
        return None


def firewall(page: bool) -> bool:
    """rospider-firewall.service has closed everything but SSH. Opens the page's port and the robot's name.

    True when the page has its short address too. A kernel that cannot send on a port leaves the page at 8443."""
    if page:
        try:
            run("nft", "-f", "-", give=PAGE_RULES)
            run("nft", "-f", "-", give=SHORT_RULES)
        except ToolFailed as error:
            print(error, file=sys.stderr)
        else:
            return True
    return False


def finish_erasing(place: Place, file: Path, raw: bytes) -> bytes:
    """A power cut during the overwriting can leave a file that is no TOML any more, or one whose end is gone: FAT frees
    the old file before it notes where the new one lies. What it had to become is noted."""
    note = read_json(place.host_var / "erasing.json")
    if note:
        blanks = setupfile.Blanks(note["text"].encode("latin-1"), [(a, b) for a, b in note["spans"]], b"")
        cut_off = len(raw) < len(blanks.same_length) and blanks.same_length.startswith(raw)
        if cut_off or setupfile.half_erased(raw, blanks):
            overwrite(file, blanks.same_length)
            return blanks.same_length
    return raw


def erase(place: Place, file: Path, raw: bytes) -> None:
    blanks = setupfile.blank(raw)
    note = place.host_var / "erasing.json"
    if blanks.spans:
        write_json(note, {"text": blanks.same_length.decode("latin-1"), "spans": blanks.spans}, 0o600)
        overwrite(file, blanks.same_length)
        write(file, blanks.short)
    remove(note)


def overwrite(file: Path, content: bytes) -> None:
    """In the same place on the card, as far as the card allows."""
    with file.open("r+b") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def tidy(folder: Path) -> None:
    """Text editors leave copies, which would still hold the passwords."""
    for item in folder.iterdir():
        if item.name in KEEP:
            continue
        if item.is_dir() and not item.is_symlink():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink()


def tell(
    place: Place,
    folder: Path,
    state: dict[str, Any],
    wrong: list[Mistake],
    begun: bool,
    old_names: tuple[str, ...] = (),
    about_wifi: Collection[str] = (),
    *,
    short: bool,
) -> None:
    """The result beside the file, for `web` and the display, and in the system log."""
    page = bool(state.get("page"))
    if short:
        write(place.run / "short-address", "")
    else:
        remove(place.run / "short-address")

    def leave(name: str, content: bytes) -> None:
        """Only what is new: this file system has no journal, and knows no rights that `write` could compare."""
        file = folder / name
        if not file.exists() or file.read_bytes() != content:
            write(file, content)

    first = {"message": str(wrong[0])[:400], "short": wrong[0].short} if wrong else {}
    write_json(place.run / "setup.json", {"format": 1, "page": page, "ok": not wrong} | first)
    now = wall_time()
    how, then = "applied", "Correct it and start the robot again."
    if wrong and begun:  # by now only a full or broken card can stop us
        how, then = "applied ONLY IN PART", "The robot tries it again at every start."
    elif wrong:
        how = "NOT applied. Nothing was changed"
    lines = [f"{now + ': ' if now else ''}The setup file was {how}."]
    lines += [str(mistake) for mistake in wrong]
    if wrong:
        lines.append(f"{then} Until then its passwords, if it holds any, stay in it.")
    lines += [f"{name} is now called {setupfile.OLD_NAMES[name]}. The old name still works." for name in old_names]
    if name := state.get("name"):
        lines.append(f"Name of the robot: {name}")
        lines.append(
            f"Web page: {'http' if short else 'https'}://{name}.local{'' if short else ':8443'}"
            if page
            else "Web page: off"
        )
        if page and not has_password(place):
            lines.append("It has no password yet. Open the page: the robot's display shows a code for that.")
        with contextlib.suppress(ToolFailed, OSError):
            lines.append(f"Fingerprint of its certificate (SHA-256): {certificate.fingerprint(place)}")
            leave("certificate.pem", (certificate.folder(place) / "certificate.pem").read_bytes())
            leave("certificate-for-browsers.crt", certificate.signer(place).encode())
    print(*lines, sep="\n")
    lines += about_wifi  # not in the log: that is sent to others
    try:
        leave("result.txt", ("\r\n".join(lines) + "\r\n").encode())
    except OSError as error:
        print(f"result.txt cannot be written: {error.strerror}", file=sys.stderr)
