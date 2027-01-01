"""The setup file: every kind of mistake, applying it whole or not at all, erasing the passwords, power cuts."""

import base64
import hashlib
import json
import os
import ssl
import stat
import subprocess
import tomllib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from tests.host.conftest import Computer

from rospider_host import certificate, files, setup, setupfile
from rospider_os.messages.update import SetupResult
from rospider_os.paths import TREE

PASSWORD, WIFI = "correct horse battery", "wifi # secret"


def new_key(folder: Path, name: str) -> str:
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", folder / name], check=True)
    return (folder / f"{name}.pub").read_text().strip()


@pytest.fixture(scope="session")
def laptop(tmp_path_factory: pytest.TempPathFactory) -> str:
    return new_key(tmp_path_factory.mktemp("keys"), "laptop")


@pytest.fixture(scope="session")
def helper(tmp_path_factory: pytest.TempPathFactory) -> str:
    return new_key(tmp_path_factory.mktemp("keys"), "assistant")


def full(laptop: str, helper: str) -> str:
    return f"""# my robot
format = 1
name = "robot-one"
web_server = true
sign_in_password = "{PASSWORD}"   # my note
ssh_keys = ["{laptop}"]
assistant_key = "{helper}"

[wifi]
network = "home"
password = '{WIFI}'
country = "US"
"""


@pytest.fixture
def folder(computer: Computer) -> Path:
    found = computer.place.host_etc / "setup"
    found.mkdir()
    return found


def result(computer: Computer) -> SetupResult:
    return SetupResult.model_validate_json((computer.place.run / "setup.json").read_bytes())


def everything(root: Path) -> bytes:
    return b"\0".join(p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file() and not p.is_symlink())


# ---------------------------------------------------------------- mistakes

MISTAKES: list[tuple[str, int | None, str]] = [
    ('format = 1\nname = "x', 2, "cannot be understood"),
    ("format = 1\nname = a b\n", 2, "cannot be understood"),
    ("web_server = false\n", None, "format = 1 is missing"),
    ("format = 2\n", 1, "format must be 1"),
    ("format = true\n", 1, "format must be 1"),
    ("format = 1\ncolor = 3\n", 2, "color is not a known name"),
    ('format = 1\nname = "Robot One"\n', 2, "name may have small letters"),
    ('format = 1\nname = "-x"\n', 2, "no hyphen at the ends"),
    ("format = 1\nname = 7\n", 2, "name must be a text"),
    ('format = 1\nweb_server = "yes"\n', 2, "web_server must be true or false"),
    ('format = 1\npage_password = "secret-14-char"\n', 2, "page_password has fewer than 15"),
    ("format = 1\npage = true\nweb_server = true\n", 2, "page is the old name of web_server"),
    ("format = 1\nsign_in_password = 'Maple-River-Candle-Fox'\n", 2, "is printed in our guide"),
    ("format = 1\nsign_in_password = 'aaaaaaaaaaaaaaaa'\n", 2, "is one character repeated"),
    ("format = 1\nsign_in_password = 'Password password'\n", 2, "is a shorter text repeated"),
    ("format = 1\nsign_in_password = '123456789012345'\n", 2, "goes along the keys"),
    ("format = 1\nsign_in_password = 'qwertyuiopasdfgh'\n", 2, "goes along the keys"),
    ("format = 1\nname = 'the-robot-of-the-lab'\nsign_in_password = 'The Robot of the Lab'\n", 3, "robot's name"),
    ('format = 1\nsign_in_password = "secret-14-char"\n', 2, "fewer than 15"),
    ('format = 1\nssh_keys = "ssh-ed25519 AAAA"\n', 2, "must be a list"),
    ('format = 1\nssh_keys = ["ssh-ed25519 AAAA laptop"]\n', 2, "number 1 is damaged"),
    ('format = 1\nssh_keys = ["command=\\"x\\" ssh-ed25519 AAAA"]\n', 2, "not a public SSH key"),
    ('format = 1\nassistant_key = "-----BEGIN OPENSSH PRIVATE KEY-----"\n', 2, "is a private key"),
    ("format = 1\nwifi = 3\n", 2, "wifi must be a table"),
    ("format = 1\n[wifi]\nssid = 'x'\n", 3, "wifi.ssid is not a known name"),
    ("format = 1\n[wifi]\nnetwork = 'x'\npassword = 'secret7'\n", 4, "wifi.password must have 8 to 63"),
    ("format = 1\n[wifi]\nnetwork = 'x'\npassword = 'secret78'\ncountry = 'us'\n", 5, "two capital letters"),
    ("format = 1\n[wifi]\nnetwork = 'x'\n", 3, "does not know yet"),
    ("format = 1\n[wifi]\npassword = 'secret78'\n", 3, "without a network"),
    ("format = 1\nwifi = { network = 'x', password = 'secret7' }\n", 2, "inline: 8 to 63"),
    ("format = 1\nwifi.network = 'x'\nwifi.password = 'secret7'\n", 3, "dotted: 8 to 63"),
    ("format = 1\n[wifi]\nforget = 'x'\n", 3, "wifi.forget must be a list"),
    ("format = 1\n[wifi]\nforget = ['x', 7]\n", 3, "wifi.forget number 2"),
    ("format = 1\n[wifi]\nnetwork = 'x'\npassword = 'secret78'\nforget = ['x']\n", 5, "shall also be joined"),
]


