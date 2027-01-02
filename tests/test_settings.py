"""The owner's file, the calibration and what becomes of both."""

import json
import os
import re
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from hexodus_robot import __version__, files, paths, robotfile, settings
from hexodus_robot.paths import TREE
from hexodus_robot.settings import FileRefused, __main__, found, reference
from hexodus_robot.settings.chimes import WrongChime
from hexodus_robot.settings.found import Change
from hexodus_robot.settings.model import BoardFile

OWNER = """\
format = 1
robot = "rospider"
board = "jetson-nano"
power = "lipo-3s"

[limits]
walk_speed = 0.12
joints = { lf_hip = [-0.40, 0.40] }

[recorder]
keep_gib = 4
"""
CALIBRATION = """\
format = 1
[joint.lf_hip]
range = [-0.35, 0.5]
zero = 0.01
offset = -5
[tilt]
acceleration = [0.1, 0.0, 9.8]
turn = [0.0, 0.01, 0.0]
"""


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("run", "etc", "var"):
        (tmp_path / name).mkdir()
        monkeypatch.setenv(f"HEXODUS_{name.upper()}", str(tmp_path / name))
    for name in ("web", "settings"):
        (tmp_path / "var" / name).mkdir()
    settings.owner_path().write_text(OWNER, encoding="utf-8")
    return tmp_path


def _refused(text: str) -> list[settings.Mistake]:
    settings.owner_path().write_text(text, encoding="utf-8")
    with pytest.raises(FileRefused) as refused:
        settings.join()
    return refused.value.mistakes


def test_tightest_limit_holds() -> None:
    settings.calibration_path().write_text(CALIBRATION, encoding="utf-8")
    joined = settings.join()
    assert joined.joint["lf_hip"].limits == (-0.35, 0.40)
    assert joined.joint["lf_hip"].calibrated
    assert joined.joint["lf_hip"].offset == -5
    assert joined.joint["rf_hip"].limits == (-0.6, 0.6)
    assert not joined.joint["rf_hip"].calibrated
    assert joined.speed
    assert (joined.speed.x, joined.speed.y, joined.speed.turn) == (0.12, 0.10, 0.5)
    robot = settings.description(joined)
    assert robot.joints["lf_hip"].limits == (-0.35, 0.40)
    assert robot.max_speed == (0.12, 0.10, 0.5)
    assert "<robot" in robot.urdf


@pytest.mark.parametrize(
    ("old", "new", "line", "said"),
    [
        ("0.12", "0.2", 7, "at most 0.15"),
        ("0.12", "-1.0", 7, "more than 0"),
        ("-0.40", "-0.9", 8, "-0.6 to 0.6"),
        ("lf_hip", "wing", 8, "no such joint"),
        ("keep_gib = 4", "keep_gib = 400", 11, "at most 64"),
        ("keep_gib = 4", 'keep_gib = "4"', 11, "number"),
        ("keep_gib", "keep_gb", 11, "not a known name"),
        ("[limits]", "battery_warning = 4\n[limits]", 6, "at least 5"),
        ("[limits]", "battery_warning = 51\n[limits]", 6, "at most 50"),
        ("[limits]", "battery_warning = 10.5\n[limits]", 6, "valid integer"),
        ("[recorder]", "[recorders]", 10, "not a known name"),
        ("rospider", "spider", 2, "does not know this robot"),
        ("rospider", "../rospider", 2, "pattern"),
        ("jetson-nano", "toaster", 3, "does not know this board"),
        ("lipo-3s", "nuclear", 4, '"lipo-3s", "bench-supply"'),
        ("format = 1", "format = 2", 1, "known values"),
        ("[recorder]", '[motion]\nprogram = "dance"\n[recorder]', 11, "no folder gaits/dance"),
        ("[recorder]", '[camera]\nmode = "on"\n[recorder]', 11, '"auto"'),
        ('power = "lipo-3s"', 'power = "lipo-3s', 4, "cannot be understood"),
        ('robot = "rospider"\n', "", None, "is missing"),
        ("lf_hip = [-0.40, 0.40]", "lf_upper = [-0.4, 1.0]", 8, "stand needs lf_upper at 1.85"),
    ],
)
def test_mistake(old: str, new: str, line: int | None, said: str) -> None:
    mistakes = _refused(OWNER.replace(old, new, 1))
    assert len(mistakes) == 1
    assert mistakes[0].line == line
    assert said in str(mistakes[0])


