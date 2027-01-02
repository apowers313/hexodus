"""What the computer in the robot can tell about itself (GET computer). Blocking: call it in a thread."""

import ctypes
import fcntl
import ipaddress
import os
import shutil
import socket
import struct
import threading
from datetime import UTC, datetime
from pathlib import Path

from hexodus.wire import clock
from hexodus_robot import paths
from hexodus_robot.messages.http import ComputerInfo, NetworkInfo
from hexodus_robot.meters import cores, share, temperatures, text

SIOCGIFADDR, SIOCGIWESSID = 0x8915, 0x8B1B


def wall_time(at: float | None = None) -> str | None:
    """RFC 3339, now or at a time of the robot's clock. None while the clock is not set."""
    if not clock.is_set():
        return None
    now = datetime.now(UTC).timestamp() - (0 if at is None else clock.now() - at)
    return datetime.fromtimestamp(now, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def addresses() -> dict[str, str]:
    """Network interface -> its address, without loopback."""
    # ponytail: IPv4 only; add /proc/net/if_inet6 when a home network without IPv4 turns up.
    found: dict[str, str] = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        # Not with if_nameindex(): it needs a netlink socket, which the unit of this program forbids.
        for name in sorted(entry.name for entry in Path("/sys/class/net").iterdir()):
            try:
                answer = fcntl.ioctl(sock, SIOCGIFADDR, struct.pack("256s", name.encode()[:15]))
            except OSError:
                continue  # has none
            address = socket.inet_ntoa(answer[20:24])
            if not address.startswith("127."):
                found[name] = address
    return found


def interface_has(interface: str, address: str) -> bool:
    """Whether this address of the robot, IPv4 or IPv6, belongs to that network interface."""
    address = address.partition("%")[0]
    if ":" not in address:
        return addresses().get(interface) == address
    lines = [line.split() for line in text(Path("/proc/net/if_inet6")).splitlines()]
    own = {ipaddress.IPv6Address(int(words[0], 16)) for words in lines if words[-1] == interface}
    return ipaddress.IPv6Address(address) in own


def has_wifi() -> bool:
    return any((entry / "phy80211").exists() for entry in Path("/sys/class/net").iterdir())


def network_of(address: str) -> str:
    """All addresses that one device can take for itself: for IPv4 one, for IPv6 the /64."""
    try:
        ip = ipaddress.ip_address(address.partition("%")[0])
    except ValueError:  # the local socket has no address
        return address
    return address if ip.version == 4 else str(ipaddress.ip_network((ip, 64), strict=False))


def own_networks() -> set[str]:
    """The IPv6 networks in which this computer stands, the one of the cable or the Wi-Fi itself (fe80::) included."""
    found = [line.split()[0] for line in text(Path("/proc/net/if_inet6")).splitlines()]
    return {network_of(str(ipaddress.IPv6Address(int(digits, 16)))) for digits in found}


def _wifi_name(interface: str) -> str | None:
    name = ctypes.create_string_buffer(33)
    request = bytearray(struct.pack("16sPHH4x", interface.encode()[:15], ctypes.addressof(name), 32, 0))
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            fcntl.ioctl(sock, SIOCGIWESSID, request)
    except OSError:
        return None  # no Wi-Fi, or a kernel without this question
    return name.value.decode("utf-8", "replace") or None


def _signal(interface: str) -> int | None:
    for line in text(Path("/proc/net/wireless")).splitlines():
        words = line.split()
        if words and words[0] == f"{interface}:" and len(words) > 3:
            return int(float(words[3]))
    return None


def bars(signal: int) -> int:
    """1 weak, 2 fair, 3 good, 4 strong."""
    # From -67 dBm on makers of access points promise calls without gaps, under -75 much gets lost. # not measured
    return 1 + sum(signal >= limit for limit in (-75, -67, -60))


def network() -> NetworkInfo:
    found = addresses()
    wifi = next((name for name in found if _wifi_name(name)), None)
    signal = _signal(wifi) if wifi else None
    return NetworkInfo(
        can_join=True if has_wifi() and (paths.run_dir() / "network.sock").exists() else None,
        name=_wifi_name(wifi) if wifi else None,
        signal=signal,
        bars=None if signal is None else bars(signal),
        addresses=list(found.values()),
    )


class Computer:
    def __init__(self, title: str, folder: Path) -> None:
        self._title, self._folder = title, folder
        self._lock = threading.Lock()
        self._before = (0, 0)  # busy and all ticks at the last question: at first, since the start of the computer
        self._load = 0.0

    def _share(self) -> float:
        now = cores(text(Path("/proc/stat")))[0]
        with self._lock:
            if now[1] > self._before[1]:
                self._before, self._load = now, share(self._before, now)
            return self._load

    def info(self) -> ComputerInfo:
        memory = dict(line.split(":", 1) for line in text(Path("/proc/meminfo")).splitlines())
        disk = shutil.disk_usage(self._folder)
        return ComputerInfo(
            now=clock.now(),
            title=self._title,
            up=float(text(Path("/proc/uptime")).split()[0]),
            clock_set=clock.is_set(),
            temperature=max(temperatures().values(), default=None),
            load=self._share(),
            memory=(int(memory["MemAvailable"].split()[0]) * 1024, int(memory["MemTotal"].split()[0]) * 1024),
            storage=(disk.free, disk.total),
            network=network(),
        )


def room_folder() -> Path:
    """Where recordings, pictures and videos need the room: maybe a partition of its own. A robot without a recorder has
    no such folder."""
    kept = paths.var_dir() / "recordings"
    return kept if kept.is_dir() else paths.var_dir() / "web"


def read_only(folder: Path) -> bool:
    """A damaged card is switched to read-only by the kernel."""
    return bool(os.statvfs(folder).f_flag & os.ST_RDONLY)
