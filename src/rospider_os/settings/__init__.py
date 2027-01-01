"""Settings: joins robot file, calibration and the owner's file into the one file every program reads (13.2).

Programs:           joined = load_joined(); robot = description(joined)
Service at start:   python -m rospider_os.settings join
"""

import contextlib
import dataclasses
import json
import math
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, cast

from rospider_os import files, paths, robotfile
from rospider_os.messages.about import About
from rospider_os.robotfile import RobotDescription, RobotFile
from rospider_os.settings.about import about
from rospider_os.settings.chimes import SITUATIONS, WrongChime, parse
from rospider_os.settings.model import (
    BoardFile,
    CalibrationFile,
    Chimes,
    Joined,
    JointCalibration,
    JointInForce,
    OwnerFile,
    PageFile,
    Speed,
    Tilt,
)
from rospider_os.tomlfile import FileRefused, Mistake, TomlFile

LEGGED = "legged"
_storing = threading.Lock()
LEVEL_WITHIN = math.radians(10)  # how far from level the tilt sensor may be mounted; about 3 degrees were measured
TURN_AT_REST = 0.35  # rad/s, more than any fault of the sensor at rest. The judged tilt moves by half a second of it
FALLBACK_BOARD = "laptop"  # needs nothing of the computer it runs on


def owner_path() -> Path:
    return paths.etc_dir() / "robot.toml"


def calibration_path() -> Path:
    return paths.var_dir() / "web/calibration.toml"


def page_path() -> Path:
    return paths.var_dir() / "web/page.toml"


def joined_path() -> Path:
    return paths.run_dir() / "settings/settings.json"


def about_path() -> Path:
    return paths.run_dir() / "settings/about.json"


def last_good_path() -> Path:
    return paths.var_dir() / "settings/settings-good.json"


def load_board(name: str) -> BoardFile:
    """boards/<name>/board.toml."""
    return TomlFile(paths.board_dir(name) / "board.toml", f"boards/{name}/board.toml").read(BoardFile)


def join(owner: Path | None = None, calibration: Path | None = None) -> Joined:
    """All layers together. Raises FileRefused with every mistake of the owner's file.

    A calibration may be missing or damaged. A wrong entry in it is not used and stands in `ignored`: what only makes
    the robot better never keeps it from moving (record 0024).
    """
    owner_file = TomlFile(owner or owner_path())
    settings = owner_file.read(OwnerFile)
    chosen, page_file = _set_on_page()
    settings, set_on_page, ignored = _with_chimes(settings, owner_file, chosen, page_file)
    mistakes: list[Mistake] = []
    try:
        robot = robotfile.load_robot(settings.robot)
    except FileNotFoundError:
        raise FileRefused([owner_file.mistake(("robot",), "this release does not know this robot")]) from None
    try:
        load_board(settings.board)
    except FileNotFoundError:
        mistakes.append(owner_file.mistake(("board",), "this release does not know this board"))
    if settings.power not in robot.power:
        names = ", ".join(f'"{name}"' for name in robot.power)
        mistakes.append(owner_file.mistake(("power",), "the robot file does not know this supply", names))
    program = settings.motion.program
    if robot.motion and program != LEGGED and not (paths.etc_dir() / "gaits" / program).is_dir():
        mistakes.append(owner_file.mistake(("motion", "program"), f"there is no folder gaits/{program}", '"legged"'))

    mistakes += _check_limits(robot, settings, owner_file)
    if mistakes:
        raise FileRefused(mistakes)
    measured = CalibrationFile(format=1)
    path = calibration or calibration_path()
    if path.exists() and not calibration_damaged(path):
        measured, wrong = _usable(robot, settings, TomlFile(path, str(calibration_path())))
        ignored += wrong

    numbers = chosen.model_dump(include={"battery_warning", "lie_down_after"}, exclude_none=True)
    settings = settings.model_copy(update=numbers)
    joined = combine(robot, settings, measured)
    origins = {
        ".".join(map(str, key)): owner_file.name
        for key in owner_file.lines
        if key and not any(isinstance(part, int) for part in key)
    }
    for mistake in ignored:
        if mistake.file == owner_file.name:
            origins.pop(mistake.path, None)
    origins |= dict.fromkeys([*numbers, *set_on_page], "the page")
    return joined.model_copy(update={"origins": origins, "ignored": [_row(m) for m in ignored]})