def test_the_battery_warning_is_that_of_the_page_then_that_of_the_file_then_10(monkeypatch: pytest.MonkeyPatch) -> None:
    joined = settings.join()
    assert joined.owner.battery_warning == settings.battery_warning(joined) == 10
    settings.owner_path().write_text("battery_warning = 20\n" + OWNER, encoding="utf-8")
    assert settings.join().owner.battery_warning == 20
    settings.store_battery_warning(35, joined)
    assert settings.battery_warning(joined) == 35
    joined = settings.join()
    assert joined.owner.battery_warning == 35 and joined.origins["battery_warning"] == "the page"
    synced: list[tuple[Path, bool]] = []

    def sync(folder: Path) -> None:
        synced.append((folder, settings.page_path().exists()))

    monkeypatch.setattr(files, "sync_folder", sync)
    settings.store_battery_warning(20, joined)  # as in the file: from now on the file counts again
    assert synced == [(settings.page_path().parent, False)]  # or a power cut could bring the file back
    assert not settings.page_path().exists() and settings.join().origins["battery_warning"].endswith("robot.toml")


def test_the_time_to_lie_down_is_that_of_the_page_then_that_of_the_file_then_60() -> None:
    joined = settings.join()
    assert joined.owner.lie_down_after == settings.lie_down_after(joined) == 60
    settings.store_battery_warning(35, joined)
    settings.store_lie_down_after(120.5, joined)
    assert settings.lie_down_after(joined) == 120.5
    joined = settings.join()
    assert (joined.owner.lie_down_after, joined.owner.battery_warning) == (120.5, 35)
    assert joined.origins["lie_down_after"] == joined.origins["battery_warning"] == "the page"
    settings.store_lie_down_after(60, joined)  # as in the file: from now on the file counts again
    settings.owner_path().write_text("lie_down_after = 90\n" + OWNER, encoding="utf-8")
    assert settings.lie_down_after(joined) == settings.join().owner.lie_down_after == 90


@pytest.mark.parametrize(
    "left", [b"", bytes(9), b"format = 1\nbattery_warning = 90", b"format = 1\nlie_down_after = 9"]
)
def test_a_damaged_file_of_the_page_does_no_harm(left: bytes) -> None:
    settings.page_path().write_bytes(left)
    assert settings.join().owner.battery_warning == 10 and settings.join().owner.lie_down_after == 60


def test_every_mistake_is_told_at_once() -> None:
    assert len(_refused(OWNER.replace("0.12", "0.9").replace("lipo-3s", "x").replace("lf_hip", "wing"))) == 3


@pytest.mark.parametrize(
    ("old", "new", "line", "said"),
    [
        ("-0.35", "-0.7", 3, "robot file"),
        ("zero = 0.01", "zero = 0.03", 4, "-0.02 to 0.02"),
        ("lf_hip", "wing", 3, "no such joint"),
        ("offset", "ofset", 5, "not a known name"),
        ("[-0.35, 0.5]", '"wide"', 3, "valid array"),
        ("[0.1, 0.0, 9.8]", "[0.0, 6.93, 6.93]", 7, "level ground"),
        ("[tilt]", "[tlit]", 6, "not a known name"),
        ("[joint.lf_hip]", "joint = 3\n[other]", 2, "an object"),
    ],
)
def test_a_wrong_entry_of_the_calibration_is_said_and_the_others_count(
    old: str, new: str, line: int, said: str
) -> None:
    text = CALIBRATION + "[joint.rf_hip]\nrange = [-0.5, 0.5]\n"
    if old == "[joint.lf_hip]":
        text = CALIBRATION
    settings.calibration_path().write_text(text.replace(old, new), encoding="utf-8")
    joined = settings.join_and_store()
    assert not joined.refused and joined.owner.limits.walk_speed == 0.12
    mistake = settings.ignored(joined)[0]
    assert (mistake.file, mistake.line) == (str(settings.calibration_path()), line) and said in str(mistake)
    in_tilt = "tilt" in old or "9.8" in old
    assert (joined.tilt is None) == in_tilt and joined.joint["lf_hip"].calibrated == in_tilt
    assert joined.joint["rf_hip"].calibrated == ("rf_hip" in text)
    assert __main__.main(["check"]) == 0


