"""Settings with mistakes, on a robot whose programs were started from their units (Q3, Q29 to Q33; section 13.2).

Whatever stands in the owner's file, or whatever the card does: the page opens, says what is wrong and where, the last
good settings hold, and the robot does not turn its motors on.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from tests.system.units import OWNER_FILE, Computer, computer, until

from rospider_host import setupfile
from rospider_os import robotfile, settings

__all__ = ["computer"]


def _start(computer: Computer) -> None:
    computer.set_up()
    computer.board()
    computer.once("rospider-settings.service")
    computer.start("rospider-guard.service")
    computer.start("rospider-web.service")
    until(lambda: "Connected to the guard" in computer.log("rospider-web.service"))


def _start_again(computer: Computer) -> None:
    for unit in ("rospider-web.service", "rospider-guard.service"):
        computer.end(unit)
    computer.once("rospider-settings.service")
    computer.start("rospider-guard.service")
    computer.start("rospider-web.service")
    until(lambda: computer.log("rospider-web.service").count("Connected to the guard") == 2)


def _shown(computer: Computer) -> dict[str, Any]:
    with computer.http(**computer.sign_in()) as page:
        assert page.get("/").status_code == 200
        answer = page.get("/api/v1/settings")
        assert answer.status_code == 200, answer.text
        return answer.json()


def test_one_wrong_line_keeps_the_page_and_stops_the_motors(computer: Computer) -> None:
    computer.calibrate()
    good = OWNER_FILE + "[limits]\nwalk_speed = 0.05\n"
    (computer.etc / "robot.toml").write_text(good)
    _start(computer)
    assert computer.arm()["ok"]

    (computer.etc / "robot.toml").write_text(good.replace("0.05", "50"))
    _start_again(computer)
    (mistake,) = _shown(computer)["mistakes"]
    assert (mistake["file"], mistake["line"]) == ("/etc/rospider/robot.toml", 6), mistake
    assert json.loads((computer.run / "settings/settings.json").read_text())["speed"]["x"] == 0.05  # the last good ones
    refused = computer.arm()
    assert not refused["ok"] and refused["error"] == "settings_refused"

    computer.end("rospider-web.service")
    computer.end("rospider-guard.service")
    (computer.etc / "robot.toml").write_text(good)
    computer.once("rospider-settings.service")
    computer.start("rospider-guard.service")
    computer.start("rospider-web.service")
    until(lambda: computer.log("rospider-web.service").count("Connected to the guard") == 3)
    assert _shown(computer)["mistakes"] == []
    assert computer.arm()["ok"]


def test_settings_that_could_not_be_joined_never_pass_for_todays(computer: Computer) -> None:
    computer.calibrate()
    _start(computer)
    assert computer.arm()["ok"]

    in_the_way = computer.run / "settings/settings.json.new"
    in_the_way.mkdir()  # the program that joins ends with a fault
    for unit in ("rospider-web.service", "rospider-guard.service"):
        computer.end(unit)
    computer.once("rospider-settings.service")
    computer.start("rospider-guard.service")
    computer.start("rospider-web.service")
    until(lambda: computer.log("rospider-web.service").count("Connected to the guard") == 2)
    (mistake,) = _shown(computer)["mistakes"]
    assert "rospider-settings" in mistake["reason"], mistake
    refused = computer.arm()
    assert not refused["ok"] and refused["error"] == "settings_refused"


DEEP, LONG = "x = " + "[" * 5000 + "]" * 5000, "x = " + "9" * 5000


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("etc", "var", "run"):
        (tmp_path / name).mkdir()
        monkeypatch.setenv(f"ROSPIDER_{name.upper()}", str(tmp_path / name))
    settings.owner_path().write_text(OWNER_FILE)
    return tmp_path


@pytest.mark.parametrize("text", [
    DEEP, LONG, OWNER_FILE + DEEP, OWNER_FILE + LONG, 'power = ["x"]', "power = { a = 1 }", "robot = 7", "robot = []",
    'robot = "../../../etc"', "\0", "[limits]\nwalk_speed = nan", OWNER_FILE + "[limits]\nwalk_speed = inf\n",
    OWNER_FILE + "x = 1979-05-27", OWNER_FILE + "[limits.joints]\nlf_hip = [nan, nan]\n", "[[robot]]\n" * 1000,
])  # fmt: skip
@pytest.mark.parametrize("good_before", [False, True])
def test_no_text_in_the_file_keeps_the_programs_from_starting(home: Path, text: str, good_before: bool) -> None:
    if good_before:
        assert not settings.join_and_store().refused
    settings.owner_path().write_text(text)
    joined = settings.join_and_store()
    assert joined.refused and settings.load_joined() == joined
    settings.description(joined)


@pytest.mark.parametrize("text", [DEEP, LONG])
def test_the_setup_file_on_the_card_neither(text: str) -> None:
    with pytest.raises(setupfile.Refused, match="too"):
        setupfile.read(text.encode())


def test_a_card_that_takes_nothing_does_not_keep_the_programs_from_starting(home: Path) -> None:
    """A full card, or one that has made itself read-only. settings.json lies in memory."""
    settings.last_good_path().with_name("settings-good.json.new").mkdir(
        parents=True
    )  # for the administrator, too, no file
    assert not settings.join_and_store().refused
    assert settings.load_joined().owner.robot == "rospider"


@pytest.mark.parametrize("changed", [{"robot": "gone"}, {"robot": "small"}])
def test_last_good_settings_of_another_release(home: Path, changed: dict[str, str]) -> None:
    """A release that no longer has that robot, or has other joints for it, still opens its page."""
    settings.join_and_store()
    good = json.loads(settings.last_good_path().read_text())
    good["owner"] |= changed
    settings.last_good_path().write_text(json.dumps(good))
    settings.owner_path().write_text(OWNER_FILE + "wrong = 1\n")
    joined = settings.join_and_store()
    assert joined.refused and joined.owner.robot == "rospider"
    settings.description(joined)


@pytest.mark.parametrize("name", ["../../web", "/etc", "a/b", "..", ".", "A", "", "a" * 41, "gait\\u0000"])
def test_a_gait_is_a_name_and_no_path(home: Path, name: str) -> None:
    settings.owner_path().write_text(f'{OWNER_FILE}[motion]\nprogram = "{name}"\n')
    with pytest.raises(settings.FileRefused) as refused:
        settings.join()
    assert refused.value.mistakes[0].line == 6


def test_no_limit_can_be_loosened(home: Path) -> None:
    """Q32, Q33: every joint and both speeds, each one a little too far."""
    robot = robotfile.load_robot("rospider")
    assert robot.body.max_speed
    wrong = [f"walk_speed = {robot.body.max_speed.x + 0.001}", f"turn_speed = {robot.body.max_speed.turn + 0.001}"]
    for joint in robot.joint:
        low, high = joint.limits
        wrong += [f"joints.{joint.name} = [{low - 0.001}, {high}]", f"joints.{joint.name} = [{low}, {high + 0.001}]"]
    for line in wrong:
        settings.owner_path().write_text(f"{OWNER_FILE}[limits]\n{line}\n")
        with pytest.raises(settings.FileRefused) as refused:
            settings.join()
        assert refused.value.mistakes[0].line == 6, line