@pytest.mark.parametrize(("text", "line", "reason"), MISTAKES, ids=[reason for _, _, reason in MISTAKES])
def test_a_mistake_names_line_and_reason_and_changes_nothing(
    computer: Computer, folder: Path, text: str, line: int | None, reason: str
) -> None:
    (folder / "setup.toml").write_text(text)
    assert not setup.apply(computer.place, folder)
    told = result(computer)
    assert (told.ok, told.page) == (False, False)
    assert told.short and len(told.short) <= 18
    assert reason.rpartition(": ")[2] in told.message
    assert (f"line {line}:" in told.message) == (line is not None)
    assert "secret" not in told.message + (folder / "result.txt").read_text()
    assert (folder / "setup.toml").read_text() == text
    assert not computer.place.secrets.exists()
    assert not (computer.root / "etc/hostname").exists()


def test_all_mistakes_are_told_at_once(computer: Computer, folder: Path) -> None:
    (folder / "setup.toml").write_text('format = 1\nname = "A"\nweb_server = 1\n')
    setup.apply(computer.place, folder)
    told = (folder / "result.txt").read_text()
    assert "line 2:" in told and "line 3:" in told


def test_not_text_and_missing(computer: Computer, folder: Path) -> None:
    assert not setup.apply(computer.place, folder)
    assert "missing" in result(computer).message
    (folder / "setup.toml").write_bytes(b"format = 1\nname = '\xff\xfe'\n")
    assert not setup.apply(computer.place, folder)
    assert "line 2: is not plain text" in result(computer).message


@pytest.mark.parametrize(
    ("stored", "given", "line"),
    [
        ({}, 'ssh_keys = ["{key}"]\nassistant_key = "{key}"\n', 3),
        ({"owner": 'from="*.example" {key}\n'}, 'assistant_key = "{key}"\n', 2),  # as somebody had it before us
        ({"rospider-assistant": setup.ASSISTANT + " {key}\n"}, 'ssh_keys = ["{key}"]\n', 2),
    ],
    ids=["in one file", "the owner's was stored", "the assistant's was stored"],
)
def test_no_key_belongs_to_owner_and_assistant(
    computer: Computer, folder: Path, laptop: str, helper: str, stored: dict[str, str], given: str, line: int
) -> None:
    ssh = computer.root / "etc/ssh/rospider"
    ssh.mkdir(parents=True)
    for name, text in stored.items():
        (ssh / name).write_text(text.replace("{key}", laptop))
    (folder / "setup.toml").write_text("format = 1\n" + given.replace("{key}", laptop))
    assert not setup.apply(computer.place, folder)
    assert f"line {line}:" in result(computer).message and "owner's rights" in result(computer).message
    assert {file.name: file.read_text() for file in ssh.iterdir()} == {
        name: text.replace("{key}", laptop) for name, text in stored.items()
    }
    (folder / "setup.toml").write_text("format = 1\n" + given.replace("{key}", helper, 1).replace("{key}", laptop))
    assert setup.apply(computer.place, folder)


