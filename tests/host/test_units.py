"""What must stand in the units of the release. Nothing else notices when one of these lines is lost: the simulator has
a supervisor of its own. That systemd understands the files is checked in test_boards.py, with the ROS sandbox."""

import re
import runpy
import tomllib

import pytest

from rospider_os.paths import TREE

UNITS = TREE / "deploy/units"
LASTING = {  # every program that is always there
    "[Unit] PartOf=rospider.target": "ends and starts with the release",
    "[Unit] StartLimitIntervalSec=0": "systemd never gives up starting it",
    "[Service] Restart=always": "a program that has ended, whatever way, is started again",
}
MUST = {
    "guard": LASTING
    | {
        "[Service] Type=notify": "ready only when it has said so: the watchdog counts from there",
        "[Service] RestartSec=200ms": "temperatures are read again within 5 s (Q6)",
        "[Service] WatchdogSec=1": "a guard that hangs watches no heat and hears no Stop",
        "[Service] WatchdogSignal=SIGKILL": "it writes no memory dump first",
        "[Service] TimeoutStopSec=20": "lying down took up to 13.3 s in the simulator, before it ends",
        "[Service] CPUSchedulingPolicy=fifo": "rounds are on time beside any load (Q21)",
        "[Service] CPUSchedulingPriority=50": "the same",
        "[Service] LimitMEMLOCK=infinity": "it may lock its memory, so that no round waits for the card",
        "[Service] OOMScoreAdjust=-1000": "never ended when memory runs out (Q22)",
    },
    "motion": LASTING
    | {
        "[Service] Type=notify": "a gait is loaded before the watchdog counts",
        "[Service] RestartSec=1": "the robot can walk again soon",
        "[Service] WatchdogSec=10": "a gait that hangs keeps the only place at the guard, and nobody could walk",
        "[Service] Nice=-10": "plans are on time",
        "[Service] LimitMEMLOCK=infinity": "it may lock its memory, so that no plan waits for the card",
        "[Service] OOMScoreAdjust=-500": "ended after the comforts, before the guard",
    },
    "web": LASTING
    | {
        "[Service] Type=notify": "the check of a new release waits for it",
        "[Service] RestartSec=1": "the page with its Stop is back soon",
        "[Service] WatchdogSec=30": "a page that hangs has no Stop",
    },
    "camera": LASTING
    | {
        "[Service] Type=notify": "the watchdog counts from there",
        "[Service] WatchdogSec=30": "at least 10: it is fed while the graphics processor is given time (9.4)",
    },
    "lidar": LASTING
    | {
        "[Service] Type=notify": "the watchdog counts from there",
        "[Service] WatchdogSec=30": "a program that hangs gives no scans",
    },
    "recorder": LASTING
    | {
        "[Service] Type=notify": "the watchdog counts from there",
        "[Service] WatchdogSec=30": "a program that hangs records no fault",
        "[Service] Nice=10": "a video slows nothing that matters",
        "[Service] IOSchedulingClass=idle": "nor does its writing",
    },
    "ros-bridge": {
        "[Unit] StartLimitIntervalSec=0": LASTING["[Unit] StartLimitIntervalSec=0"],
        "[Service] Restart=on-failure": "with ROS switched off it ends for good, with success",
    },
    "ros@": {
        "[Service] Restart=no": "a program of the owner that starts again would walk again by itself",
        "[Service] MemoryMax=300M": "a mistake of the owner costs the owner's program",
    },
    "mcp@": {"[Service] MemoryMax=128M": "a connection of the assistant takes nothing from the others"},
}


@pytest.mark.parametrize("name", MUST)
def test_lines_that_keep_a_promise(name: str) -> None:
    section, found = "", dict[str, str]()
    for line in (UNITS / f"rospider-{name}.service").read_text().splitlines():
        if line.startswith("["):
            section = line
        elif "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            found[f"{section} {key}"] = value  # the last one counts
    lost = {
        line: why for line, why in MUST[name].items() if found.get(line.partition("=")[0]) != line.partition("=")[2]
    }
    assert not lost


def test_every_program_of_the_release_is_in_the_table() -> None:
    there = {file.stem.removeprefix("rospider-") for file in UNITS.glob("*.service")}
    assert there == {*MUST, "settings"}  # runs once, before all others


@pytest.mark.parametrize("board", ["jetson-nano", "jetson-orin", "raspberry-pi"])
def test_every_program_but_the_guard_has_a_ceiling_of_memory(board: str) -> None:
    """One that takes ever more is ended itself, before the computer has none left (Q22). host/install writes them."""
    folder = TREE / "boards" / board
    limits = runpy.run_path(str(TREE / "host/install"))["limits"](
        tomllib.loads((folder / "board.toml").read_text()), folder
    )
    ceilings = {
        unit.removeprefix("rospider-").removesuffix(".service"): int(found[1])
        for unit, text in limits.items()
        if (found := re.search(r"^MemoryMax=(\d+)M$", text, re.M))
    }
    assert ceilings.keys() == MUST.keys() - {"guard", "ros@"}
    assert ceilings["recorder"] >= 47 + 2 * 8  # what it took while a video was recorded, and what a slow card holds up


def test_at_shutdown_the_guard_ends_before_the_service_that_keeps_the_robot_limp() -> None:
    """systemd ends units in the reverse of the order in which they start."""
    unit = TREE / "host/files/etc/systemd/system/rospider-update@.service"
    assert "Before=rospider-guard.service" in unit.read_text().partition("[Service]")[0].splitlines()
