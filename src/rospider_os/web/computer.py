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

from rospider_os import clock
from rospider_os.messages.http import ComputerInfo, NetworkInfo

SIOCGIFADDR, SIOCGIWESSID = 0x8915, 0x8B1B
TIME_ERROR = 5
_libc = ctypes.CDLL(None)
_was_set = False


def clock_set() -> bool:
    """Whether the wall clock has been set from the network or by hand since the start of this program."""
    global _was_set
    if not _was_set:
        # adjtimex with an empty request only asks. The kernel says TIME_ERROR until somebody has set the clock.
        _was_set = _libc.adjtimex(ctypes.create_string_buffer(512)) not in (TIME_ERROR, -1)
    return _was_set


def wall_time(at: float | None = None) -> str | None:
    """RFC 3339, now or at a time of the robot's clock. None while the clock is not set."""
    if not clock_set():
        return None
    now = datetime.now(UTC).timestamp() - (0 if at is None else clock.now() - at)
    return datetime.fromtimestamp(now, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _temperature(folder: Path = Path("/sys/class/thermal")) -> float | None:
    found: list[float] = []
    for zone in folder.glob("thermal_zone*"):
        if "pmic" in _read(zone / "type").lower():
            continue  # power chips report a fixed value there, not a temperature
        try:
            found.append(int(_read(zone / "temp")) / 1000)
        except ValueError:
            continue
    return max((t for t in found if 0 < t < 150), default=None)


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


def network_of(address: str) -> str:
    """All addresses that one device can take for itself: for IPv4 one, for IPv6 the /64."""
    try:
        ip = ipaddress.ip_address(address.partition("%")[0])
    except ValueError:  # the local socket has no address
        return address
    return address if ip.version == 4 else str(ipaddress.ip_network((ip, 64), strict=False))


def own_networks() -> set[str]:
    """The IPv6 networks in which this computer stands, the one of the cable or the Wi-Fi itself (fe80::) included."""
    found = [line.split()[0] for line in _read(Path("/proc/net/if_inet6")).splitlines()]
    return {network_of(str(ipaddress.IPv6Address(int(digits, 16)))) for digits in found}


def _wifi_name(interface: str) -> str | None:
    text = ctypes.create_string_buffer(33)
    request = bytearray(struct.pack("16sPHH4x", interface.encode()[:15], ctypes.addressof(text), 32, 0))
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            fcntl.ioctl(sock, SIOCGIWESSID, request)
    except OSError:
        return None  # no Wi-Fi, or a kernel without this question
    return text.value.decode("utf-8", "replace") or None


def _signal(interface: str) -> int | None:
    for line in _read(Path("/proc/net/wireless")).splitlines():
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
        ticks = [int(word) for word in _read(Path("/proc/stat")).split("\n", 1)[0].split()[1:9]]
        now = (sum(ticks) - ticks[3] - ticks[4], sum(ticks))  # without idle and waiting for the card
        with self._lock:
            busy, everything = now[0] - self._before[0], now[1] - self._before[1]
            if everything > 0:
                self._before, self._load = now, min(1.0, max(0.0, busy / everything))
            return self._load

    def info(self) -> ComputerInfo:
        memory = dict(line.split(":", 1) for line in _read(Path("/proc/meminfo")).splitlines())
        disk = shutil.disk_usage(self._folder)
        return ComputerInfo(
            now=clock.now(),
            title=self._title,
            up=float(_read(Path("/proc/uptime")).split()[0]),
            clock_set=clock_set(),
            temperature=_temperature(),
            load=self._share(),
            memory=(int(memory["MemAvailable"].split()[0]) * 1024, int(memory["MemTotal"].split()[0]) * 1024),
            storage=(disk.free, disk.total),
            network=network(),
        )


def read_only(folder: Path) -> bool:
    """A damaged card is switched to read-only by the kernel."""
    return bool(os.statvfs(folder).f_flag & os.ST_RDONLY)
