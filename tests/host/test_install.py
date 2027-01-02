"""host/install on a folder, and the unit files of host and release: hardening, accounts, and systemd's own check."""

import json
import os
import pty
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from tests.host.test_releases import make_release

from hexodus_host.files import Place
from hexodus_host.setup import PAGE_RULES, SHORT_RULES
from hexodus_robot.paths import TREE
from hexodus_robot.sim.packets import packet

UNITS = sorted((TREE / "deploy/units").iterdir())
SERVICES = [unit for unit in UNITS if unit.suffix == ".service"]
HOST_UNITS = sorted((TREE / "host/files/etc/systemd/system").iterdir())
SYSUSERS = (TREE / "host/files/usr/lib/sysusers.d/hexodus.conf").read_text()
FAMILIES = {
    "hexodus-camera.service": {"AF_UNIX", "AF_NETLINK"},
    "hexodus-web.service": {"AF_UNIX", "AF_INET", "AF_INET6"},
    "hexodus-ros-bridge.service": {"AF_UNIX", "AF_INET", "AF_INET6", "AF_NETLINK"},
    "hexodus-ros@.service": {"AF_UNIX", "AF_INET", "AF_INET6", "AF_NETLINK"},
}


def lines(unit: Path) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for line in unit.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            name, _, value = line.partition("=")
            found.setdefault(name, []).append(value)
    return found


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A bare system: only the names of the tools that the installer asks for."""
    tools = tmp_path / "root/usr/bin"
    tools.mkdir(parents=True)
    needed = "curl netplan nft openssl ssh-keygen sshd systemd-run unattended-upgrade wpa_supplicant"
    for name in needed.split():
        (tools / name).touch()
    (tools / "nc").symlink_to("/etc/alternatives/nc-of-the-new-system")  # as Ubuntu has it; leads nowhere here
    units = tmp_path / "root/usr/lib/systemd/system"
    units.mkdir(parents=True)
    (units / "systemd-timesyncd.service").write_text("[Service]\nExecStart=/x\n[Install]\nWantedBy=sysinit.target\n")
    return tmp_path / "root"


def install(root: Path, *more: str | Path, board: str = "jetson-nano") -> subprocess.CompletedProcess[str]:
    command = [TREE / "host/install", "--root", root, "--board", board, "--robot", "rospider", *more]
    return subprocess.run(command, capture_output=True, text=True)


def content(root: Path) -> dict[str, bytes]:
    return {str(f.relative_to(root)): f.read_bytes() for f in root.rglob("*") if f.is_file() and not f.is_symlink()}


# ---------------------------------------------------------------- the installer


def test_everything_is_in_its_place(root: Path) -> None:
    done = install(root, "--power", "lipo-3s", "--owner", "someone")
    assert done.returncode == 0, done.stderr
    rules = (root / "etc/udev/rules.d/71-hexodus.rules").read_text()
    assert re.search(
        r'idVendor}=="1a86", ATTRS{idProduct}=="55d4", SYMLINK\+="hexodus/board", OWNER="hexodus-guard"', rules
    )
    assert 'KERNEL=="ttyTHS1", SYMLINK+="hexodus/lidar", OWNER="hexodus-lidar"' in rules
    guard = (root / "etc/systemd/system/hexodus-guard.service.d/50-board.conf").read_text()
    assert "CPUAffinity=3" in guard
    assert "MemoryMax" not in guard
    camera = (root / "etc/systemd/system/hexodus-camera.service.d/50-board.conf").read_text()
    assert "CPUAffinity=0 1 2" in camera
    assert "MemoryMax=700M" in camera
    assert "BindReadOnlyPaths=-/usr/lib/nvidia-l4t:/opt/hexodus/gpu" in camera
    assert "RuntimeWatchdogSec=16" in (root / "etc/systemd/system.conf.d/50-hexodus.conf").read_text()
    about = json.loads((root / "etc/hexodus-host/host.json").read_text())
    assert about["owner"] == "someone"
    assert about["card"] is True  # so that only the setup file of its partition counts
    assert "nano-power.service" in about["services"]  # for the log
    assert (root / "etc/systemd/system/sockets.target.wants/hexodus-update.socket").is_symlink()
    assert (root / "usr/lib/hexodus-host/hexodus_host/__main__.py").exists()


def test_the_last_text_on_the_display_is_a_packet_of_the_board(root: Path) -> None:
    assert install(root, "--power", "lipo-3s", "--owner", "someone").returncode == 0
    file = root / "usr/lib/systemd/system-shutdown/hexodus-display"
    assert os.access(file, os.X_OK), "systemd passes over what cannot be run"
    board, port = pty.openpty()
    try:
        runpy.run_path(str(file))["show"](os.ttyname(port))
        assert os.read(board, 100) == packet(0x0A, b"\x02\x12Safe to switch off")
    finally:
        os.close(board)
        os.close(port)


def test_a_second_run_changes_nothing_and_keeps_the_owners_files(root: Path) -> None:
    keys = root / "home/ubuntu/.ssh/authorized_keys"
    keys.parent.mkdir(parents=True)
    keys.write_text("ssh-ed25519 AAAA one\n")
    assert install(root, "--power", "lipo-3s").returncode == 0
    assert (root / "etc/ssh/hexodus/ubuntu").read_text() == "ssh-ed25519 AAAA one\n"
    for file in ("etc/hexodus/robot.toml", "etc/hexodus-host/setup/setup.toml", "etc/hexodus-host/release-page"):
        (root / file).write_text("# mine\n")
    before = content(root)
    assert install(root, "--power", "lipo-3s").returncode == 0
    assert content(root) == before


def test_what_is_missing_is_named_before_anything_changes(root: Path) -> None:
    (root / "usr/bin/nft").unlink()
    before = content(root)
    done = install(root, "--power", "lipo-3s")
    assert done.returncode == 1
    assert "nftables" in done.stderr
    assert content(root) == before
    (root / "usr/bin/nft").touch()
    (root / "usr/lib/systemd/system/systemd-timesyncd.service").unlink()  # Ubuntu may have chrony in its place
    done = install(root, "--power", "lipo-3s")
    assert (done.returncode, done.stderr) == (1, "These packages are missing: apt install systemd-timesyncd\n")
    assert not (root / "etc").exists()
    (root / "usr/lib/systemd/system/systemd-timesyncd.service").write_text("[Install]\nWantedBy=sysinit.target\n")
    assert "no power" in install(root, "--power", "steam").stderr


def test_a_system_from_before_the_rename_is_refused_and_stays_as_it_is(root: Path) -> None:
    """The owner's files have other names there, and would stay behind."""
    old = root / "was:etc/rospider-host".removeprefix("was:")
    (old / "setup").mkdir(parents=True)
    (old / "setup/setup.toml").write_text("# mine\n")
    before = content(root)
    done = install(root, "--power", "lipo-3s")
    assert done.returncode == 1
    assert "put-on-spare" in done.stderr
    assert "Nothing was changed." in done.stderr
    assert content(root) == before


