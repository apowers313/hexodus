"""The check of all joints, played against the simulated board by the simulated person of test_first_contact.py."""

import json
import signal
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from test_first_contact import JOINED, ROBOT, ROBOT_JSON, Person

from hexodus_robot import robotfile
from hexodus_robot.sim.hardware import Hardware
from patience import until

# The script with shorter waits, and with movements as short as the simulated board accepts them from the guard.
QUICK = f"""
import sys
sys.path.insert(0, {str(Path(__file__).parent)!r})
import joint_check as c
c.HANDS_AWAY, c.HOLD_TIME, c.STEP_TIME, c.ALONE_TIME = 0.5, 2.0, 0.1, 0.1
sys.exit(c.main())
"""
LEG_BY_LEG = "one after the other"  # from the text before that part


@pytest.fixture
def hardware(tmp_path: Path) -> Iterator[Hardware]:
    hardware = Hardware(ROBOT, robotfile.urdf_text("rospider"), JOINED, tmp_path, physics=False)
    hardware.start()
    yield hardware
    hardware.close()


@pytest.fixture
def begin(hardware: Hardware, tmp_path: Path) -> Iterator[Callable[..., Person]]:
    """Starts it with these arguments. Only one leg goes through all its angles, to save time."""
    robot = json.loads(ROBOT_JSON.read_text("utf-8"))
    robot["leg"] = [leg for leg in robot["leg"] if leg["name"] == "lf"]
    file = tmp_path / "one-leg.json"
    file.write_text(json.dumps(robot), "utf-8")
    persons: list[Person] = []

    def start(*arguments: str) -> Person:
        persons.append(Person(hardware, tmp_path, "-c", QUICK, "--robot", str(file), *arguments))
        return persons[-1]

    yield start
    for person in persons:
        person.close()


def skip(person: Person, parts: int) -> None:
    for _ in range(parts):
        person.answer('"s" to leave it out: ', "s")


def results(person: Person) -> dict[str, Any]:
    return {line["result"]: line["value"] for line in person.lines() if "result" in line}


def holding(hardware: Hardware) -> list[str]:
    with hardware.lock:
        assert not hardware.board.judge.violations
        servos = hardware.body.servos
        return [name for name, on in zip(servos.names, servos.on, strict=True) if on]


@pytest.mark.slow
def test_all_good(begin: Callable[..., Person], hardware: Hardware) -> None:
    person = begin("--all")
    person.until("Part 4 of 4")
    person.until("ALL SIX LEGS move at once", "KEEP HANDS AWAY")
    person.until("hold it for", "KEEP HANDS AWAY")
    person.go()  # the arm goes limp: this is always asked
    assert person.ends() == 0
    assert "All good." in person.text
    assert "systemctl start hexodus.target" in person.text
    assert holding(hardware) == []
    found = results(person)
    assert found["wrong"] == []
    joints = found["joints"]
    assert all(about["delay"] and about["warmest"] and about["rest"] is not None for about in joints.values())
    assert joints["lf_hip"]["low"] < 0.126 - 0.2
    assert joints["lf_hip"]["high"] > 0.126 + 0.2
    for name, step in (("high", 0), ("low", -1)):  # the ends of the stored motion
        assert joints["lf_upper"][name] == pytest.approx(ROBOT.pose_list.stand[step].joints["lf_upper"], abs=0.05)


def test_a_blocked_joint_ends_it(begin: Callable[..., Person], hardware: Hardware) -> None:
    hardware.fault("joint-blocked", "lf_upper")
    person = begin()
    skip(person, 1)
    person.go()
    person.until("Left front upper leg was held back")
    person.until("The legs were let go.")
    assert not [name for name in holding(hardware) if not name.startswith(("limb", "gripper"))]
    person.go()
    assert person.ends() == 1
    assert "NOT ALL GOOD" in person.text
    assert "Part 3" not in person.text
    assert holding(hardware) == []


def test_a_key_ends_it(begin: Callable[..., Person], hardware: Hardware) -> None:
    person = begin()
    skip(person, 2)
    person.until(LEG_BY_LEG)
    person.go()
    person.until("Left front leg moves now.")
    before = hardware.board.counts["moves"]
    until(lambda: hardware.board.counts["moves"] > before + 20)
    person.type("x")
    person.until("The legs were let go.")
    with hardware.lock:
        moves = hardware.board.counts["moves"]
    assert person.ends() == 1  # nothing holds, so nothing is asked
    assert "A key or button K1 stopped it." in person.text
    assert holding(hardware) == []
    assert hardware.board.counts["moves"] == moves


def test_ctrl_c_ends_it(begin: Callable[..., Person], hardware: Hardware) -> None:
    person = begin()
    person.until('"s" to leave it out: ')
    person.signal(signal.SIGINT)
    assert person.ends() == 1
    assert "It was ended before all was done." in person.text


def test_one_lost_answer_is_asked_for_again(begin: Callable[..., Person], hardware: Hardware) -> None:
    person = begin()
    person.go()
    person.until("Left front hip")
    hardware.board.lose = 1
    skip(person, 3)
    assert person.ends() == 1  # parts were left out
    assert "Lost answers: 1." in person.text
    assert len(results(person)["wrong"]) == 3


def test_two_lost_answers_in_a_row_end_it(begin: Callable[..., Person], hardware: Hardware) -> None:
    hardware.fault("servo-silent", "lm_hip")
    person = begin()
    person.go()
    person.until("Left middle hip (servo 11) did not answer twice in a row.")
    hardware.clear("servo-silent", "lm_hip")
    assert person.ends() == 1
    assert hardware.board.counts["moves"] == 0


def test_the_body_tilts(begin: Callable[..., Person], hardware: Hardware) -> None:
    person = begin()
    skip(person, 2)
    person.go()
    person.until("Left front leg moves now.")
    with hardware.lock:
        hardware.body.tilt = (0.0, 0.08)
    person.until("The body tilted by")
    assert person.ends() == 1
    assert holding(hardware) == []


@pytest.mark.slow
def test_a_joint_outside_its_limits_is_brought_inside_and_said(
    begin: Callable[..., Person], hardware: Hardware
) -> None:
    person = begin()
    low = next(j for j in ROBOT.joint if j.name == "lm_upper").limits[0]
    person.turn("lm_upper", low - 0.12)  # farther than one step
    skip(person, 3)
    person.go()
    person.until("Left middle upper leg was found at -41.3 degrees, outside its limits of -34.4 to 116.9.")
    person.until("It is brought to -34.4 and NOT back.")
    person.until("All legs stand in the air and hold.")
    stand = {name: angle for step in ROBOT.pose_list.stand for name, angle in step.joints.items()}
    assert hardware.angle("lm_upper") == pytest.approx(stand["lm_upper"], abs=0.05)
    assert person.ends() == 1  # parts were left out
    assert len(results(person)["wrong"]) == 3
    assert holding(hardware) == []