@pytest.mark.parametrize(
    ("joint", "stored", "said"),
    [
        ("lf_hip", [0.42, 0.5], "leaves nothing of the owner's limits"),
        ("lf_upper", [-0.5, 1.0], "stand needs lf_upper"),
    ],
)
def test_a_stored_range_that_leaves_too_little_is_ignored(joint: str, stored: list[float], said: str) -> None:
    text = f"format = 1\n[joint.{joint}]\nrange = {stored}\nzero = 0.01\noffset = -5\n"
    settings.calibration_path().write_text(text, encoding="utf-8")
    joined, robot = settings.join(), robotfile.load_robot("rospider")
    (mistake,) = settings.ignored(joined)
    assert mistake.line == 3 and said in str(mistake)
    limits = next(j.limits for j in robot.joint if j.name == joint)
    own = joined.joint[joint]
    assert own.limits == joined.owner.limits.joints.get(joint, limits) and (own.zero, own.offset) == (0.01, -5)


def test_a_knee_may_be_one_tooth_off_and_a_hip_hardly() -> None:
    settings.calibration_path().write_text(
        "format = 1\n[joint.lf_lower]\nrange = [-1.5, 1.2]\nzero = 0.2513\n"
        "[joint.lf_hip]\nrange = [-0.6, 0.6]\nzero = 0.0349\n",
        encoding="utf-8",
    )
    joined = settings.join()
    assert (joined.joint["lf_lower"].zero, joined.joint["lf_hip"].zero) == (0.2513, 0)
    assert [mistake.path for mistake in settings.ignored(joined)] == ["joint.lf_hip.zero"]


def test_the_owners_limit_and_a_stored_range_together_leave_too_little() -> None:
    settings.calibration_path().write_text("format = 1\n[joint.lf_upper]\nrange = [0.5, 2.0]\n", encoding="utf-8")
    settings.owner_path().write_text(OWNER.replace("lf_hip = [-0.40, 0.40]", "lf_upper = [0.0, 0.4]"), encoding="utf-8")
    with pytest.raises(
        FileRefused, match=r"line .*limits\.joints\.lf_upper the stored motion"
    ):  # the owner's own mistake
        settings.join()


@pytest.mark.parametrize("left", [b"", bytes(200), CALIBRATION.encode()[:40], b"\xff\xfe"])
def test_a_damaged_calibration_does_not_keep_the_robot_from_moving(left: bytes) -> None:
    settings.calibration_path().write_bytes(left)
    joined = settings.join_and_store()
    assert joined.refused == [] and not any(joint.calibrated for joint in joined.joint.values())
    assert settings.calibration_damaged()
    assert __main__.main(["check"]) == 0
    settings.store_calibration(settings.CalibrationFile(format=1))
    assert not settings.calibration_damaged()


WRITER = """
import sys
from pathlib import Path
from hexodus_robot import files
print("ready", flush=True)
sys.stdin.readline()
for _ in range(100):
    files.write(Path(sys.argv[1]), sys.argv[2] * 5000)
"""


def test_several_programs_write_the_same_file(home: Path) -> None:
    """Each is told the truth, and the file is always one of theirs, whole."""
    path = home / "small"
    (home / "small.new").write_text("left by a power cut")
    (home / "small.new").chmod(0o400)
    writers = [
        subprocess.Popen(
            [sys.executable, "-c", WRITER, str(path), letter],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        for letter in "abc"
    ]  # fmt: skip
    for writer in writers:
        assert writer.stdout and writer.stdout.readline() == "ready\n"
    for writer in writers:
        assert writer.stdin
        writer.stdin.write("go\n")
        writer.stdin.flush()
    while any(writer.poll() is None for writer in writers):
        assert not path.exists() or path.read_text() in {letter * 5000 for letter in "abc"}
    assert [writer.communicate()[1] for writer in writers] == [""] * 3
    assert [file.name for file in home.iterdir() if file.name.startswith("small")] == ["small"]


def test_two_calibrations_at_the_same_moment() -> None:
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(settings.store_calibration, [settings.CalibrationFile(format=1)] * 40))


