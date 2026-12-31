"""The meters of the computer, read from a made-up tree of the files that Linux has."""

import os
from pathlib import Path

import pytest

from rospider_os import meters
from rospider_os.messages.http import Meters
from rospider_os.meters import Reader

GIB = 1024**3
TICK = os.sysconf("SC_CLK_TCK")


def put(root: Path, files: dict[str, object]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(f"{text}\n")


GPU = "sys/devices/platform/57000000.gpu"
WLAN = "sys/devices/pci0/wlan0"
GUARD = "sys/fs/cgroup/system.slice/rospider-guard.service"


@pytest.fixture
def nano(tmp_path: Path) -> Path:
    put(tmp_path, {
        "proc/stat": "cpu 100 0 0 300 0 0 0 0 0 0\ncpu0 50 0 0 150 0 0 0 0 0 0\ncpu1 50 0 0 150 0 0 0 0 0 0\nintr 1",
        "proc/uptime": "1000.00 3000.00",
        "proc/meminfo": "MemTotal: 4000 kB\nMemFree: 100 kB\nMemAvailable: 3000 kB",
        "proc/self/cgroup": "0::/system.slice/rospider-web.service",
        "sys/class/thermal/thermal_zone0/type": "cpu-thermal",
        "sys/class/thermal/thermal_zone0/temp": 61500,
        "sys/class/thermal/thermal_zone0/trip_point_0_type": "critical",
        "sys/class/thermal/thermal_zone0/trip_point_0_temp": 102500,
        "sys/class/thermal/thermal_zone0/trip_point_1_type": "hot",
        "sys/class/thermal/thermal_zone0/trip_point_1_temp": 98500,
        "sys/class/thermal/thermal_zone0/trip_point_2_type": "critical",
        "sys/class/thermal/thermal_zone0/trip_point_2_temp": 96500,
        "sys/class/thermal/thermal_zone0/trip_point_3_type": "active",
        "sys/class/thermal/thermal_zone0/trip_point_3_temp": 50000,
        "sys/class/thermal/thermal_zone0/cdev0/type": "throttle-heavy",
        "sys/class/thermal/thermal_zone0/cdev0_trip_point": 1,
        "sys/class/thermal/thermal_zone0/cdev1/type": "pwm-fan",
        "sys/class/thermal/thermal_zone0/cdev1_trip_point": 3,
        "sys/class/thermal/thermal_zone1/type": "gpu-thermal",
        "sys/class/thermal/thermal_zone1/temp": 58000,
        "sys/class/thermal/thermal_zone2/type": "PMIC-Die",
        "sys/class/thermal/thermal_zone2/temp": 100000,
        "sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq": 1224000,
        "sys/devices/system/cpu/cpufreq/policy0/scaling_max_freq": 1479000,
        f"{GPU}/load": 420,
        f"{GPU}/is_railgated": "no",
        "sys/class/devfreq/57000000.gpu/cur_freq": 460800000,
        "sys/class/devfreq/57000000.gpu/max_freq": 614400000,
        "sys/class/hwmon/hwmon0/name": "cpu",
        "sys/class/hwmon/hwmon1/name": "ina3221",
        "sys/class/hwmon/hwmon1/in1_input": 5080,
        "sys/class/hwmon/hwmon1/curr1_input": 1000,
        f"{WLAN}/operstate": "up",
        f"{WLAN}/carrier_up_count": 3,
        f"{WLAN}/statistics/rx_bytes": 1000,
        f"{WLAN}/statistics/tx_bytes": 5000,
        f"{WLAN}/statistics/rx_errors": 1,
        f"{WLAN}/statistics/tx_errors": 2,
        f"{WLAN}/device/vendor": "x",
        "sys/devices/eth0/operstate": "down",
        "sys/devices/eth0/device/vendor": "x",
        "sys/devices/virtual/lo/operstate": "unknown",
        "sys/bus/usb/devices/usb1/busnum": 1,
        "sys/bus/usb/devices/usb1/devnum": 1,
        "sys/bus/usb/devices/1-2/busnum": 1,
        "sys/bus/usb/devices/1-2/devnum": 2,
        "sys/bus/usb/devices/1-2.1/busnum": 1,
        "sys/bus/usb/devices/1-2.1/devnum": 6,
        f"{GUARD}/cpu.stat": "usage_usec 4000000\nuser_usec 1",
        f"{GUARD}/memory.stat": "anon 8000000\nfile 90000000",
        f"{GUARD}/memory.max": "max",
        f"{GUARD}/cgroup.procs": "688",
        "proc/688/stat": f"688 (rospider (x) guard) S {' '.join(['0'] * 18)} {100 * TICK} 0 0",
        "sys/fs/cgroup/system.slice/rospider-motion.service/cgroup.procs": "",
        "sys/fs/cgroup/system.slice/rospider-setup.service/cgroup.procs": "",
    })  # fmt: skip
    links = {
        "sys/class/devfreq/57000000.gpu/device": GPU,
        "sys/class/net/wlan0": WLAN,
        "sys/class/net/eth0": "sys/devices/eth0",
        "sys/class/net/lo": "sys/devices/virtual/lo",
    }
    for link, to in links.items():
        (tmp_path / link).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / link).symlink_to(tmp_path / to)
    at = tmp_path.stat().st_dev
    part = tmp_path / "sys/devices/mmcblk0/mmcblk0p3"
    put(part, {"partition": 3, "stat": "0 0 0 0 0 0 7"})
    put(part.parent, {"stat": "9 0 8 0 9 0 2000 0"})
    (tmp_path / "sys/dev/block").mkdir(parents=True)
    (tmp_path / f"sys/dev/block/{os.major(at)}:{os.minor(at)}").symlink_to(part)
    return tmp_path


