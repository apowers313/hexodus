"""host/install on a folder, and the unit files of host and release: hardening, accounts, and systemd's own check."""

import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from rospider_host.setup import PAGE_RULES
from rospider_os.paths import TREE

UNITS = sorted((TREE / "deploy/units").iterdir())
SERVICES = [unit for unit in UNITS if unit.suffix == ".service"]
HOST_UNITS = sorted((TREE / "host/files/etc/systemd/system").iterdir())
SYSUSERS = (TREE / "host/files/usr/lib/sysusers.d/rospider.conf").read_text()
FAMILIES = {
    "rospider-web.service": {"AF_UNIX", "AF_INET", "AF_INET6"},
    "rospider-ros-bridge.service": {"AF_UNIX", "AF_INET", "AF_INET6", "AF_NETLINK"},
    "rospider-ros@.service": {"AF_UNIX", "AF_INET", "AF_INET6", "AF_NETLINK"},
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
    for name in ("curl", "nc", "netplan", "nft", "openssl", "ssh-keygen", "sshd", "systemd-run"):
        (tools / name).touch()
    units = tmp_path / "root/usr/lib/systemd/system"
    units.mkdir(parents=True)
    (units / "systemd-timesyncd.service").write_text("[Service]\nExecStart=/x\n[Install]\nWantedBy=sysinit.target\n")
    return tmp_path / "root"


def install(root: Path, *more: str) -> subprocess.CompletedProcess[str]:
    command = [TREE / "host/install", "--root", root, "--board", "jetson-nano", "--robot", "rospider", *more]
    return subprocess.run(command, capture_output=True, text=True)


def content(root: Path) -> dict[str, str]:
    return {str(f.relative_to(root)): f.read_text() for f in root.rglob("*") if f.is_file() and not f.is_symlink()}


# ---------------------------------------------------------------- the installer


def test_everything_is_in_its_place(root: Path) -> None:
    done = install(root, "--power", "lipo-3s", "--owner", "someone")
    assert done.returncode == 0, done.stderr
    rules = (root / "etc/udev/rules.d/71-rospider.rules").read_text()
    assert re.search(
        r'idVendor}=="1a86", ATTRS{idProduct}=="55d4", SYMLINK\+="rospider/board", OWNER="rospider-guard"', rules
    )
    assert 'KERNEL=="ttyTHS1", SYMLINK+="rospider/lidar", OWNER="rospider-lidar"' in rules
    guard = (root / "etc/systemd/system/rospider-guard.service.d/50-board.conf").read_text()
    assert "CPUAffinity=3" in guard
    assert "MemoryMax" not in guard
    camera = (root / "etc/systemd/system/rospider-camera.service.d/50-board.conf").read_text()
    assert "CPUAffinity=0 1 2" in camera
    assert "MemoryMax=700M" in camera
    assert "BindReadOnlyPaths=-/usr/lib/nvidia-l4t:/opt/rospider/gpu" in camera
    assert "RuntimeWatchdogSec=16" in (root / "etc/systemd/system.conf.d/50-rospider.conf").read_text()
    assert json.loads((root / "etc/rospider-host/host.json").read_text())["owner"] == "someone"
    assert (root / "etc/systemd/system/sockets.target.wants/rospider-update.socket").is_symlink()
    assert (root / "usr/lib/rospider-host/rospider_host/__main__.py").exists()


def test_a_second_run_changes_nothing_and_keeps_the_owners_files(root: Path) -> None:
    keys = root / "home/ubuntu/.ssh/authorized_keys"
    keys.parent.mkdir(parents=True)
    keys.write_text("ssh-ed25519 AAAA one\n")
    assert install(root, "--power", "lipo-3s").returncode == 0
    assert (root / "etc/ssh/rospider/ubuntu").read_text() == "ssh-ed25519 AAAA one\n"
    for file in ("etc/rospider/robot.toml", "etc/rospider-host/setup/setup.toml", "etc/rospider-host/allowed-signers"):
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
    assert "no power" in install(root, "--power", "steam").stderr


def test_the_settings_and_the_setup_file_as_delivered_are_right(root: Path) -> None:
    from rospider_host import setupfile
    from rospider_os import settings

    assert install(root, "--power", "lipo-3s").returncode == 0
    settings.join(root / "etc/rospider/robot.toml")
    given, _ = setupfile.read((root / "etc/rospider-host/setup/setup.toml").read_bytes())
    assert (given.name, given.page, given.ssh_keys, given.wifi) == ("", False, None, None)


# ---------------------------------------------------------------- the unit files


@pytest.mark.parametrize("unit", SERVICES, ids=lambda unit: unit.name)
def test_every_program_of_the_release_is_fenced_in(unit: Path) -> None:
    found = lines(unit)
    assert found["NoNewPrivileges"] == ["yes"]
    assert found["CapabilityBoundingSet"] == [""]
    assert set(found["RestrictAddressFamilies"][0].split()) == FAMILIES.get(unit.name, {"AF_UNIX"})
    assert found.get("PrivateNetwork") == (None if unit.name == "rospider-web.service" else ["yes"])
    assert found["RootDirectory"] == ["/run/rospider/release"]
    assert found["PartOf"] == ["rospider.target"]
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
    wanted = set(" ".join(lines(TREE / "deploy/units/rospider.target")["Wants"]).split())
    assert wanted == {u.name for u in UNITS if "@" not in u.name and u.suffix != ".target"}


def test_two_connections_of_the_assistant_at_most() -> None:
    assert lines(TREE / "deploy/units/rospider-mcp.socket")["MaxConnections"] == ["2"]
    assert lines(TREE / "deploy/units/rospider-mcp@.service")["MemoryMax"] == ["80M"]


def test_the_update_socket_is_for_the_web_program_only() -> None:
    socket = lines(TREE / "host/files/etc/systemd/system/rospider-update.socket")
    assert (socket["SocketUser"], socket["SocketMode"]) == (["rospider-web"], ["0600"])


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
    assert "rospider" not in done.stderr, done.stderr


def test_accounts_device_rules_and_firewall_are_understood(root: Path, shown: Path) -> None:
    assert install(root, "--power", "lipo-3s").returncode == 0
    shutil.copytree(root / "etc", shown / "etc", symlinks=True)
    (shown / "page.nft").write_text(PAGE_RULES)
    accounts = sandbox("systemd-sysusers --dry-run /src/host/files/usr/lib/sysusers.d/rospider.conf")
    assert accounts.returncode == 0
    assert "/src/" not in accounts.stderr, accounts.stderr
    here = f"/src/{shown.relative_to(TREE)}"
    rules = shown / "etc/udev/rules.d/71-rospider.rules"  # the sandbox does not have our accounts
    rules.write_text(re.sub('OWNER="rospider-[a-z]+"', 'OWNER="root"', rules.read_text()))
    others = sandbox(f"""set -e
        udevadm verify {here}/etc/udev/rules.d
        unshare --net sh -ec '
          nft -f {here}/etc/rospider-host/firewall.nft
          nft -f {here}/etc/rospider-host/firewall.nft
          nft -f {here}/page.nft
          nft list ruleset'""")
    assert others.returncode == 0, others.stdout + others.stderr
    ports = re.findall(r"tcp dport (\d+) accept", others.stdout)
    assert ports == ["22", "8443"]
    assert "policy drop" in others.stdout