def _with_chimes(
    settings: OwnerFile, owner_file: TomlFile, chosen: PageFile, page: TomlFile | None
) -> tuple[OwnerFile, list[str], list[Mistake]]:
    """The settings with chimes that can all be played, which of them the page set, and what was wrong with others.

    A wrong chime must not keep the robot from moving, so it counts as if it were not there.
    """
    used, set_on_page, ignored = dict[str, str](), list[str](), list[Mistake]()
    for name, situation in SITUATIONS.items():
        used[name] = situation.versions[0]
        path = ("chimes", name)
        for file, text in ((owner_file, getattr(settings.chimes, name)), (page, chosen.chimes.get(name))):
            if file is None or text is None:
                continue
            try:
                parse(text, situation.longest)
            except WrongChime as wrong:
                ignored.append(file.mistake(path, str(wrong)))
                continue
            used[name] = text
            if file is page:
                set_on_page.append(".".join(path))
    return settings.model_copy(update={"chimes": Chimes(**used)}), set_on_page, ignored


def _usable(robot: RobotFile, settings: OwnerFile, file: TomlFile) -> tuple[CalibrationFile, list[Mistake]]:
    """The entries of the calibration that can be used, each looked at by itself, and what is wrong with the others."""
    data = file.data
    entries: list[dict[str, Any]] = []
    for key, value in data.items():
        if key == "joint" and isinstance(value, dict):
            entries += [{key: {name: own}} for name, own in cast("dict[str, Any]", value).items()]
        elif key != "format":
            entries.append({key: value})
    used, found = CalibrationFile(format=1), list[Mistake]()
    for entry in ({}, *entries):
        file.data = {"format": data["format"]} | entry
        try:
            one = file.read(CalibrationFile)
            wrong = check_calibration(robot, one, file)
        except FileRefused as refused:
            if not entry:  # not a format we know: so nothing else in it is either
                return used, refused.mistakes
            found += refused.mistakes
            continue
        found += wrong
        if not wrong:
            used = used.model_copy(update={"joint": used.joint | one.joint, "tilt": one.tilt or used.tilt})
    joints = {joint.name: joint for joint in robot.joint}
    for name, own in used.joint.items():
        low, high = combine(robot, settings, used).joint[name].limits
        reason = "leaves nothing of the owner's limits" if low >= high else _too_narrow(robot, name, (low, high))
        if reason:  # what was measured of the zero point holds all the same
            found.append(file.mistake(("joint", name, "range"), reason))
            whole = own.model_copy(update={"range": joints[name].limits})
            used = used.model_copy(update={"joint": used.joint | {name: whole}})
    return used, found


def combine(robot: RobotFile, settings: OwnerFile, measured: CalibrationFile) -> Joined:
    """The checked layers as one. The tightest limit holds."""
    joints: dict[str, JointInForce] = {}
    for joint in robot.joint:
        own = measured.joint.get(joint.name)
        ranges = [
            joint.limits,
            settings.limits.joints.get(joint.name, joint.limits),
            own.range if own else joint.limits,
        ]
        joints[joint.name] = JointInForce(
            limits=(max(low for low, _ in ranges), min(high for _, high in ranges)),
            zero=own.zero if own else 0.0,
            offset=own.offset if own else None,
            calibrated=own is not None,
        )
    speed, limits = robot.body.max_speed, settings.limits
    walk, turn = limits.walk_speed or float("inf"), limits.turn_speed or float("inf")
    return Joined(
        owner=settings,
        speed=Speed(x=min(speed.x, walk), y=min(speed.y, walk), turn=min(speed.turn, turn)) if speed else None,
        joint=joints,
        tilt=measured.tilt,
        chimes={name: parse(text) for name, text in settings.chimes.model_dump().items()},
    )