# ---------------------------------------------------------------- applying


@pytest.mark.parametrize("ends", ["\n", "\r\n"], ids=["Linux", "Windows"])
@pytest.mark.parametrize("mark", [b"", b"\xef\xbb\xbf"], ids=["plain", "byte order mark"])
def test_applied(computer: Computer, folder: Path, laptop: str, helper: str, ends: str, mark: bytes) -> None:
    place = computer.place
    (folder / "setup.toml").write_bytes(mark + full(laptop, helper).replace("\n", ends).encode())
    (folder / "setup.toml~").write_text(PASSWORD)
    (folder / "System Volume Information").mkdir()
    assert setup.apply(place, folder)
    assert result(computer) == SetupResult(format=1, page=True, ok=True)

    name, n, r, p, salt, wanted = (place.secrets / "web/password").read_text().strip().split("$")
    assert (name, n, r, p) == ("scrypt", "16384", "8", "5")
    made = hashlib.scrypt(PASSWORD.encode(), salt=base64.b64decode(salt), n=2**14, r=8, p=5, maxmem=2**26, dklen=32)
    assert made == base64.b64decode(wanted)
    secret = (place.secrets / "mcp/assistant-key").read_text().strip()
    assert (place.secrets / "web/assistant-key").read_text().strip() == hashlib.sha256(secret.encode()).hexdigest()
    assert all(stat.S_IMODE(f.stat().st_mode) == 0o600 for f in place.secrets.rglob("*") if f.is_file())

    ssh = computer.root / "etc/ssh/rospider"
    assert (ssh / "owner").read_text().strip() == laptop
    assert (
        (ssh / "rospider-assistant").read_text().startswith('restrict,command="nc -N -U /run/rospider/mcp.sock" ssh-')
    )
    net = json.loads(setup.netplan_file(place).read_text())["network"]["wifis"]["wlan0"]
    assert net["access-points"] == {"home": {"password": WIFI, "hidden": True}}
    assert net["regulatory-domain"] == "US"
    assert (computer.root / "etc/hostname").read_text() == "robot-one\n"
    assert "127.0.1.1 robot-one" in (computer.root / "etc/hosts").read_text()
    assert any(call.startswith("nft") and "8443" in call and "5353" in call for call in computer.calls())

    assert {f.name for f in folder.iterdir()} == setup.KEEP
    left = (folder / "setup.toml").read_bytes().removeprefix(mark).decode()
    assert 'sign_in_password = ""   # my note' in left
    assert 'password = ""' in left.partition("[wifi]")[2]
    told = (folder / "result.txt").read_text()
    assert "Web page: https://robot-one.local\n" in told
    assert "was applied" in told and certificate.fingerprint(place) in told
    setup.netplan_file(place).unlink()  # the one place where the Wi-Fi password must stay
    assert PASSWORD.encode() not in everything(computer.root)
    assert WIFI.encode() not in everything(computer.root)


def test_without_changes_nothing_is_written_again(computer: Computer, folder: Path, laptop: str, helper: str) -> None:
    (folder / "setup.toml").write_text(full(laptop, helper))
    setup.apply(computer.place, folder)

    def state() -> dict[str, int]:
        kept = [computer.place.secrets, computer.root / "etc", computer.place.host_var]
        files = [f for at in kept for f in at.rglob("*") if f.is_file() and f.name != "result.txt"]
        return {str(f): f.stat().st_mtime_ns for f in files}

    before = state()
    assert setup.apply(computer.place, folder)
    assert state() == before