def test_what_is_stored_is_on_the_card_under_its_name(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The content first, then the name: a cut between the two leaves the old file, one after them the new."""
    steps: list[str] = []
    sync, replace = os.fsync, Path.replace

    def synced(file: int) -> None:
        steps.append("sync " + Path(f"/proc/self/fd/{file}").readlink().name)
        sync(file)

    def renamed(new: Path, path: Path) -> Path:
        steps.append(f"rename to {Path(path).name}")
        return replace(new, path)

    monkeypatch.setattr(os, "fsync", synced)
    monkeypatch.setattr(Path, "replace", renamed)
    settings.store_calibration(settings.CalibrationFile(format=1))
    assert steps[-2:] == ["rename to calibration.toml", "sync web"]
    steps.clear()
    files.write(home / "password", "x")
    assert steps == ["sync password.new", "rename to password", f"sync {home.name}"]


def test_own_gait_is_found(home: Path) -> None:
    (home / "etc/gaits/dance").mkdir(parents=True)
    settings.owner_path().write_text(OWNER + '[motion]\nprogram = "dance"\n', encoding="utf-8")
    assert settings.join().owner.motion.program == "dance"


def test_after_a_mistake_the_last_good_settings_hold() -> None:
    assert __main__.main(["join"]) == 0
    assert settings.load_joined().refused == []
    settings.owner_path().write_text(OWNER.replace("-0.40, 0.40", "-0.30, 0.90"), encoding="utf-8")
    assert __main__.main(["join"]) == 0
    joined = settings.load_joined()
    assert joined.joint["lf_hip"].limits == (-0.40, 0.40)
    (mistake,) = settings.mistakes(joined)
    assert (mistake.line, mistake.path) == (8, "limits.joints.lf_hip")
    assert __main__.main(["check"]) == 1
    settings.owner_path().write_text(OWNER, encoding="utf-8")
    assert __main__.main(["join"]) == 0
    assert settings.load_joined().refused == []


@pytest.mark.parametrize("text", [None, "", "robot = [", 'robot = "small"\npower = 3', "\udcff"])
def test_without_good_settings_those_of_the_release_hold(text: str | None) -> None:
    if text is None:
        settings.owner_path().unlink()
    else:
        settings.owner_path().write_bytes(text.encode("utf-8", "surrogateescape"))
    joined = settings.join_and_store()
    assert joined.refused
    assert joined.owner.robot == ("small" if text and "small" in text else "rospider")
    assert not any(j.calibrated for j in joined.joint.values())


def test_damaged_last_good_file_does_no_harm() -> None:
    settings.last_good_path().write_text("{", encoding="utf-8")
    settings.owner_path().write_text("x", encoding="utf-8")
    assert settings.join_and_store().refused


def test_joined_file_is_as_documented() -> None:
    settings.join_and_store()
    content = json.loads(settings.joined_path().read_text(encoding="utf-8"))
    assert set(content) == {"format", "owner", "speed", "joint", "origins", "refused", "ignored", "chimes"}
    assert content["origins"]["limits.walk_speed"] == str(settings.owner_path())
    assert "ros.enabled" not in content["origins"]
    assert not stat.S_IMODE(settings.joined_path().stat().st_mode) & 0o002


def test_what_this_robot_is_stands_in_a_file_for_all() -> None:
    joined, about = settings.join_and_store(), settings.load_about()
    assert about.urdf == settings.description(joined).urdf
    assert {j.name: j.limits for j in about.robot.joints} == {name: j.limits for name, j in joined.joint.items()}
    assert about.robot.max_speed and about.robot.max_speed[0] == 0.12  # the owner's
    assert about.sockets == {"scan": "lidar.sock", "camera": "camera.sock"}
    assert stat.S_IMODE(settings.about_path().stat().st_mode) == 0o644
    settings.owner_path().write_text('robot = "small"\npower = 3', encoding="utf-8")
    settings.last_good_path().unlink()
    assert settings.join_and_store().refused
    assert len(settings.load_about().robot.joints) == len(settings.load_joined().joint) != len(about.robot.joints)


def test_rows_for_the_page() -> None:
    settings.calibration_path().write_text(CALIBRATION.replace("lf_hip", "rf_hip"), encoding="utf-8")
    rows = {row.path: row for row in reference.rows(settings.join())}
    assert rows["limits.walk_speed"].value == "0.12"
    assert rows["ros.enabled"].origin == "default"
    assert rows["limits.joints.lf_hip"].origin == str(settings.owner_path())
    assert rows["limits.joints.rf_hip"].origin == "calibration"
    assert rows["limits.joints.rm_hip"].origin == "robot file"


def test_reference_page_is_current() -> None:
    """If this fails: tools/dev python -m hexodus_robot.settings reference > docs/reference/settings.md"""
    assert (TREE / "docs/reference/settings.md").read_text(encoding="utf-8") == reference.markdown()
    assert all(s.text for s in reference.settings())


@pytest.mark.parametrize("folder", sorted((TREE / "boards").glob("*/")), ids=str)
def test_board_files(folder: Path) -> None:
    board: BoardFile = settings.load_board(folder.name)
    assert board.name == folder.name


@pytest.mark.parametrize(("up", "level"), [((0.0, 0.9, 9.77), True), ((0.0, 6.93, 6.93), False), ((0, 0, -9.8), False)])
def test_the_tilt_sensor_must_be_measured_on_level_ground(up: tuple[float, float, float], level: bool) -> None:
    text = CALIBRATION.replace("[0.1, 0.0, 9.8]", str([float(v) for v in up]))
    settings.calibration_path().write_text(text, encoding="utf-8")
    if level:
        assert settings.join().tilt
        return
    joined = settings.join()
    assert joined.tilt is None
    assert "line 7: tilt.acceleration was not measured on level ground" in str(settings.ignored(joined)[0])


@pytest.mark.parametrize(("turn", "at_rest"), [((0.0, 0.35, 0.0), True), ((0.6, 0, 0), False), ((0.3, -0.3, 0), False)])
def test_the_tilt_sensor_must_be_measured_at_rest(turn: tuple[float, float, float], at_rest: bool) -> None:
    measured = settings.CalibrationFile(format=1, tilt=settings.Tilt(acceleration=(0, 0, 9.8), turn=turn))
    if at_rest:
        settings.store_calibration(measured)
        assert settings.join().tilt
        return
    with pytest.raises(FileRefused, match=r"tilt\.turn was not measured at rest"):
        settings.store_calibration(measured)


def test_calibration_is_stored_only_when_the_robot_can_start_with_it() -> None:
    settings.calibration_path().write_text(CALIBRATION, encoding="utf-8")
    measured = settings.CalibrationFile.model_validate_json(
        '{"format":1,"joint":{"rf_hip":{"range":[-0.5,0.5],"zero":1e-05,"offset":-3},"lf_hip":{"range":[-0.3,0.3]}},'
        '"tilt":{"acceleration":[0.1,0,9.8],"turn":[0,0.01,0]}}'
    )
    settings.store_calibration(measured)
    before = settings.calibration_path().read_text(encoding="utf-8")
    assert settings.load_calibration() == measured
    assert settings.join().joint["rf_hip"].limits == (-0.5, 0.5)
    # Inside the robot file, but standing up would leave it: with this file the robot would never move again.
    narrow = settings.CalibrationFile.model_validate_json('{"format":1,"joint":{"lf_upper":{"range":[-0.5,1.0]}}}')
    with pytest.raises(FileRefused, match="stand needs lf_upper"):
        settings.store_calibration(narrow)
    assert settings.calibration_path().read_text(encoding="utf-8") == before
    assert [p.name for p in settings.calibration_path().parent.iterdir()] == ["calibration.toml"]


@pytest.mark.parametrize(
    "file",
    [
        "pyproject.toml",
        "client/pyproject.toml",
        "ros/hexodus_bridge/package.xml",
        "ros/hexodus_bridge/setup.py",
        "ros/hexodus_msgs/package.xml",
    ],
)
def test_one_version_number(file: str) -> None:
    text = (TREE / file).read_text(encoding="utf-8")
    assert re.findall(r"""^ *(?:<version>|version ?= ?")([^<"]+)""", text, re.MULTILINE) == [__version__]


def test_our_programs_need_the_library_of_their_own_version() -> None:
    assert f'"hexodus=={__version__}"' in (TREE / "pyproject.toml").read_text(encoding="utf-8")


def test_a_name_too_long_for_a_folder_is_no_folder() -> None:
    """Before Python 3.14 the system's own complaint came through, and the programs did not start."""
    with pytest.raises(FileNotFoundError, match="is not the name of a folder"):
        paths.robot_dir("x" * 300)