def read(root: Path, second: dict[str, object], seconds: float = 2) -> Meters:
    """Two looks, `seconds` apart, with `second` changed between them."""
    now = [50.0]

    def wait(_: float) -> None:
        now[0] += seconds
        put(root, second)

    return Reader(root, root, clock=lambda: now[0], sleep=wait).read()


def test_a_nano(nano: Path) -> None:
    found = read(nano, {
        "proc/stat": "cpu 200 0 0 400 0 0 0 0 0 0\ncpu0 140 0 0 160 0 0 0 0 0 0\ncpu1 60 0 0 240 0 0 0 0 0 0\nintr 1",
        f"{WLAN}/statistics/tx_bytes": 9000,
        f"{GUARD}/cpu.stat": "usage_usec 4500000",
        "sys/devices/mmcblk0/stat": "9 0 8 0 9 0 6000 0",
    })  # fmt: skip
    assert (found.load, found.cores) == (0.5, [0.9, 0.1])
    assert found.memory == (3000 * 1024, 4000 * 1024)
    assert found.clock == (1.224e9, 1.479e9) and not found.slowed
    assert found.temperatures == {"cpu": 61.5, "gpu": 58.0} and found.temperature == 61.5
    assert (found.slows_at, found.off_at) == (98.5, 96.5)
    assert found.gpu and (found.gpu.load, found.gpu.clock, found.gpu.asleep) == (0.42, (460.8e6, 614.4e6), False)
    assert (found.input_voltage, found.input_power) == (5.08, 5.08)
    assert (found.written, found.writing) == (6000 * 512, 4000 * 512 / 2)
    assert list(found.network) == ["wlan0"]
    wifi = found.network["wlan0"]
    assert (wifi.received, wifi.sent, wifi.errors, wifi.again) == (0, 2000, 3, 2)
    assert found.usb_again == 3  # 4 and 5 are gone, and 3 as well
    assert list(found.programs) == ["guard"]  # one that does not run has no meters
    guard = found.programs["guard"]
    assert (guard.load, guard.memory, guard.memory_limit, guard.runs) == (0.25, 8_000_000, None, 900)


def test_the_gpu_is_not_woken_to_be_measured(nano: Path) -> None:
    put(nano, {f"{GPU}/is_railgated": "yes"})
    (nano / GPU / "load").unlink()
    (nano / GPU / "load").mkdir()  # reading it would fail
    found = read(nano, {})
    assert found.gpu and (found.gpu.load, found.gpu.clock, found.gpu.asleep) == (0, None, True)


def test_slowed_down_is_a_limit_below_the_usual_one(nano: Path) -> None:
    assert read(nano, {"sys/devices/system/cpu/cpufreq/policy0/scaling_max_freq": 918000}).slowed


def test_a_computer_that_tells_nothing_leaves_things_out(tmp_path: Path) -> None:
    put(tmp_path, {"proc/stat": "cpu 1 0 0 1", "proc/uptime": "5 5", "proc/meminfo": "MemTotal: 4 kB"})
    found = read(tmp_path, {})
    assert found.gpu is found.clock is found.temperature is found.input_voltage is found.usb_again is None
    assert Reader(None, tmp_path).read().storage is None
    assert found.network == found.programs == found.temperatures == {} and found.written is None


def test_several_who_look_share_one_reading(nano: Path) -> None:
    now, slept = [50.0], list[float]()

    def wait(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    reader = Reader(nano, nano, clock=lambda: now[0], sleep=wait)
    first = reader.read()
    now[0] += 0.5
    assert reader.read() is first
    now[0] += 1.5
    assert reader.read() is not first
    assert len(slept) == 1  # the one before is new enough to compare with
    now[0] += 60
    reader.read()
    assert len(slept) == 2  # a mean over a minute would say little about now


def test_starts_of_a_program_are_counted(nano: Path) -> None:
    reader = Reader(nano, nano, clock=lambda: 50.0, sleep=lambda _: None)
    reader.see_programs()
    reader.see_programs()
    put(nano, {f"{GUARD}/cgroup.procs": ""})
    reader.see_programs()
    put(nano, {
        f"{GUARD}/cgroup.procs": "900",
        "proc/900/stat": f"900 (rospider-guard) S {' '.join(['0'] * 18)} {900 * TICK} 0 0",
    })  # fmt: skip
    reader.see_programs()
    assert reader.read().programs["guard"].restarts == 1


def test_this_computer() -> None:
    found = Reader(Path.cwd()).read()
    assert 0 <= found.load <= 1 and found.cores and found.memory[1] > GIB
    text = meters.flat(found)
    assert float(text["load"]) == pytest.approx(found.load, abs=0.001) and "cores.0" in text and "programs" not in text