def test_missing_lines_change_nothing_and_emptied_ones_take_away(
    computer: Computer, folder: Path, laptop: str, helper: str
) -> None:
    place, file = computer.place, folder / "setup.toml"
    owner = computer.root / "etc/ssh/rospider/owner"
    file.write_text(full(laptop, helper))
    setup.apply(place, folder)
    (place.secrets / "web/sessions.json").write_text("{}")
    file.write_text("format = 1\n")
    assert setup.apply(place, folder)
    assert result(computer).page
    assert (place.secrets / "web/sessions.json").exists()
    assert (computer.root / "etc/hostname").read_text() == "robot-one\n"
    assert laptop in owner.read_text()
    assert (place.secrets / "mcp/assistant-key").exists()

    file.write_text(
        'format = 1\nweb_server = false\nssh_keys = []\nassistant_key = ""\n'
        'sign_in_password = "another long password"\n'
    )
    assert setup.apply(place, folder)
    assert not result(computer).page
    assert not (place.run / "short-address").exists()
    assert not (place.secrets / "web/sessions.json").exists()  # a new password signs out every browser
    assert owner.read_text() == ""
    assert not owner.with_name("rospider-assistant").exists()
    assert not (place.secrets / "web/assistant-key").exists()
    assert not (place.secrets / "mcp/assistant-key").exists()


def test_the_old_names_still_work_and_the_new_ones_are_told(computer: Computer, folder: Path) -> None:
    (folder / "setup.toml").write_text(f'format = 1\npage = true\npage_password = "{PASSWORD}"\n')
    assert setup.apply(computer.place, folder)
    assert result(computer).page and (computer.place.secrets / "web/password").exists()
    assert 'page_password = ""' in (folder / "setup.toml").read_text()
    told = (folder / "result.txt").read_text()
    assert "page is now called web_server." in told and "page_password is now called sign_in_password." in told


def test_a_new_robot_has_a_page_and_no_password(computer: Computer, folder: Path) -> None:
    (folder / "setup.toml").write_bytes((TREE / "host/setup.toml").read_bytes())
    assert setup.apply(computer.place, folder)
    assert result(computer) == SetupResult(format=1, page=True, ok=True)
    assert not (computer.place.secrets / "web/password").exists()
    assert "no password yet" in (folder / "result.txt").read_text()


def test_a_robot_whose_page_was_off_keeps_it_off(computer: Computer, folder: Path) -> None:
    files.write_json(computer.place.host_var / "setup.json", {"name": "robot-old", "page": False})
    (folder / "setup.toml").write_text("format = 1\n")
    assert setup.apply(computer.place, folder)
    assert not result(computer).page


def test_networks_are_added_and_known_ones_need_no_password(computer: Computer, folder: Path) -> None:
    for text in (
        "network = 'one'\npassword = 'password-1'",
        "network = 'two'\npassword = 'password-2'",
        "network = 'one'",
    ):
        (folder / "setup.toml").write_text(f"format = 1\n[wifi]\n{text}\n")
        assert setup.apply(computer.place, folder), result(computer).message
    assert setup.networks(computer.place) == {
        "one": {"password": "password-1", "hidden": True},
        "two": {"password": "password-2", "hidden": True},
    }


