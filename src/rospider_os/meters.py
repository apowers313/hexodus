"""How the computer in the robot is doing: processor, GPU, memory, heat, supply, card, network, our programs.

Only small files of the kernel are read, no program is started, and nothing runs while nobody asks. The accounts of our
programs may read all of them. In a program without network the kernel shows no network either.
Blocking: call it in a thread.
"""

import os
import shutil
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, NamedTuple, cast

from hexodus.wire import clock as robot_clock
from rospider_os.messages.http import GpuMeters, Meters, NetworkMeters, ProgramMeters

SHARED = 1.0  # seconds for which everybody gets the same reading
RECENT = 10.0  # seconds: an older reading is no measure for what goes on now
BETWEEN = 0.3  # seconds between two readings where there is no recent one
SECTOR = 512  # bytes: the unit of the kernel for every disk
SLOWING = ("cpufreq", "devfreq", "throttle", "processor", "cpuidle")  # what cools by working less, not by a fan


def text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def number(path: Path) -> int | None:
    try:
        return int(text(path))
    except ValueError:
        return None


def cores(stat: str) -> list[tuple[int, int]]:
    """/proc/stat: ticks busy and all, first of the whole processor, then of each core."""
    lines = [line.split()[1:9] for line in stat.splitlines() if line.startswith("cpu")]
    ticks = [[int(word) for word in words] for words in lines]
    return [(sum(t) - sum(t[3:5]), sum(t)) for t in ticks]  # without idle and waiting for the card


def share(before: tuple[int, int], now: tuple[int, int]) -> float:
    busy, everything = now[0] - before[0], now[1] - before[1]
    return min(1.0, max(0.0, busy / everything)) if everything > 0 else 0.0


def temperatures(folder: Path = Path("/sys/class/thermal")) -> dict[str, float]:
    """Place -> degrees Celsius."""
    found: dict[str, float] = {}
    for zone in sorted(folder.glob("thermal_zone*")):
        name = text(zone / "type")
        if "pmic" in name.lower():
            continue  # power chips report a fixed value there, not a temperature
        value = number(zone / "temp")
        if value is not None and 0 < value < 150_000:
            found[name.removesuffix("-thermal").removesuffix("_thermal")] = value / 1000
    return found


def _temperature_limits(folder: Path) -> tuple[float | None, float | None]:
    """Where the computer begins to work less, and where it switches itself off."""
    slow, off = list[int](), list[int]()
    for zone in folder.glob("thermal_zone*"):
        off += [
            at
            for kind in zone.glob("trip_point_*_type")
            if text(kind) == "critical" and (at := number(zone / kind.name.replace("_type", "_temp")))
        ]
        for which in zone.glob("cdev*_trip_point"):
            cooler = text(zone / which.name.removesuffix("_trip_point") / "type").lower()
            at = number(zone / f"trip_point_{text(which)}_temp")
            if at and cooler.startswith(SLOWING):
                slow.append(at)
    lowest = [min((t / 1000 for t in found if t > 0), default=None) for found in (slow, off)]
    return lowest[0], lowest[1]


class _Look(NamedTuple):
    """What only grows: two of them make a rate."""

    at: float
    cores: list[tuple[int, int]]
    written: int | None
    network: dict[str, tuple[int, int]]
    used: dict[str, int]  # microseconds of processor time, by program