def check_calibration(robot: RobotFile, measured: CalibrationFile, file: TomlFile | None = None) -> list[Mistake]:
    """What is wrong with measured values by themselves."""
    known = {j.name: j for j in robot.joint}
    found: list[Mistake] = []

    def mistake(path: tuple[str, ...], reason: str, allowed: str = "") -> None:
        if file:
            found.append(file.mistake(path, reason, allowed))
        else:
            found.append(Mistake("calibration", None, ".".join(path), reason, allowed))

    def wrong(joint: str, name: str, reason: str, allowed: str = "") -> None:
        mistake(("joint", joint, name), reason, allowed)

    if tilt := measured.tilt:  # one measured on a slope would move the rule for a tilted body by as much
        x, y, z = tilt.acceleration
        if math.atan2(math.hypot(x, y), z) > LEVEL_WITHIN or z == 0:
            reason = "was not measured on level ground"
            mistake(("tilt", "acceleration"), reason, f"{math.degrees(LEVEL_WITHIN):.0f} degrees from level")
        if not math.hypot(*tilt.turn) <= TURN_AT_REST:
            mistake(("tilt", "turn"), "was not measured at rest", f"{TURN_AT_REST} rad/s")

    for name, own in measured.joint.items():
        joint = known.get(name)
        if joint is None:
            wrong(name, "range", "this robot has no such joint")
            continue
        low, high = joint.limits
        if not low <= own.range[0] < own.range[1] <= high:
            wrong(name, "range", "is not inside the range of the robot file", f"{low} to {high}")
        if abs(own.zero) > joint.zero_within:
            wrong(name, "zero", "is too far from the robot file", f"{-joint.zero_within} to {joint.zero_within}")
    return found


def calibration_damaged(path: Path | None = None) -> bool:
    """It is there, but is no text or not even begins as it must, as after a fault of the card."""
    path = path or calibration_path()
    try:
        return path.exists() and "format" not in TomlFile(path).data
    except FileRefused:
        return True


def load_calibration() -> CalibrationFile:
    """The stored calibration; an empty one when there is none. Raises FileRefused."""
    path = calibration_path()
    return TomlFile(path).read(CalibrationFile) if path.exists() else CalibrationFile(format=1)


def calibration_text(measured: CalibrationFile) -> str:
    lines = ["format = 1"]
    for name, own in measured.joint.items():
        lines += [f"[joint.{name}]", f"range = {list(own.range)}", f"zero = {own.zero}"]
        lines += [f"offset = {own.offset}"] if own.offset is not None else []
    if tilt := measured.tilt:
        lines += ["[tilt]", f"acceleration = {list(tilt.acceleration)}", f"turn = {list(tilt.turn)}"]
    return "\n".join(lines) + "\n"


def store_calibration(measured: CalibrationFile) -> None:
    """Writes the whole file; it counts from the next start.

    Raises FileRefused, and leaves the old file, when a part of it would not be used: a range outside the robot file, or
    one that leaves no room for a stored motion.
    """
    text = calibration_text(measured)
    with tempfile.NamedTemporaryFile(suffix=".toml") as new:
        new.write(text.encode())
        new.flush()
        joined = join(calibration=Path(new.name))
    if wrong := [mistake for mistake in ignored(joined) if mistake.file == str(calibration_path())]:
        raise FileRefused(wrong)
    files.write(calibration_path(), text, 0o644)


def _set_on_page() -> tuple[PageFile, TomlFile | None]:
    """The page's own file only makes the robot better, so a damaged one is as good as none (record 0024)."""
    try:
        file = TomlFile(page_path())
        return file.read(PageFile), file
    except FileRefused:
        return PageFile(format=1), None


def _keep_from_page(**changes: Any) -> None:
    """What was set on the page. To be called with _storing held."""
    new = _set_on_page()[0].model_copy(update=changes)
    lines = ["format = 1"]
    lines += [f"battery_warning = {new.battery_warning}"] if new.battery_warning is not None else []
    lines += [f"lie_down_after = {new.lie_down_after}"] if new.lie_down_after is not None else []
    lines += ["[chimes]", *(f"{name} = {json.dumps(text)}" for name, text in new.chimes.items())] if new.chimes else []
    if len(lines) == 1:
        with contextlib.suppress(FileNotFoundError):
            page_path().unlink()
            files.sync_folder(page_path().parent)
    else:
        files.write(page_path(), "\n".join(lines) + "\n", 0o644)


def battery_warning(joined: Joined) -> int:
    """The percent that count from the next start: what the files say now."""
    chosen = _set_on_page()[0].battery_warning
    return _set_by_owner(joined).battery_warning if chosen is None else chosen


def lie_down_after(joined: Joined) -> float:
    """The seconds that the files say now."""
    chosen = _set_on_page()[0].lie_down_after
    return _set_by_owner(joined).lie_down_after if chosen is None else chosen


def _set_by_owner(joined: Joined) -> OwnerFile:
    try:
        return TomlFile(owner_path()).read(OwnerFile)
    except (OSError, FileRefused):
        return joined.owner


