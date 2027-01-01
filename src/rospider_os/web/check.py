"""The system check: at every start for the log, and when the page asks (section 9.5). It moves nothing."""

import asyncio
import base64
import re
import shutil
import tempfile
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from hexodus.codes import WARNINGS
from hexodus.wire import clock
from hexodus.wire.clock import is_set as clock_set
from hexodus.wire.messages import Refusal
from hexodus.wire.messages.guard import State
from rospider_os import paths, settings
from rospider_os.messages.http import CheckItem, CheckReport
from rospider_os.robotfile import RobotFile
from rospider_os.robotfile.model import Joint, Sensor
from rospider_os.settings import Joined
from rospider_os.web import address
from rospider_os.web.computer import read_only, room_folder, wall_time
from rospider_os.web.guard import Shared
from rospider_os.web.refused import sentence
from rospider_os.web.robot import robot_name
from rospider_os.web.sensors import Sensors

GIB = 1024**3
LEAST_FREE = 2 * GIB  # the recorder stops there
CERTIFICATE_DAYS = 60
OLD_RELEASE_DAYS = 183
HOST_UPDATE = "host-update"  # the host makes this file in /run/rospider when a newer system waits for the next start

_GUARD_FIX = "Restart the robot. If that does not help, download the log."
_CABLE = (
    "Switch on the robot's power and check the USB cable of the control board. "
    "If it stays silent, press the board's reset button."
)


def _item(name: str, title: str, wrong: str | None, right: str, fix: str = "") -> CheckItem:
    return CheckItem(name=name, title=title, ok=not wrong, text=wrong or right, fix=(fix or None) if wrong else None)


def _not_checked(name: str, title: str, text: str) -> CheckItem:
    return CheckItem(name=name, title=title, text=text)


def _numbered(joint: Joint) -> str:
    """The joint and its servo, for somebody who looks for it on the robot."""
    return joint.title if joint.number is None else f"{joint.title} (servo {joint.number})"


def guard_items(state: State, robot: RobotFile, joined: Joined) -> Iterator[CheckItem]:
    """What the state of the guard tells."""
    titles = {joint.name: _numbered(joint) for joint in robot.joint}
    codes = {warning.code for warning in state.warnings}
    known = state.status != "not_known"
    yield _item("board", "Control board", None if known else "The control board does not answer.", "Answers.", _CABLE)
    if not known:
        for name, title in (("supply", "Servo power"), ("joints", "Servos"), ("tilt", "Tilt sensor")):
            yield _not_checked(name, title, "Not known while the control board is silent.")
    else:
        off = state.supply == "off"
        where = robot.texts.get("supply_switch", "")
        fix = f"Switch it on: {where}." if where else "Switch it on."
        yield _item("supply", "Servo power", "The servos have no power." if off else None, "On.", fix)
        silent = [titles[w.part] for w in state.warnings if w.code == "part_missing" and w.part]
        if off:
            yield _not_checked("joints", "Servos", "Not known without servo power.")
        else:
            text = f"No answer from: {', '.join(silent)}." if silent else None
            yield _item("joints", "Servos", text, f"All {len(titles)} answer.", "Check the cables of these servos.")
        yield _item(
            "tilt", "Tilt sensor", WARNINGS["no_tilt"] if "no_tilt" in codes else None, "Sends its values.", _CABLE
        )
    missing = "motion_missing" in codes
    yield _item("motion", "Walking program", WARNINGS["motion_missing"] if missing else None, "Runs.", _GUARD_FIX)
    if robot.power[joined.owner.power].battery:
        volts = state.battery.judged or state.battery.voltage
        if volts is None or not known:
            yield _not_checked("battery", "Battery", "The voltage is not known.")
        else:
            low = codes & {"battery_low", "battery_empty", "battery_flat"}
            text = f"Too low: {volts:.1f} V." if low else None
            if "battery_warning" in codes:
                text = f"Low: about {state.battery.charge} percent."
            yield _item("battery", "Battery", text, f"{volts:.1f} V.", "Charge it.")


def _calibration(joined: Joined, robot: RobotFile, state: State | None) -> CheckItem:
    if settings.calibration_damaged():
        fix = "The robot works without it. Set level again if you had done so, or delete calibration.toml."
        return _item("calibration", "Calibration", "The file is damaged and not in use.", "", fix)
    if wrong_entry := [m for m in settings.ignored(joined) if m.file == str(settings.calibration_path())]:
        fix = "The robot moves without this entry. Correct it or take it out, then restart the programs."
        return _item("calibration", "Calibration", f"{wrong_entry[0]}.", "", fix)
    other = {w.part for w in state.warnings if w.code == "servo_exchanged"} if state else set[str | None]()
    wrong = ", ".join(_numbered(j) for j in robot.joint if j.name in other)
    text = f"Another servo than the one calibrated: {wrong}." if wrong else None
    used = joined.tilt or any(j.calibrated for j in joined.joint.values())
    good = "In use." if used else "None. The robot does not need one."
    fix = "The robot moves all the same. Turn off its motors: then it forgets the old one. Check the servos after that."
    return _item("calibration", "Calibration", text, good, fix)


def _settings(joined: Joined) -> CheckItem:
    found = settings.mistakes(joined)
    text = f"{found[0]}. The last good settings hold, if there are any, and the robot does not move." if found else None
    return _item("settings", "Settings", text, "Without mistakes.", "Correct the file, then restart the programs.")