def test_the_keys_of_releases_from_before_github_signed_them_go(root: Path) -> None:
    old = root / "etc/hexodus-host/allowed-signers"
    old.parent.mkdir(parents=True)
    old.write_text("# none yet\n")
    assert install(root, "--power", "lipo-3s").returncode == 0
    assert not old.exists()


def test_after_an_own_host_part_the_system_is_no_longer_called_the_signed_one(root: Path) -> None:
    assert install(root, "--power", "lipo-3s").returncode == 0
    told = root / "etc/hexodus-host/system.json"  # as card/put-on-spare writes it
    told.write_text('{"version": "1.3.0", "origin": {"signed": true}}')
    assert install(root, "--power", "lipo-3s").returncode == 0
    assert not told.exists()


def test_a_file_that_a_power_cut_left_empty_is_written_again(root: Path) -> None:
    assert install(root, "--power", "lipo-3s").returncode == 0
    owners = ("etc/hexodus/robot.toml", "etc/hexodus-host/release-page", "etc/hexodus-host/setup/setup.toml")
    before = content(root)
    for file in owners:
        (root / file).write_text("")
    assert install(root, "--power", "lipo-3s").returncode == 0
    assert content(root) == before


def test_everything_is_on_the_card_before_the_computer_may_be_switched_off(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = runpy.run_path(str(TREE / "host/install"))
    kept: list[dict[str, bytes]] = []
    monkeypatch.setattr(os, "sync", lambda: kept.append(content(root)))
    words = ["install", "--root", str(root), "--board", "jetson-nano", "--robot", "rospider", "--power", "lipo-3s"]
    monkeypatch.setattr(sys, "argv", words)
    assert program["main"]() == 0
    assert kept[-1:] == [content(root)]


def test_a_new_card_gets_its_ssh_keys_at_any_start() -> None:
    """Ubuntu makes them in the first start only, and a cut can end that one before they are written."""
    unit = TREE / "boards/jetson-nano/card/mkosi.extra/etc/systemd/system/sshd-keygen.service.d/any-start.conf"
    assert lines(unit) == {"ConditionFirstBoot": [""]}


def test_only_a_system_of_its_maker_gets_automatic_updates(root: Path) -> None:
    own = ("etc/apt/apt.conf.d/52-hexodus", "etc/systemd/system/apt-daily-upgrade.service.d/50-hexodus.conf")
    assert install(root, "--power", "lipo-3s").returncode == 0  # the Nano's is replaced as a whole
    assert not any((root / file).exists() for file in own)
    (root / "usr/bin/unattended-upgrade").unlink()
    assert "apt install unattended-upgrades" in install(root, "--power", "lipo-3s", board="raspberry-pi").stderr
    (root / "usr/bin/unattended-upgrade").touch()
    assert install(root, "--power", "lipo-3s", board="raspberry-pi").returncode == 0
    assert all((root / file).exists() for file in own)
    assert json.loads((root / "etc/hexodus-host/host.json").read_text())["card"] is False


def test_apt_reads_the_rules_for_updates_as_they_are_meant(shown: Path) -> None:
    folder = TREE / "host/updates/etc/apt/apt.conf.d"
    (shown / "50unattended-upgrades").write_text('Unattended-Upgrade::Package-Blacklist { "mine"; };\n')
    shutil.copy(folder / "52-hexodus", shown)
    here = f"/src/{shown.relative_to(TREE)}"
    (shown / "main").write_text(f'Dir::Etc::parts "{here}";')
    done = sandbox(f"APT_CONFIG={here}/main apt-config dump")
    assert "warning" not in done.stderr.lower(), done.stderr
    held = re.findall(r'Package-Blacklist:: "(.*)";', done.stdout)
    assert held[0] == "mine"  # the owner's own rules stay
    for name in ("linux-image-6.8.0-raspi", "nvidia-l4t-kernel", "raspi-firmware"):
        assert any(re.match(rule, name) for rule in held), name
    assert not any(re.match(rule, name) for rule in held for name in ("openssl", "libc6", "openssh-server"))
    assert 'APT::Periodic::Unattended-Upgrade "1";' in done.stdout


def test_a_new_system_starts_with_the_release_it_was_given(root: Path, tmp_path: Path) -> None:
    listed = make_release(tmp_path / "made", "1.2.0", board="jetson-nano")
    listed.with_name("hexodus-robot-1.2.0-test-board.squashfs").rename(
        listed.with_name("hexodus-robot-1.2.0-jetson-nano.squashfs")
    )
    # Signed for the stand-in only: the real gh, which is installed here, refuses it.
    refused = install(root, "--power", "lipo-3s", "--release", listed)
    assert refused.returncode == 1 and "The signature is not this project's" in refused.stderr
    assert not (root / "var/lib/hexodus-host/release").exists()

    assert install(root, "--power", "lipo-3s", "--release", listed, "--unsigned").returncode == 0
    name = f"1.2.0-own.{json.loads(listed.read_text())['sha256'][:8]}"
    assert (root / "var/lib/hexodus-host/release").read_text() == f"good {name}\n"
    assert (root / f"var/lib/hexodus-host/releases/{name}.squashfs").exists()
    origin = json.loads((root / f"var/lib/hexodus-host/releases/{name}.origin").read_text())
    assert origin["by"] == "whoever built this system"  # a card may go to others: no account, no computer
    done = install(root, "--power", "lipo-3s", "--unsigned", "--release", make_release(tmp_path / "made", "1.3.0"))
    assert done.returncode == 1
    assert "for test-board" in done.stderr and "Traceback" not in done.stderr
    assert (root / "var/lib/hexodus-host/release").read_text() == f"good {name}\n"


def test_the_download_folder_can_be_reached_and_the_folder_of_the_releases_cannot() -> None:
    lines_ = (TREE / "host/files/usr/lib/tmpfiles.d/hexodus.conf").read_text().splitlines()
    found = {line.split()[1]: line.split()[2:4] for line in lines_ if not line.startswith("#")}
    place = Place()
    assert found[str(place.fetched)] == ["0711", "root"]  # to pass through, not to put a link in
    assert found[str(place.host_var)] == ["0700", "root"]
    assert place.host_var not in place.fetched.parents


def test_an_ended_judge_starts_the_way_back() -> None:
    folder = TREE / "host/files/etc/systemd/system"
    judge = lines(folder / "hexodus-trial.service")
    assert "RuntimeMaxSec" in judge
    after = lines(folder / judge["OnFailure"][0])
    assert after["ExecStart"][0].endswith("-m hexodus_host end-trial")


def test_the_settings_and_the_setup_file_as_delivered_are_right(root: Path) -> None:
    from hexodus_host import setupfile
    from hexodus_robot import settings

    assert install(root, "--power", "lipo-3s").returncode == 0
    settings.join(root / "etc/hexodus/robot.toml")
    given, _ = setupfile.read((root / "etc/hexodus-host/setup/setup.toml").read_bytes())
    assert (given.name, given.web_server, given.ssh_keys, given.wifi) == ("", None, None, None)


# ---------------------------------------------------------------- the unit files


@pytest.mark.parametrize("unit", SERVICES, ids=lambda unit: unit.name)
def test_every_program_of_the_release_is_fenced_in(unit: Path) -> None:
    found = lines(unit)
    assert found["NoNewPrivileges"] == ["yes"]
    assert found["CapabilityBoundingSet"] == [""]
    assert set(found["RestrictAddressFamilies"][0].split()) == FAMILIES.get(unit.name, {"AF_UNIX"})
    assert found.get("PrivateNetwork") == (None if unit.name == "hexodus-web.service" else ["yes"])
    assert found["RootDirectory"] == ["/run/hexodus/release"]
    assert found["PartOf"] == ["hexodus.target"]
    assert "/run/systemd/journal/stdout" in " ".join(found["BindReadOnlyPaths"])
    assert not any(value[0] in "+!" for name, all_ in found.items() if name.startswith("Exec") for value in all_)


def test_every_account_exists_and_each_program_has_its_own() -> None:
    accounts = set(re.findall(r"^[ug] (\S+)", SYSUSERS, re.M))
    used: dict[str, str] = {}
    for unit in SERVICES:
        found = lines(unit)
        names = [*found["User"], *found.get("Group", []), *" ".join(found.get("SupplementaryGroups", [])).split()]
        assert set(names) <= accounts, unit.name
        used.setdefault(found["User"][0], unit.name)
    assert len(used) == len(SERVICES) - 1  # the bridge and the owner's ROS programs share one
    numbers = re.findall(r"^[ug] \S+\s+(\d+)", SYSUSERS, re.M)
    assert len(numbers) == len(set(numbers))


def test_the_target_starts_every_program() -> None:
    wanted = set(" ".join(lines(TREE / "deploy/units/hexodus.target")["Wants"]).split())
    assert wanted == {u.name for u in UNITS if "@" not in u.name and u.suffix != ".target"}


def test_two_connections_of_the_assistant_at_most() -> None:
    assert lines(TREE / "deploy/units/hexodus-mcp.socket")["MaxConnections"] == ["2"]
    assert lines(TREE / "deploy/units/hexodus-mcp@.service")["MemoryMax"] == ["128M"]


def test_the_update_socket_is_for_the_web_program_only() -> None:
    socket = lines(TREE / "host/files/etc/systemd/system/hexodus-update.socket")
    assert (socket["SocketUser"], socket["SocketMode"]) == (["hexodus-web"], ["0600"])


def sandbox(script: str) -> subprocess.CompletedProcess[str]:
    if not (TREE / ".tools/sandbox/root/usr/bin/systemd-analyze").exists():
        pytest.skip("needs tools/setup --sandbox")
    return subprocess.run([TREE / "tools/sandbox/enter", "bash", "-c", script], capture_output=True, text=True)


@pytest.fixture
def shown() -> Iterator[Path]:
    """A folder that the sandbox sees too."""
    (TREE / "tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TREE / "tmp") as folder:
        yield Path(folder)


def test_systemd_finds_nothing_wrong(shown: Path) -> None:
    """All units together with those of Ubuntu 26.04."""
    names: list[str] = []
    for unit in (*UNITS, *HOST_UNITS):
        # The programs are in the release and on the host, not in the sandbox.
        (shown / unit.name).write_text(re.sub(r"^(Exec\w+=-?)/\S+", r"\1/bin/true", unit.read_text(), flags=re.M))
        names.append(f"/src/{shown.relative_to(TREE)}/{unit.name.replace('@.', '@1.')}")
    done = sandbox(f"systemd-analyze verify --man=no {' '.join(names)}")
    assert done.returncode == 0, done.stderr
    assert "hexodus" not in done.stderr, done.stderr


def test_systemd_understands_the_units_that_a_page_shows(shown: Path) -> None:
    page = (TREE / "docs/how-to/own-program.md").read_text(encoding="utf-8")
    found = dict(re.findall(r"^```ini (\S+)\n(.*?)^```", page, re.MULTILINE | re.DOTALL))
    changed = found.pop("override.conf")
    ours = (TREE / "deploy/units/hexodus-motion.service").read_text()
    (shown / "hexodus-motion.service").write_text(re.sub(r"^(ExecStart=)/\S+", r"\1/bin/true", ours, flags=re.M))
    (shown / "hexodus-motion.service.d").mkdir()
    (shown / "hexodus-motion.service.d/override.conf").write_text(changed)
    for name, text in found.items():
        (shown / name).write_text(text)
    assert len(found) == 2
    names = (f"/src/{shown.relative_to(TREE)}/{name}" for name in ("hexodus-motion.service", *found))
    done = sandbox(f"systemd-analyze verify --man=no {' '.join(names)}")
    assert done.returncode == 0 and str(shown.name) not in done.stderr, done.stderr


def test_accounts_device_rules_and_firewall_are_understood(root: Path, shown: Path) -> None:
    assert install(root, "--power", "lipo-3s").returncode == 0
    shutil.copytree(root / "etc", shown / "etc", symlinks=True)
    (shown / "page.nft").write_text(PAGE_RULES + SHORT_RULES)
    here = f"/src/{shown.relative_to(TREE)}"
    accounts = sandbox(f"""set -e
        cd {here} && mkdir -p new/etc && echo 'ubuntu:x:1000:1000::/home/ubuntu:/bin/bash' > new/etc/passwd
        systemd-sysusers --root=new /src/host/files/usr/lib/sysusers.d/hexodus.conf \\
          $PWD/etc/sysusers.d/hexodus-owner.conf
        cat new/etc/group""")
    assert accounts.returncode == 0, accounts.stderr
    assert "/src/" not in accounts.stderr, accounts.stderr
    # The owner's account opens the sockets for the bridge on a laptop.
    members = {name: who.split(",") for name, _, _, who in (x.split(":") for x in accounts.stdout.splitlines())}
    assert "ubuntu" in members["hexodus-ros"] and "ubuntu" in members["hexodus-sensors"]
    assert "ubuntu" not in members["hexodus-web"]
    rules = shown / "etc/udev/rules.d/71-hexodus.rules"  # the sandbox does not have our accounts
    rules.write_text(re.sub('OWNER="hexodus-[a-z]+"', 'OWNER="root"', rules.read_text()))
    others = sandbox(f"""set -e
        udevadm verify {here}/etc/udev/rules.d
        unshare --net sh -ec '
          nft -f {here}/etc/hexodus-host/firewall.nft
          nft -f {here}/etc/hexodus-host/firewall.nft
          nft -f {here}/page.nft
          nft list ruleset'""")
    assert others.returncode == 0, others.stdout + others.stderr
    ports = re.findall(r"tcp dport (\d+) accept", others.stdout)
    assert ports == ["22", "8443"]
    assert re.findall(r"tcp dport (\d+) redirect to :(\d+)", others.stdout) == [("443", "8443"), ("80", "8080")]
    assert re.search(r"tcp dport 8080 ct original proto-dst 80 accept", others.stdout)  # not for who asks for 8080
    assert "policy drop" in others.stdout


def test_the_release_has_a_place_for_every_folder_that_a_unit_shows() -> None:
    """Nobody can write into a release: when it lacks the folder, the program does not start."""
    made = re.search(r"# Where the host shows its own things\.\n  mkdir -p (.+)", (TREE / "deploy/steps").read_text())
    assert made
    there = {str(f) for name in made[1].split() for f in (Path(name), *Path(name).parents)}
    for unit in SERVICES:
        full = {"/run", "/dev"}  # systemd fills these anew, and can make folders in them
        found = lines(unit)
        for word in " ".join(found.get("BindReadOnlyPaths", []) + found.get("BindPaths", [])).split():
            target = word.lstrip("-").split(":")[-2 if word.endswith(":norbind") else -1]
            inside_another = full & {str(folder) for folder in Path(target).parents}
            assert target in there or inside_another, f"{unit.name}: deploy/steps does not make {target}"
            full.add(target)