def store_battery_warning(percent: int, joined: Joined) -> None:
    """Keeps what was set on the page; it counts from the next start. The same as in the owner's file needs no keeping,
    and a later change there counts again.
    """
    with _storing:
        _keep_from_page(battery_warning=None if percent == _set_by_owner(joined).battery_warning else percent)


def store_lie_down_after(seconds: float, joined: Joined) -> None:
    """The same for this time. The web program also tells the guard, so it counts at once."""
    with _storing:
        _keep_from_page(lie_down_after=None if seconds == _set_by_owner(joined).lie_down_after else seconds)


def _chimes(page: bool) -> dict[str, str]:
    """What the files say now, with or without what was set on the page. Raises FileRefused."""
    file = TomlFile(owner_path())
    chosen = _set_on_page() if page else (PageFile(format=1), None)
    return _with_chimes(file.read(OwnerFile), file, *chosen)[0].chimes.model_dump()


def next_chimes(joined: Joined) -> dict[str, str]:
    """Those that count from the next start of the programs."""
    try:
        return _chimes(page=True)
    except FileRefused:  # the last good settings hold on
        return joined.owner.chimes.model_dump()


def store_chime(name: str, text: str) -> None:
    """Keeps what was set on the page; it counts from the next start. The same as in the owner's file needs no keeping,
    and a later change there counts again. Raises WrongChime, FileRefused and OSError.
    """
    parse(text, SITUATIONS[name].longest)
    text = " ".join(text.split())
    with _storing:
        kept = _set_on_page()[0].chimes | {name: text}
        if _chimes(page=False)[name] == text:
            del kept[name]
        _keep_from_page(chimes=kept)


def _check_limits(robot: RobotFile, settings: OwnerFile, file: TomlFile) -> list[Mistake]:
    found: list[Mistake] = []
    limits, speed = settings.limits, robot.body.max_speed
    highest = {"walk_speed": speed.x if speed else 0.0, "turn_speed": speed.turn if speed else 0.0}
    for name, most in highest.items():
        value: float | None = getattr(limits, name)
        if value is not None and value > most:
            found.append(file.mistake(("limits", name), "is higher than the robot file allows", f"at most {most}"))
    known = {j.name: j for j in robot.joint}
    for name, (low, high) in limits.joints.items():
        joint, path = known.get(name), ("limits", "joints", name)
        if joint is None:
            found.append(file.mistake(path, "this robot has no such joint"))
            continue
        lowest, most = joint.limits
        if not lowest <= low < high <= most:
            found.append(file.mistake(path, "is not inside the range of the robot file", f"{lowest} to {most}"))
        elif reason := _too_narrow(robot, name, (low, high)):
            found.append(file.mistake(path, reason))
    return found


def _too_narrow(robot: RobotFile, joint: str, limits: tuple[float, float]) -> str | None:
    """The guard plays stand-up and lie-down inside the limits in force, so those must leave room for them."""
    for title in ("stand", "lie_down", "rest_limb", "raise_limb"):
        for step in getattr(robot.pose_list, title):
            angle = step.joints.get(joint)
            if angle is not None and not limits[0] <= angle <= limits[1]:
                return f"the stored motion {title} needs {joint} at {angle}, outside its limits now"
    return None


def defaults(owner: Path | None = None) -> Joined:
    """What holds when no good settings exist: the release's own values for the robot the owner's file names.

    If even that name cannot be read, the only robot of the release is taken.
    """
    try:
        data = TomlFile(owner or owner_path()).data
    except FileRefused:
        data = {}
    names = [str(data.get("robot", "")), *_robots()]
    for name in names:
        try:
            robot = robotfile.load_robot(name)
        except (FileNotFoundError, FileRefused):
            continue
        power = data.get("power")
        settings = OwnerFile(
            format=1,
            robot=name,
            board=FALLBACK_BOARD,
            power=power if isinstance(power, str) and power in robot.power else next(iter(robot.power)),
        )
        return combine(robot, settings, CalibrationFile(format=1))
    raise FileNotFoundError("This release holds no robot")


def _robots() -> list[str]:
    folders = [paths.PACKAGE / "robots", paths.TREE / "robots"]
    return sorted({file.parent.name for folder in folders for file in folder.glob("*/robot.toml")})