SLEEP = "E7:0.12 D7:0.12 C7:0.15 G6:0.21 -:0.03 C6:0.42"


def test_the_chimes_of_the_owners_file() -> None:
    joined = settings.join()
    assert joined.owner.chimes.sleep == SLEEP
    assert joined.chimes["sleep"][0] == (0.0, 2637, 0.12) and len(joined.chimes) == 6
    settings.owner_path().write_text(OWNER + '[chimes]\nsleep = "off"\nready = "C6:0.3"\n', encoding="utf-8")
    joined = settings.join()
    assert joined.chimes["sleep"] == [] and joined.chimes["ready"] == [(0.0, 1047, 0.3)]
    assert joined.chimes["battery_low"]
    assert joined.origins["chimes.sleep"] == str(settings.owner_path())
    assert not joined.ignored


@pytest.mark.parametrize("wrong", ['"C6"', '"C6:0.9 C6:0.9 C6:0.9"', "false", "3", "[1, 2]", '""'])
def test_a_wrong_chime_is_said_and_the_original_is_played(wrong: str) -> None:
    settings.owner_path().write_text(f"{OWNER}[chimes]\nready = 'off'\nsleep = {wrong}\n", encoding="utf-8")
    joined = settings.join_and_store()
    assert not joined.refused and joined.owner.limits.walk_speed == 0.12
    assert joined.owner.chimes.sleep == SLEEP and joined.chimes["ready"] == []
    (mistake,) = settings.ignored(joined)
    assert (mistake.line, mistake.path) == (14, "chimes.sleep")
    assert "chimes.sleep" not in joined.origins


