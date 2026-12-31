"""Settings: joins robot file, calibration and the owner's file into the one file every program reads (13.2).

Programs:           joined = load_joined(); robot = description(joined)
Service at start:   python -m rospider_os.settings join
"""

import math
import sys
from pathlib import Path

from rospider_os import files, paths, robotfile
from rospider_os.robotfile import RobotDescription, RobotFile
from rospider_os.settings.model import (
    BoardFile,
    CalibrationFile,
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
LEVEL_WITHIN = math.radians(10)  # how far from level the tilt sensor may be mounted; about 3 degrees were measured
FALLBACK_BOARD = "laptop"  # needs nothing of the computer it runs on


def owner_path() -> Path:
    return paths.etc_dir() / "robot.toml"


def calibration_path() -> Path:
    return paths.var_dir() / "web/calibration.toml"


def page_path() -> Path:
    return paths.var_dir() / "web/page.toml"


def joined_path() -> Path:
    return paths.run_dir() / "settings/settings.json"


def last_good_path() -> Path:
    return paths.var_dir() / "settings/settings-good.json"


def load_board(name: str) -> BoardFile:
    """boards/<name>/board.toml."""
    return TomlFile(paths.board_dir(name) / "board.toml", f"boards/{name}/board.toml").read(BoardFile)


def join(owner: Path | None = None, calibration: Path | None = None) -> Joined:
    """All layers together. Raises FileRefused with every mistake found. A calibration may be missing or damaged."""
    owner_file = TomlFile(owner or owner_path())
    settings = owner_file.read(OwnerFile)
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

    measured, calibration_file = CalibrationFile(format=1), None
    path = calibration or calibration_path()
    if path.exists() and not calibration_damaged(path):
        try:
            calibration_file = TomlFile(path, str(calibration_path()))
            measured = calibration_file.read(CalibrationFile)
        except FileRefused as refused:
            mistakes += refused.mistakes
    if calibration_file:
        mistakes += check_calibration(robot, measured, calibration_file)
    mistakes += _check_limits(robot, settings, measured, owner_file)
    if mistakes:
        raise FileRefused(mistakes)

    chosen = _set_on_page()
    if chosen is not None:
        settings = settings.model_copy(update={"battery_warning": chosen})
    joined = combine(robot, settings, measured)
    origins = {
        ".".join(map(str, key)): owner_file.name
        for key in owner_file.lines
        if key and not any(isinstance(part, int) for part in key)
    }
    if chosen is not None:
        origins["battery_warning"] = "the page"
    return joined.model_copy(update={"origins": origins})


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

    Raises FileRefused, and leaves the old file, when the robot could not start with it: a range outside the robot file,
    or one that leaves no room for a stored motion.
    """
    new = calibration_path().with_name("calibration.toml.new")
    try:
        files.write(new, calibration_text(measured), 0o644)
        join(calibration=new)
        files.rename(new, calibration_path())
    finally:
        new.unlink(missing_ok=True)


def _set_on_page() -> int | None:
    """The page's own file only makes the robot better, so a damaged one is as good as none (record 0024)."""
    try:
        return TomlFile(page_path()).read(PageFile).battery_warning
    except (OSError, FileRefused):
        return None


def battery_warning(joined: Joined) -> int:
    """The percent that count from the next start: what the files say now."""
    chosen = _set_on_page()
    return _set_by_owner(joined) if chosen is None else chosen


def _set_by_owner(joined: Joined) -> int:
    try:
        return TomlFile(owner_path()).read(OwnerFile).battery_warning
    except (OSError, FileRefused):
        return joined.owner.battery_warning


def store_battery_warning(percent: int, joined: Joined) -> None:
    """Keeps what was set on the page; it counts from the next start. The same as in the owner's file needs no keeping,
    and a later change there counts again.
    """
    if percent == _set_by_owner(joined):
        page_path().unlink(missing_ok=True)
    else:
        files.write(page_path(), f"format = 1\nbattery_warning = {percent}\n", 0o644)


def _check_limits(robot: RobotFile, settings: OwnerFile, measured: CalibrationFile, file: TomlFile) -> list[Mistake]:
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
            continue
        own = measured.joint.get(name)
        if own and max(low, own.range[0]) >= min(high, own.range[1]):
            allowed = f"{own.range[0]} to {own.range[1]}"
            found.append(file.mistake(path, "leaves nothing of the calibrated range", allowed))
    if not found:
        found += _check_stored_motions(robot, settings, measured, file)
    return found


def _check_stored_motions(
    robot: RobotFile, settings: OwnerFile, measured: CalibrationFile, file: TomlFile
) -> list[Mistake]:
    """The guard plays stand-up and lie-down inside the limits in force, so those must leave room for them."""
    joints = combine(robot, settings, measured).joint
    found: dict[str, Mistake] = {}
    for title in ("stand", "lie_down", "rest_limb"):
        for step in getattr(robot.pose_list, title):
            for name, angle in step.joints.items():
                if name in joints and not joints[name].limits[0] <= angle <= joints[name].limits[1]:
                    reason = f"the stored motion {title} needs {name} at {angle}, outside its limits now"
                    found.setdefault(name, file.mistake(("limits", "joints", name), reason))
    return list(found.values())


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
    """At start: writes settings.json. After a mistake that is the last good one, with the mistakes in `refused`.

    First the file of the last start goes, and one of the release's own values stands in its place, as refused ones.
    So whatever ends this program: no other one takes old settings for today's, and the page opens and says so.
    """
    joined_path().unlink(missing_ok=True)
    reason = "could not be checked and joined. The log of rospider-settings says why"
    unfinished = [{"file": "the settings", "path": "", "reason": reason}]
    _write(joined_path(), defaults().model_copy(update={"refused": unfinished}))
    try:
        joined = join()
        try:
            _write(last_good_path(), joined)
        except OSError as error:  # a full or dying card must not keep the page away, which says so
            print(f"The settings are not kept as the last good ones: {error}", file=sys.stderr)
    except FileRefused as refused:
        joined = _last_good() or defaults()
        mistakes = [{k: v for k, v in m._asdict().items() if v is not None} for m in refused.mistakes]
        joined = joined.model_copy(update={"refused": mistakes})
    _write(joined_path(), joined)
    return joined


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


def _write(path: Path, joined: Joined) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    files.write(path, joined.model_dump_json(indent=1, exclude_none=True) + "\n", 0o644)


def load_joined(path: Path | None = None) -> Joined:
    """What `join` wrote. Every program reads its settings here, once, at its start."""
    return _read(path or joined_path())


def mistakes(joined: Joined) -> list[Mistake]:
    """The mistakes of the refused files, as objects again."""
    return [
        Mistake(
            str(m.get("file", "")),
            int(m["line"]) if "line" in m else None,
            str(m.get("path", "")),
            str(m.get("reason", "")),
            str(m.get("allowed", "")),
        )
        for m in joined.refused
    ]


def description(joined: Joined) -> RobotDescription:
    """The robot with the limits in force."""
    robot, speed = robotfile.load_robot(joined.owner.robot), joined.speed
    return robotfile.describe(
        robot,
        robotfile.urdf_text(joined.owner.robot),
        {name: joint.limits for name, joint in joined.joint.items()},
        (speed.x, speed.y, speed.turn) if speed else None,
    )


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
    "battery_warning",
    "calibration_path",
    "calibration_text",
    "check_calibration",
    "combine",
    "defaults",
    "description",
    "join",
    "join_and_store",
    "joined_path",
    "last_good_path",
    "load_board",
    "load_calibration",
    "load_joined",
    "mistakes",
    "owner_path",
    "store_battery_warning",
    "store_calibration",
]