def join_and_store() -> Joined:
    """At start: writes settings.json, and about.json for it. After a mistake it is the last good one, with the mistakes
    in `refused`.

    First the file of the last start goes, and one of the release's own values stands in its place, as refused ones.
    So whatever ends this program: no other one takes old settings for today's, and the page opens and says so.
    """
    for old in (joined_path(), about_path()):
        old.unlink(missing_ok=True)
    reason = "could not be checked and joined. The log of rospider-settings says why"
    unfinished = [{"file": "the settings", "path": "", "reason": reason}]
    publish(defaults().model_copy(update={"refused": unfinished}))
    try:
        joined = join()
        try:
            _write(last_good_path(), joined)
        except OSError as error:  # a full or dying card must not keep the page away, which says so
            print(f"The settings are not kept as the last good ones: {error}", file=sys.stderr)
    except FileRefused as refused:
        joined = _last_good() or defaults()
        joined = joined.model_copy(update={"refused": [_row(m) for m in refused.mistakes]})
    publish(joined)
    return joined


def publish(joined: Joined) -> None:
    """Writes what the programs read: settings.json, and what this robot is, about.json."""
    robot, board = robotfile.load_robot(joined.owner.robot), load_board(joined.owner.board)
    _write(about_path(), about(joined, robot, description(joined), board.title))
    _write(joined_path(), joined)


def _row(mistake: Mistake) -> dict[str, str | int]:
    return {name: value for name, value in mistake._asdict().items() if value is not None}


def _last_good() -> Joined | None:
    """None also when they are of a release whose robot was another one."""
    try:
        joined = _read(last_good_path())
        robot = robotfile.load_robot(joined.owner.robot)
    except (OSError, ValueError, FileRefused):
        return None
    return joined if joined.joint.keys() == {joint.name for joint in robot.joint} else None


def _read(path: Path) -> Joined:
    return Joined.model_validate_json(path.read_bytes())


def _write(path: Path, content: Joined | About) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    files.write(path, content.model_dump_json(indent=1, exclude_none=True) + "\n", 0o644)


def load_joined(path: Path | None = None) -> Joined:
    """What `join` wrote. Every program reads its settings here, once, at its start."""
    return _read(path or joined_path())


def load_about(path: Path | None = None) -> About:
    """What this robot is, as `join` wrote it: joints, limits in force, drawing, sockets of the sensors."""
    return About.model_validate_json((path or about_path()).read_bytes())


def mistakes(joined: Joined) -> list[Mistake]:
    """The mistakes of the refused files."""
    return _as_mistakes(joined.refused)


def ignored(joined: Joined) -> list[Mistake]:
    """The mistakes for which nothing was refused: chimes that cannot be played, wrong entries of the calibration."""
    return _as_mistakes(joined.ignored)


def _as_mistakes(rows: list[dict[str, str | int]]) -> list[Mistake]:
    return [
        Mistake(
            str(m.get("file", "")),
            int(m["line"]) if "line" in m else None,
            str(m.get("path", "")),
            str(m.get("reason", "")),
            str(m.get("allowed", "")),
        )
        for m in rows
    ]


def description(joined: Joined) -> RobotDescription:
    """The robot with the limits in force."""
    robot, speed = robotfile.load_robot(joined.owner.robot), joined.speed
    described = robotfile.describe(
        robot,
        robotfile.urdf_text(joined.owner.robot),
        {name: joint.limits for name, joint in joined.joint.items()},
        (speed.x, speed.y, speed.turn) if speed else None,
    )
    # an own walking program has its own ways to set the feet
    return described if joined.owner.motion.program == LEGGED else dataclasses.replace(described, gaits={})


__all__ = [
    "BoardFile",
    "CalibrationFile",
    "FileRefused",
    "Joined",
    "JointCalibration",
    "JointInForce",
    "Mistake",
    "OwnerFile",
    "Speed",
    "Tilt",
    "about_path",
    "battery_warning",
    "calibration_path",
    "calibration_text",
    "check_calibration",
    "combine",
    "defaults",
    "description",
    "ignored",
    "join",
    "join_and_store",
    "joined_path",
    "last_good_path",
    "lie_down_after",
    "load_about",
    "load_board",
    "load_calibration",
    "load_joined",
    "mistakes",
    "next_chimes",
    "owner_path",
    "page_path",
    "publish",
    "store_battery_warning",
    "store_calibration",
    "store_chime",
    "store_lie_down_after",
]