def test_a_chime_with_a_wrong_name_is_a_mistake_like_others() -> None:
    (mistake,) = _refused(OWNER + '[chimes]\nslep = "off"\n')
    assert (mistake.line, mistake.path) == (13, "chimes.slep")


def test_a_chime_set_on_the_page() -> None:
    settings.owner_path().write_text(OWNER + '[chimes]\nready = "off"\n', encoding="utf-8")
    joined = settings.join()
    settings.store_chime("ready", "  C6:0.3   E6:0.3 ")
    settings.store_chime("sleep", "off")
    assert settings.next_chimes(joined)["ready"] == "C6:0.3 E6:0.3"
    joined = settings.join()
    assert joined.owner.chimes.ready == "C6:0.3 E6:0.3" and joined.chimes["sleep"] == []
    assert joined.origins["chimes.ready"] == "the page"
    # What the owner's file says too is not kept: a later change there counts.
    settings.store_chime("ready", "off")
    settings.store_chime("sleep", SLEEP)
    assert not settings.page_path().exists()
    with pytest.raises(WrongChime, match=r"0\.5 are the most"):
        settings.store_chime("about_to_move", "C6:0.6")
    # Damaged, or of another release: as if it were not there.
    settings.page_path().write_text("format = 1\n[chimes]\nsleep = 'X'\nother = 'off'\n")
    joined = settings.join()
    assert joined.owner.chimes.sleep == SLEEP
    assert [m.file for m in settings.ignored(joined)] == [str(settings.page_path())]
    settings.page_path().write_text("[[[")
    assert not settings.join().ignored


def test_what_the_page_set_is_kept_side_by_side() -> None:
    joined = settings.join()
    settings.store_chime("ready", "off")
    settings.store_battery_warning(25, joined)
    settings.store_chime("sleep", "off")
    joined = settings.join()
    assert (joined.owner.battery_warning, joined.owner.chimes.ready, joined.owner.chimes.sleep) == (25, "off", "off")
    settings.store_battery_warning(10, joined)
    assert settings.join().owner.chimes.sleep == "off" and settings.battery_warning(joined) == 10