def test_known_networks_are_taken_away_once(
    computer: Computer, folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def start(wifi: str) -> bool:
        (folder / "setup.toml").write_text(f"format = 1\n[wifi]\n{wifi}\n")
        return setup.apply(computer.place, folder)

    def known() -> set[str]:
        return {*setup.networks(computer.place)}

    for name in ("home", "work"):
        assert start(f"network = '{name}'\npassword = 'secret78'\ncountry = 'US'")
    capsys.readouterr()
    assert start("forget = ['work', 'never heard of']") and known() == {"home"}
    told = (folder / "result.txt").read_text()
    assert 'The robot does not know the Wi-Fi "work" now.' in told and '"never heard of"' in told
    assert '"work"' not in "".join(capsys.readouterr()), "the names of networks do not belong into the log"
    setup.wifi(computer.place, setupfile.Wifi("work", "secret78", ""))  # somebody joins it again, on the page
    for _ in range(2):
        assert setup.apply(computer.place, folder) and known() == {"home", "work"}
    assert 'The Wi-Fi "work" was added again later, so it stays.' in (folder / "result.txt").read_text()
    assert start("") and start("forget = ['work']") and known() == {"home"}

    assert not start("forget = ['work', 'home']") and known() == {"home"}
    assert "only a network cable" in result(computer).message and "only_cable = true" in result(computer).message
    mistyped = "forget = ['home']\nnetwork = 'hoem'\npassword = 'secret78'"
    assert not start(mistyped) and known() == {"home"}, "the robot has never been in the new one"
    assert '"hoem"' not in result(computer).message and "only_cable = true" in result(computer).message
    assert start("network = 'new'\npassword = 'secret78'") and start("forget = ['home']") and known() == {"new"}
    assert 'It still knows: "new".' in (folder / "result.txt").read_text()
    assert start(mistyped.replace("home", "new") + "\nonly_cable = true") and known() == {"hoem"}
    assert start("forget = ['hoem']\nonly_cable = true") and known() == set()
    assert not setup.netplan_file(computer.place).exists()


def test_a_refused_file_keeps_the_page_as_it_was(computer: Computer, folder: Path, laptop: str, helper: str) -> None:
    (folder / "setup.toml").write_text(full(laptop, helper))
    setup.apply(computer.place, folder)
    (folder / "setup.toml").write_text("format = 1\nweb_server = maybe\n")
    computer.calls_file.write_text("")
    assert not setup.apply(computer.place, folder)
    told = result(computer)
    assert told.page and not told.ok and "line 2" in told.message
    assert (computer.place.run / "short-address").exists()
    assert any("8443" in call for call in computer.calls())


def test_a_name_is_made_once(computer: Computer, folder: Path) -> None:
    (folder / "setup.toml").write_text("format = 1\n")
    setup.apply(computer.place, folder)
    name = (computer.root / "etc/hostname").read_text().strip()
    assert name.startswith("robot-") and len(name) == 10
    setup.apply(computer.place, folder)
    assert (computer.root / "etc/hostname").read_text().strip() == name


def test_only_the_card_of_the_start_counts(computer: Computer) -> None:
    """A USB stick with the same label is not read."""
    blocks = computer.root / "sys/class/block"
    blocks.mkdir(parents=True)
    for disk, part in (("mmcblk0", "mmcblk0p2"), ("mmcblk0", "mmcblk0p3"), ("sda", "sda1")):
        real = computer.root / f"sys/devices/{disk}/{part}"
        real.mkdir(parents=True)
        (blocks / part).symlink_to(real)
    tools = computer.root / "tools"
    (tools / "findmnt").write_text("#!/bin/sh\necho /dev/mmcblk0p3\n")
    (tools / "blkid").write_text("#!/bin/sh\necho /dev/sda1\necho /dev/mmcblk0p2\n")
    assert setup.partition(computer.place) == "/dev/mmcblk0p2"
    (tools / "blkid").write_text("#!/bin/sh\necho /dev/sda1\n")
    assert setup.partition(computer.place) is None


def test_a_card_whose_partition_is_not_found_changes_nothing(computer: Computer, folder: Path) -> None:
    """The file in the other folder came with the system. It is not the owner's."""
    place = computer.place
    (computer.root / "tools/findmnt").write_text("#!/bin/sh\necho /dev/mmcblk0p3\n")
    (computer.root / "tools/blkid").write_text("#!/bin/sh\nexit 2\n")
    (folder / "setup.toml").write_text("format = 1\nname = 'other'\nweb_server = false\n")
    with setup.setup_folder(place) as found:
        assert found == folder
    (place.host_etc / "host.json").write_text('{"board": "test-board", "card": true}')
    with setup.setup_folder(place) as found:
        assert not setup.apply(place, found)
    assert "missing" in result(computer).message
    assert not (place.host_var / "setup.json").exists()


def test_what_the_card_holds_already_is_not_written_again(
    computer: Computer, folder: Path, laptop: str, helper: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(setup, "wall_time", lambda: "")  # so early in the start the clock is not set
    (folder / "setup.toml").write_text(full(laptop, helper))
    left = ("result.txt", "certificate.pem", "certificate-for-browsers.crt")

    def state() -> dict[str, int]:
        for name in left:
            (folder / name).chmod(0o700)  # as every file of the partition looks
        return {name: (folder / name).stat().st_ino for name in left}

    assert setup.apply(computer.place, folder)
    before = state()
    assert setup.apply(computer.place, folder)
    assert state() == before


def test_a_network_tool_that_refuses_leaves_everything_as_it_was(
    computer: Computer, folder: Path, laptop: str, helper: str
) -> None:
    """For example because another file in /etc/netplan is broken."""
    place = computer.place
    (folder / "setup.toml").write_text("format = 1\nssh_keys = []\n[wifi]\nnetwork = 'old'\npassword = 'password-1'\n")
    assert setup.apply(place, folder)
    before = everything(computer.root / "etc/ssh") + everything(place.secrets) + everything(place.root / "etc/netplan")
    (computer.root / "tools/netplan").write_text("#!/bin/sh\necho 'other.yaml is broken' >&2\nexit 1\n")
    (folder / "setup.toml").write_text(full(laptop, helper))
    assert not setup.apply(place, folder)
    assert "Nothing was changed" in (folder / "result.txt").read_text()
    after = everything(computer.root / "etc/ssh") + everything(place.secrets) + everything(place.root / "etc/netplan")
    assert after == before


def test_a_card_that_is_full_in_the_middle_is_told_as_it_is(
    computer: Computer, folder: Path, laptop: str, helper: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_card(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(setup, "computer_name", full_card)
    (folder / "setup.toml").write_text(full(laptop, helper))
    assert not setup.apply(computer.place, folder)
    told = (folder / "result.txt").read_text()
    assert "ONLY IN PART" in told and "No space left" in told and "Nothing was changed" not in told
    assert not result(computer).ok


# ---------------------------------------------------------------- power cuts


class PowerCut(BaseException):
    pass


STEPS = [(setup, "write"), (setup, "write_json"), (certificate, "write"), (setup, "remove"), (setup, "overwrite")]


def cut_before_step(monkeypatch: pytest.MonkeyPatch, number: int) -> None:
    """Every earlier step is on the card, no later one."""
    done = 0

    def wrap(inner: Callable[..., object]) -> Callable[..., object]:
        def step(*arguments: object, **more: object) -> object:
            nonlocal done
            if done == number:
                raise PowerCut
            done += 1
            return inner(*arguments, **more)

        return step

    for module, name in STEPS:
        monkeypatch.setattr(module, name, wrap(getattr(module, name)))


def final(computer: Computer, folder: Path) -> dict[str, object]:
    place = computer.place
    return {
        "told": json.loads((place.run / "setup.json").read_text()),
        "file": (folder / "setup.toml").read_text().replace(" ", ""),
        "ssh": [(f.name, f.read_text()) for f in sorted((computer.root / "etc/ssh/rospider").iterdir())],
        "network": setup.networks(place),
        "name": (computer.root / "etc/hostname").read_text(),
        "secrets": sorted(f.name for f in place.secrets.rglob("*")),
        "note": (place.host_var / "erasing.json").exists(),
    }


def test_a_power_cut_before_each_step_leads_to_the_same_end(
    computer: Computer, folder: Path, laptop: str, helper: str
) -> None:
    file, text = folder / "setup.toml", full(laptop, helper)
    file.write_text(text)
    assert setup.apply(computer.place, folder)
    wanted, number = final(computer, folder), 0
    while True:
        for part in ("etc/ssh", "etc/rospider", "etc/netplan", "var/lib/rospider-host"):  # a new card
            (computer.root / part).rename(computer.root / f"old-{number}-{part.replace('/', '-')}")
        computer.place.host_var.mkdir()
        file.write_text(text)
        cut = False
        with pytest.MonkeyPatch.context() as patch:
            cut_before_step(patch, number)
            try:
                setup.apply(computer.place, folder)
            except PowerCut:
                cut = True
        if not cut:
            break
        assert setup.apply(computer.place, folder), f"step {number}: {result(computer).message}"
        assert final(computer, folder) == wanted, f"step {number}"
        assert (computer.place.secrets / "web/password").read_text().startswith("scrypt$")
        for part in ("etc/ssh", "etc/rospider", "etc/netplan"):
            assert (computer.root / part).exists()
        number += 1
    assert number > 15


def test_what_a_power_cut_left_of_a_file_goes_with_the_next_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It may hold a password or a key, and there would be one more after each cut."""
    file, others = tmp_path / "password", tmp_path / ".password.txt.12345678-12345678"
    others.write_text("of a file with another name")

    def cut(*_: object) -> None:
        raise PowerCut

    def nothing(*_: object, **__: object) -> None: ...

    def left() -> list[Path]:
        return sorted(tmp_path.glob(".password.*"))

    with monkeypatch.context() as patch:  # what is still there when the power has gone
        patch.setattr(Path, "replace", cut)
        patch.setattr(Path, "unlink", nothing)
        with pytest.raises(PowerCut):
            files.write(file, "new")
    assert len(left()) == 2
    files.write(file, "newer")
    assert len(left()) == 2  # in the same start somebody may still be writing it
    (tmp_path / "next-start").write_text("0123abcd-1111-2222-3333-444455556666\n")
    monkeypatch.setattr(files, "BOOT", tmp_path / "next-start")
    assert not files.write(file, "newer")  # nothing new is written, and still it is tidied up
    assert left() == [others]
    assert file.read_text() == "newer"


def test_half_overwritten_passwords_are_finished(computer: Computer, folder: Path, laptop: str, helper: str) -> None:
    """A card writes in blocks: any beginning of the new content can stand before the end of the old one."""
    raw = full(laptop, helper).encode()
    blanks = setupfile.blank(raw)
    note, file = computer.place.host_var / "erasing.json", folder / "setup.toml"
    for cut in range(blanks.spans[0][0], blanks.spans[-1][1] + 2):
        torn = blanks.same_length[:cut] + raw[cut:]
        files.write_json(note, {"text": blanks.same_length.decode("latin-1"), "spans": blanks.spans})
        file.write_bytes(torn)
        given, _ = setupfile.read(setup.finish_erasing(computer.place, file, torn))
        assert given.sign_in_password in ("", PASSWORD), cut
        assert given.wifi and given.wifi.password in ("", WIFI), cut
        assert given.sign_in_password or PASSWORD[3:].encode() not in file.read_bytes(), cut


def test_a_setup_file_emptied_by_a_power_cut_comes_back(
    computer: Computer, folder: Path, laptop: str, helper: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the check of the file system leaves when FAT had freed the old file and not yet noted the new one."""
    file, real = folder / "setup.toml", files.write
    file.write_text(full(laptop, helper))

    def cut(path: Path, *rest: Any) -> bool:
        if path == file:
            raise PowerCut
        return real(path, *rest)

    with monkeypatch.context() as patch:
        patch.setattr(setup, "write", cut)
        with pytest.raises(PowerCut):
            setup.apply(computer.place, folder)
    file.write_bytes(b"")
    assert setup.apply(computer.place, folder), result(computer).message
    assert tomllib.loads(file.read_text())["name"] == "robot-one"
    assert PASSWORD not in file.read_text() and not (computer.place.host_var / "erasing.json").exists()


def test_a_file_is_on_the_card_under_its_name_when_writing_returns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FAT writes where a renamed file lies only when that file is synchronized again."""
    done: list[str] = []
    sync, replace = os.fsync, Path.replace

    def syncing(file: int) -> None:
        done.append("folder" if stat.S_ISDIR(os.fstat(file).st_mode) else "file")
        sync(file)

    def replacing(old: Path, new: Path) -> Path:
        done.append("rename")
        return replace(old, new)

    monkeypatch.setattr(os, "fsync", syncing)
    monkeypatch.setattr(Path, "replace", replacing)
    files.write(tmp_path / "one", "text")
    assert done == ["file", "rename", "file", "folder"]


def test_a_file_corrected_after_the_power_cut_is_not_taken_for_a_half_erased_one(laptop: str, helper: str) -> None:
    raw = full(laptop, helper).encode()
    blanks = setupfile.blank(raw)
    assert not setupfile.half_erased(raw.replace(PASSWORD.encode(), PASSWORD[::-1].encode()), blanks)
    assert not setupfile.half_erased(raw.replace(b"robot-one", b"robot-two"), blanks)
    assert not setupfile.half_erased(raw + b"\n", blanks)


@pytest.mark.parametrize(
    "text",
    [
        'sign_in_password = "a \\" quote and more"',
        "sign_in_password = 'single quotes here'",
        'sign_in_password = """three quotes around"""',
        '"sign_in_password" = "key in quotes, too"',
        '# sign_in_password = "not this one, please"\nsign_in_password = "but this one, please"',
        'name = "but this one, please"\nsign_in_password = "but this one, please"',
        'wifi = { network = "n", password = "inline table" }',
        'wifi.network = "n"\nwifi.password = "dotted name"',
        'sign_in_password = "\u00e4\u00f6\u00fc letters of two bytes"',
    ],
)
def test_passwords_are_found_in_every_form(text: str) -> None:
    raw = text.encode()
    blanks = setupfile.blank(raw)
    before, after = tomllib.loads(text), tomllib.loads(blanks.same_length.decode())
    assert len(blanks.same_length) == len(raw) and len(blanks.spans) == 1
    assert after == tomllib.loads(blanks.short.decode())
    assert not after.get("sign_in_password") and not after.get("wifi", {}).get("password")
    assert before.keys() == after.keys() and before.get("name") == after.get("name")


# ---------------------------------------------------------------- certificate


def handshake(server: ssl.SSLContext, client: ssl.SSLContext, name: str) -> str | None:
    to_server, to_client = ssl.MemoryBIO(), ssl.MemoryBIO()
    one = client.wrap_bio(to_client, to_server, server_hostname=name)
    two = server.wrap_bio(to_server, to_client, server_side=True)
    for _ in range(10):
        for side in (one, two):
            try:
                side.do_handshake()
            except ssl.SSLWantReadError:
                continue
    return one.version()


def test_the_certificate_is_trusted_for_its_name_only(computer: Computer, tmp_path: Path) -> None:
    place = computer.place
    assert certificate.ensure(place, "robot-one")
    assert not certificate.ensure(place, "robot-one")
    folder = certificate.folder(place)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(folder / "certificate.pem", folder / "certificate-key.pem")
    for trusted in ((folder / "certificate.pem").read_text(), certificate.signer(place)):
        (tmp_path / "trusted.pem").write_text(trusted)
        client = ssl.create_default_context(cafile=str(tmp_path / "trusted.pem"))
        assert handshake(server, client, "robot-one.local")
        with pytest.raises(ssl.SSLCertVerificationError):
            handshake(server, client, "other.local")
    end = certificate.ends(folder / "certificate.pem")
    assert end and timedelta(days=823) < end - certificate.today(None) <= timedelta(days=825)
    assert certificate.ensure(place, "robot-two")


def test_a_clock_behind_the_release_or_far_ahead_is_not_believed(monkeypatch: pytest.MonkeyPatch) -> None:
    released = datetime(2027, 6, 1, tzinfo=UTC)

    class Clock(datetime):
        now_ = released

        @classmethod
        def now(cls, tz: object = None) -> datetime:
            return cls.now_

    monkeypatch.setattr(certificate, "datetime", Clock)
    for shown, wanted in ((1970, released), (2099, released), (2028, None)):
        Clock.now_ = datetime(shown, 1, 1, tzinfo=UTC)
        assert certificate.today(released) == (wanted or Clock.now_)


def test_a_certificate_near_its_end_is_renewed(computer: Computer) -> None:
    folder = certificate.folder(computer.place)
    folder.mkdir(parents=True)
    key, both = certificate.make("robot-one", datetime.now(UTC) - timedelta(days=certificate.DAYS - 20))
    (folder / "certificate-key.pem").write_text(key)
    (folder / "certificate.pem").write_text(both)
    assert certificate.ensure(computer.place, "robot-one")