def _storage(folder: Path) -> CheckItem:
    title, broken = "Memory card", "The card may be damaged. Save what you need and replace it."
    if read_only(folder):
        return _item("storage", title, "It can only be read, not written.", "", broken)
    try:
        with tempfile.TemporaryFile(dir=folder) as file:
            file.write(b"x")
            file.flush()
    except OSError as error:
        return _item("storage", title, f"It cannot be written: {error.strerror}.", "", broken)
    free = shutil.disk_usage(room_folder()).free
    text = f"Only {free / GIB:.1f} GB are free. Nothing is recorded." if free < LEAST_FREE else None
    return _item("storage", title, text, f"{free / GIB:.1f} GB free.", "Delete files that you do not need.")


def certificate_ends(pem: str) -> datetime:
    """The end of its validity: the second of two times that follow each other. Raises ValueError."""
    lines = pem.partition("-----BEGIN CERTIFICATE-----")[2].partition("-----END")[0]
    found = re.search(
        rb"\x30.(?:\x17\x0d\d{12}Z|\x18\x0f\d{14}Z)(\x17\x0d(\d{12})|\x18\x0f(\d{14}))Z", base64.b64decode(lines), re.S
    )
    if found is None:
        raise ValueError("no certificate")
    text = (found[3] or b"20" + found[2]).decode()
    return datetime.strptime(text, "%Y%m%d%H%M%S").replace(tzinfo=UTC)


def _certificate(path: Path) -> CheckItem:
    try:
        ends = certificate_ends(path.read_text(encoding="ascii"))
    except (OSError, ValueError):
        return _item("certificate", "Certificate", "It cannot be read.", "", "Restart the robot: it makes a new one.")
    if not clock_set():
        return _not_checked("certificate", "Certificate", f"Valid to {ends:%Y-%m-%d}. The robot's clock is not set.")
    days = (ends - datetime.now(UTC)).days
    text = f"It ends in {max(days, 0)} days, on {ends:%Y-%m-%d}." if days < CERTIFICATE_DAYS else None
    fix = "A start in its last 30 days makes a new one. Install that on your computers."
    return _item("certificate", "Certificate", text, f"Valid to {ends:%Y-%m-%d}.", fix)


def _name(name: str) -> CheckItem:
    other = address.renamed(name)
    text = (
        f"Another computer in this network has the name {name}. This robot is {other}.local for now." if other else None
    )
    fix = "Give one of them another `name` in its setup file. The browser warns until then."
    return _item("name", "Name in the network", text, f"{name}.local.", fix)


def _release(made: float) -> CheckItem:
    if not clock_set():
        return _not_checked("release", "Release", "Its age is not known: the robot's clock is not set.")
    days = int((time.time() - made) / 86400)
    text = "It is older than 6 months." if days > OLD_RELEASE_DAYS else None
    return _item("release", "Release", text, "Younger than 6 months.", "Look for an update.")


def _host() -> CheckItem:
    waits = (paths.run_dir() / HOST_UPDATE).exists()
    text = "An update of the host system waits for the next start." if waits else None
    return _item("host", "Host system", text, "No update waits.", "Restart the robot when it lies down.")


def computer_items(certificate: Path | None) -> list[CheckItem]:
    """Blocking: call it in a thread."""
    set_ = clock_set()
    items = [
        _storage(paths.var_dir() / "web"),
        _item("clock", "Clock", None if set_ else "The time is not set.", "Set.", "It is set from the internet."),
        _release((paths.PACKAGE / "__init__.py").stat().st_mtime),
        _host(),
    ]
    return items + ([_certificate(certificate), _name(robot_name())] if certificate else [])


async def _sensor(sensors: Sensors, sensor: Sensor) -> CheckItem:
    name = f"sensor_{sensor.name}"[:40]
    try:
        answer = await sensors.one(sensor.name, sensor.kinds[0])
    except Refusal as refusal:
        text = refusal.text or sentence(refusal.code)
        if refusal.code == "switched_off":
            return _not_checked(name, sensor.title, text)
        return _item(name, sensor.title, text, "", "Check its cable, then restart the robot's programs.")
    age = max(0.0, clock.now() - answer.item.taken)
    return _item(name, sensor.title, None, f"Sends. The last item is {age:.1f} s old.")


async def check(
    shared: Shared, sensors: Sensors, robot: RobotFile, joined: Joined, certificate: Path | None
) -> CheckReport:
    try:
        state = shared.state
    except Refusal as refusal:
        state, items = None, [_item("guard", "Safety program", refusal.text or sentence(refusal.code), "", _GUARD_FIX)]
    else:
        items = [_item("guard", "Safety program", None, "Answers.")]
        items += guard_items(state, robot, joined)
    items += [_settings(joined), _calibration(joined, robot, state)]
    items += await asyncio.gather(*(_sensor(sensors, sensor) for sensor in robot.sensor))
    items += await asyncio.to_thread(computer_items, certificate)
    return CheckReport(now=clock.now(), time=wall_time(), items=items)


def as_text(report: CheckReport) -> str:
    """For the log and the downloaded file."""
    words = {True: "ok", False: "WRONG", None: "not checked"}
    return "\n".join(f"{words[i.ok]:11} {i.title}: {i.text}{f' {i.fix}' if i.fix else ''}" for i in report.items)