def test_with_a_mistake_elsewhere_no_chime_is_stored() -> None:
    joined = settings.join_and_store()
    settings.owner_path().write_text("format = 2\n", encoding="utf-8")
    assert settings.next_chimes(joined) == joined.owner.chimes.model_dump()
    with pytest.raises(FileRefused):
        settings.store_chime("sleep", "off")


# ---------------------------------------------------------------- what the robot stores about its joints by itself

SIX_LEGS = robotfile.load_robot("rospider")
LEVEL = settings.Tilt(acceleration=(0.2, 0.0, 9.8), turn=(0.0, 0.0, 0.0))


def stored() -> dict[str, settings.JointCalibration]:
    return settings.load_calibration().joint


def test_a_zero_point_is_stored_for_this_servo_and_everything_else_stays() -> None:
    settings.calibration_path().write_text(CALIBRATION)
    assert found.keep(SIX_LEGS, {"lm_lower": Change(shift=0.12, offset=3)}) == {}
    now = settings.join()
    assert now.joint["lm_lower"].zero == 0.12
    assert now.joint["lm_lower"].offset == 3
    assert now.joint["lm_lower"].limits == settings.defaults().joint["lm_lower"].limits
    assert now.joint["lf_hip"].zero == 0.01
    assert now.tilt
    found.keep(SIX_LEGS, {"lm_lower": Change(shift=0.05, offset=3)})  # found while the first was in force
    assert stored()["lm_lower"].zero == pytest.approx(0.17)


def test_a_zero_point_beyond_what_is_allowed_is_refused_and_not_cut() -> None:
    assert list(found.keep(SIX_LEGS, {"rr_lower": Change(shift=-0.27)})) == ["rr_lower"]
    assert not settings.calibration_path().exists()
    assert not found.can_undo()


def test_undo_means_before_the_first_time_and_leaves_what_is_level() -> None:
    settings.calibration_path().write_text(CALIBRATION)
    before = stored()
    assert not found.can_undo()
    found.keep(SIX_LEGS, {"lm_lower": Change(shift=0.12)})
    found.keep(SIX_LEGS, {"lf_upper": Change(limits=(None, 1.95))})
    assert set(stored()) == {"lf_hip", "lm_lower", "lf_upper"}
    settings.store_calibration(settings.load_calibration().model_copy(update={"tilt": LEVEL}))  # Set level, later
    assert found.can_undo()
    found.undo()
    assert stored() == before
    assert settings.load_calibration().tilt == LEVEL
    assert not found.can_undo()
    with pytest.raises(settings.FileRefused):
        found.undo()


def test_a_limit_that_leaves_no_room_to_stand_up_is_not_stored() -> None:
    left = found.keep(SIX_LEGS, {"lf_upper": Change(limits=(None, 1.5))})
    assert "needs lf_upper" in left["lf_upper"]
    assert not settings.calibration_path().exists()
    assert not found.can_undo()
    left = found.keep(SIX_LEGS, {"lf_upper": Change(limits=(None, 1.5)), "rf_lower": Change(shift=0.1)})
    assert list(left) == ["lf_upper"]
    assert list(stored()) == ["rf_lower"]


def test_what_was_measured_of_a_servo_that_is_gone_does_not_come_back_with_undo() -> None:
    settings.calibration_path().write_text(CALIBRATION)
    found.keep(SIX_LEGS, {"lm_lower": Change(shift=0.12)})
    assert found.forget({"lm_lower", "lf_hip"})
    assert not found.forget({"rr_hip"})
    assert stored() == {}
    assert settings.load_calibration().tilt
    found.undo()
    assert stored() == {}


def test_a_file_with_a_mistake_is_left_as_it_is_and_a_damaged_one_replaced(tmp_path: Path) -> None:
    wrong = CALIBRATION.replace("zero = 0.01", "zero = 0.1")
    settings.calibration_path().write_text(wrong)
    left = found.keep(SIX_LEGS, {"lm_lower": Change(shift=0.12)})
    assert "lm_lower" in left
    assert settings.calibration_path().read_text() == wrong
    assert not found.can_undo()
    settings.calibration_path().write_bytes(b"\0\0")
    assert found.keep(SIX_LEGS, {"lm_lower": Change(shift=0.12)}) == {}
    assert list(stored()) == ["lm_lower"]