class Reader:
    def __init__(
        self,
        folder: Path | None,  # on the card; None: nothing is said about the card
        root: Path = Path("/"),
        clock: Callable[[], float] = robot_clock.now,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._folder, self._root, self._clock, self._sleep = folder, root, clock, sleep
        self._sys, self._lock = root / "sys", threading.Lock()
        self._before: _Look | None = None
        self._last: Meters | None = None
        self._starts: dict[str, float] = {}
        self._restarts: dict[str, int] = {}
        self._most_usb = 0
        # What does not change while the computer runs.
        self._limits = _temperature_limits(self._sys / "class/thermal")
        # ponytail: the first group of cores speaks for all; a board with slow and fast cores needs one meter for each.
        self._cpufreq = self._sys / "devices/system/cpu/cpufreq/policy0"
        self._usual = number(self._cpufreq / "scaling_max_freq") or 0
        self._programs = self._folder_of_programs()

    def read(self) -> Meters:
        with self._lock:
            now = self._clock()
            if self._last and now - self._last.now < SHARED:
                return self._last
            if self._before is None or now - self._before.at > RECENT:
                self._before = self._look()
                self._sleep(BETWEEN)
            look = self._look()
            self._last = self._meters(self._before, look)
            self._before = look
            return self._last

    def see_programs(self) -> None:
        """Counts restarts. Called now and then also while nobody looks: a program that starts again and again shows."""
        with self._lock:
            self._see(self._running())

    # ------------------------------------------------------------ what grows

    def _look(self) -> _Look:
        network = {
            card.name: (number(card / "statistics/rx_bytes") or 0, number(card / "statistics/tx_bytes") or 0)
            for card in self._cards()
        }
        used: dict[str, int] = {}
        for unit in self._units():
            words = text(unit / "cpu.stat").split()
            used[_name(unit)] = int(words[1]) if words[:1] == ["usage_usec"] else 0
        return _Look(self._clock(), cores(text(self._root / "proc/stat")), self._written(), network, used)

    def _written(self) -> int | None:
        if self._folder is None:
            return None
        device = self._folder.stat().st_dev
        disk = (self._sys / f"dev/block/{os.major(device)}:{os.minor(device)}").resolve()
        words = text((disk.parent if (disk / "partition").exists() else disk) / "stat").split()
        return int(words[6]) * SECTOR if len(words) > 6 else None

    def _cards(self) -> list[Path]:
        """Network cards that are connected; not those that software makes up."""
        found = sorted((self._sys / "class/net").glob("*"))
        return [card for card in found if (card / "device").exists() and text(card / "operstate") in ("up", "unknown")]

    # ------------------------------------------------------------ our programs

    def _folder_of_programs(self) -> Path | None:
        """The folder in which systemd keeps what each program uses: the one above our own."""
        own = next((line[3:] for line in text(self._root / "proc/self/cgroup").splitlines() if line[:3] == "0::"), "")
        return self._sys / "fs/cgroup" / Path(own.lstrip("/")).parent if own else None

    def _units(self) -> list[Path]:
        if self._programs is None:
            return []
        # Units with an @ in their name lie one folder deeper.
        return sorted((*self._programs.glob("rospider-*.service"), *self._programs.glob("*/rospider-*.service")))

    def _running(self) -> dict[str, tuple[Path, float]]:
        """Program -> its folder and when it started, seconds after the start of the computer."""
        found: dict[str, tuple[Path, float]] = {}
        for unit in self._units():
            starts = [self._start(process) for process in text(unit / "cgroup.procs").split()]
            if known := [start for start in starts if start is not None]:
                found[_name(unit)] = unit, min(known)
        return found

    def _start(self, process: str) -> float | None:
        # The name of the program stands in brackets and may hold anything.
        words = text(self._root / "proc" / process / "stat").rpartition(")")[2].split()
        return int(words[19]) / os.sysconf("SC_CLK_TCK") if len(words) > 19 else None

    def _see(self, running: Mapping[str, tuple[Path, float]]) -> None:
        for name, (_, start) in running.items():
            self._restarts[name] = self._restarts.get(name, 0) + (self._starts.get(name, start) != start)
            self._starts[name] = start

    def _program(self, before: _Look, now: _Look, name: str, unit: Path, runs: float) -> ProgramMeters:
        words = text(unit / "memory.stat").split()
        used = now.used.get(name, 0) - before.used.get(name, now.used.get(name, 0))
        return ProgramMeters(
            load=max(0.0, used / 1e6 / (now.at - before.at)) if now.at > before.at else 0.0,
            memory=int(words[1]) if words[:1] == ["anon"] else 0,
            memory_limit=number(unit / "memory.max"),
            runs=max(0.0, runs),
            restarts=self._restarts.get(name),
        )

    # ------------------------------------------------------------ the rest

    def _clocks(self) -> tuple[float, float] | None:
        now, most = number(self._cpufreq / "scaling_cur_freq"), number(self._cpufreq / "scaling_max_freq")
        return (now * 1e3, most * 1e3) if now and most else None

    def _gpu(self) -> GpuMeters | None:
        """That of a Jetson. Its driver tells the load; reading it would wake a GPU that has been switched off."""
        for folder in sorted((self._sys / "class/devfreq").glob("*")):
            if not (folder / "device/load").exists():
                continue
            if text(folder / "device/is_railgated") == "yes":
                return GpuMeters(load=0, asleep=True)
            now, most = number(folder / "cur_freq"), number(folder / "max_freq")
            load = number(folder / "device/load") or 0  # of 1000
            clock = (float(now), float(most)) if now and most else None
            return GpuMeters(load=min(1.0, max(0.0, load / 1000)), clock=clock, asleep=False)
        return None

    def _input(self) -> tuple[float, float] | None:
        """Volts and amperes that reach the computer: the first channel of the sensor that every Jetson has."""
        for folder in (self._sys / "class/hwmon").glob("*"):
            if text(folder / "name") == "ina3221":
                volts, amperes = number(folder / "in1_input"), number(folder / "curr1_input")
                if volts is not None and amperes is not None:
                    return volts / 1000, amperes / 1000
        return None

    def _usb_again(self) -> int | None:
        """The kernel numbers the devices of a bus one after the other, also one that comes back.

        ponytail: it begins anew after number 127, and then this count stands still.
        """
        newest: dict[int, int] = {}
        attached = 0
        for device in (self._sys / "bus/usb/devices").glob("*"):
            bus, count = number(device / "busnum"), number(device / "devnum")
            if bus and count:  # an interface of a device has neither
                newest[bus] = max(newest.get(bus, 0), count)
                attached += 1
        if not newest:
            return None
        self._most_usb = max(self._most_usb, sum(newest.values()) - attached)  # one that is away now still counts
        return self._most_usb

    def _meters(self, before: _Look, now: _Look) -> Meters:
        seconds = max(1e-3, now.at - before.at)
        memory = dict(line.split(":", 1) for line in text(self._root / "proc/meminfo").splitlines() if ":" in line)
        up = float(text(self._root / "proc/uptime").split()[0])
        clocks, heat = self._clocks(), temperatures(self._sys / "class/thermal")
        disk = shutil.disk_usage(self._folder) if self._folder else None
        shares = [share(a, b) for a, b in zip(before.cores, now.cores, strict=False)]
        supply, running = self._input(), self._running()
        self._see(running)
        if clocks:
            self._usual = max(self._usual, int(clocks[1] / 1e3))
        network: dict[str, NetworkMeters] = {}
        for name, bytes_ in now.network.items():
            card, old = self._sys / "class/net" / name, before.network.get(name, bytes_)
            errors = (number(card / f"statistics/{way}_errors") or 0 for way in ("rx", "tx"))
            network[name] = NetworkMeters(
                received=max(0, bytes_[0] - old[0]) / seconds,
                sent=max(0, bytes_[1] - old[1]) / seconds,
                errors=sum(errors),
                again=max(0, (number(card / "carrier_up_count") or 0) - 1),
            )
        writing = None if now.written is None or before.written is None else now.written - before.written
        return Meters(
            now=now.at,
            up=up,
            load=shares[0] if shares else 0.0,
            cores=shares[1:],
            clock=clocks,
            slowed=clocks[1] / 1e3 < self._usual if clocks else None,
            memory=(_kib(memory, "MemAvailable"), _kib(memory, "MemTotal")),
            temperature=max(heat.values(), default=None),
            temperatures=heat,
            slows_at=self._limits[0],
            off_at=self._limits[1],
            gpu=self._gpu(),
            input_voltage=supply[0] if supply else None,
            input_power=round(supply[0] * supply[1], 3) if supply else None,
            storage=(disk.free, disk.total) if disk else None,
            written=now.written,
            writing=None if writing is None else max(0, writing) / seconds,
            network=network,
            usb_again=self._usb_again(),
            programs={
                name: self._program(before, now, name, unit, up - start) for name, (unit, start) in running.items()
            },
        )


def _name(unit: Path) -> str:
    return unit.name.removeprefix("rospider-").removesuffix(".service").replace("-", "_")


def _kib(memory: Mapping[str, str], name: str) -> int:
    return int(memory.get(name, "0").split()[0]) * 1024


def flat(meters: Meters | Mapping[str, Any]) -> dict[str, str]:
    """Name -> value as text, with a point between the names of parts: gpu.load, programs.guard.memory."""
    found: dict[str, str] = {}

    def add(name: str, value: Any) -> None:
        if isinstance(value, dict | list | tuple):
            parts = cast("Any", value)
            for key, one in parts.items() if isinstance(value, dict) else enumerate(parts):
                add(f"{name}.{key}" if name else str(key), one)
        elif isinstance(value, float):
            found[name] = f"{value:.4g}" if abs(value) < 1000 else f"{value:.0f}"
        else:
            found[name] = str(value)

    add("", meters.model_dump(mode="json") if isinstance(meters, Meters) else dict(meters))
    return found
