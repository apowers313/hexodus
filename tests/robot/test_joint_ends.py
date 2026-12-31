"""The search for the ends of knees and hips, played against a simulated board whose joints have ends."""

import json
import math
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import joint_ends as e
import pytest
from test_first_contact import JOINED, ROBOT, ROBOT_JSON, Person

from patience import until
from rospider_os import robotfile
from rospider_os.sim import hardware as simulated
from rospider_os.sim.body import COUNT, Body
from rospider_os.sim.hardware import Hardware

QUICK = f"""
import sys
sys.path.insert(0, {str(Path(__file__).parent)!r})
import joint_ends as e, joint_check as c
e.STEP_TIME, c.STEP_TIME = 0.1, 0.1  # as short as the simulated board accepts them from the guard
sys.exit(e.main())
"""
TOOTH = math.radians(14.4)
CORNER, MIDDLE = (-1.8, 0.9), (-1.85, 1.55)  # as if away from the middle leg, or backward, were positive
AWAY = {"lf": -1, "lr": 1, "rf": 1, "rr": -1, "lm": 1, "rm": -1}


class Ended(Body):
    """Joints that end where metal meets metal. Only here: the guard never goes there."""

    ends: dict[str, tuple[float, float]]
    farthest: dict[str, float]  # orders beyond the ends, radians

    def __init__(self, *arguments: Any) -> None:
        super().__init__(*arguments)
        self.ends, self.farthest = {}, {}
        for leg, way in AWAY.items():
            low, high = sorted(way * end for end in (MIDDLE if leg[1] == "m" else CORNER))
            self.ends |= {f"{leg}_lower": (-1.6, 1.9), f"{leg}_hip": (low, high)}

    def _move(self) -> None:
        super()._move()
        s = self.servos
        for name, (low, high) in self.ends.items():
            i = s.names.index(name)
            s.angle[i] = min(max(s.angle[i], low), high)
            self.farthest[name] = max(self.farthest.get(name, 0.0), abs(s.wanted[i] - s.angle[i]))


@pytest.fixture
def hardware(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Hardware]:
    """Its judge allows what this script needs: knees and hips anywhere in the range of a servo."""
    monkeypatch.setattr(simulated, "Body", Ended)
    wide = {j.name: JOINED.joint[j.name].model_copy(update={"limits": (-2.09, 2.09)}) for j in ROBOT.joint[:18]}
    joined = JOINED.model_copy(update={"joint": JOINED.joint | wide})
    robot = ROBOT.model_copy(update={"pair_limit": []})
    hardware = Hardware(robot, robotfile.urdf_text("rospider"), joined, tmp_path, physics=False)
    hardware.start()
    yield hardware
    hardware.close()


@pytest.fixture
def begin(hardware: Hardware, tmp_path: Path) -> Iterator[Callable[..., Person]]:
    persons: list[Person] = []

    def start(*arguments: str, legs: str = "") -> Person:
        """With `legs`, the robot file names only those, to save time."""
        robot = json.loads(ROBOT_JSON.read_text("utf-8"))
        robot["leg"] = [leg for leg in robot["leg"] if leg["name"] in (legs.split() or AWAY)]
        file = tmp_path / "some-legs.json"
        file.write_text(json.dumps(robot), "utf-8")
        persons.append(Person(hardware, tmp_path, "-c", QUICK, "--robot", str(file), *arguments))
        return persons[-1]

    yield start
    for person in persons:
        person.close()


def body(hardware: Hardware) -> Ended:
    assert isinstance(hardware.body, Ended)
    return hardware.body


def off_by(hardware: Hardware, joint: str, shift: float) -> None:
    """The horn sits so far off: the servo reports its ends there."""
    with hardware.lock:
        low, high = body(hardware).ends[joint]
        body(hardware).ends[joint] = low + shift, high + shift


def numbers(person: Person) -> dict[str, Any]:
    [file] = person.out.glob("*.json")
    return json.loads(file.read_text("ascii"))["joints"]


def first_and_others(person: Person, ends: int) -> None:
    person.go()
    for _ in range(ends):  # of the first joint: one wait for all would be a limit on the seconds they take
        person.until("ends at")
    person.go()


def all_limp(hardware: Hardware) -> None:
    with hardware.lock:
        assert not hardware.board.judge.violations
        assert not hardware.body.servos.on.any()


@pytest.mark.slow
@pytest.mark.parametrize(("shift", "says"), [(TOOTH, "higher"), (-TOOTH, "lower")])
def test_a_knee_one_tooth_off(begin: Callable[..., Person], hardware: Hardware, shift: float, says: str) -> None:
    off_by(hardware, "rm_lower", shift)
    person = begin("--knees", "--box", "60", legs="lf lm rm")
    first_and_others(person, 6)
    assert person.ends() == 0, person.text
    found = numbers(person)
    assert found["rm_knee"]["says"] == f"about one tooth off, {says}"
    assert {about["says"] for name, about in found.items() if name != "rm_knee"} == {"looks right"}
    assert [len(about["tries"]) for about in found.values()] == [3, 1, 1]
    low, high = found["lf_knee"]["tries"][0]
    assert (low["at"], high["at"]) == pytest.approx((-1.6, 1.9), abs=0.01)
    assert max(body(hardware).farthest.values()) < e.BEHIND + 2 * e.STEP + 0.02  # never pressed on
    all_limp(hardware)


@pytest.mark.slow
def test_two_hips_one_tooth_off(begin: Callable[..., Person], hardware: Hardware) -> None:
    off_by(hardware, "rf_hip", TOOTH)
    off_by(hardware, "lm_hip", -TOOTH)  # one of its ends then lies beyond what the servo can report
    person = begin("--hips")
    first_and_others(person, 3)
    assert person.ends() == 0, person.text
    found = numbers(person)
    assert found.pop("rf_hip")["says"] == "about one tooth off, higher"
    assert found.pop("lm_hip")["says"].startswith("about one tooth off, lower")
    assert all(about["says"].startswith("looks right") for about in found.values())
    all_limp(hardware)


def orders(person: Person, servo: int) -> list[int]:
    """The counts to which it was sent, alone."""
    packets = [bytes.fromhex(line["out"]) for line in person.lines() if "out" in line]
    return [
        int.from_bytes(p[9:11], "little") for p in packets if p[2] == 5 and p[4] == 1 and p[7:9] == bytes((1, servo))
    ]


def test_on_the_floor_a_knee_has_one_end(begin: Callable[..., Person], hardware: Hardware) -> None:
    person = begin("--joint", "lf_knee")
    person.go()
    assert person.ends() == 0, person.text
    about = numbers(person)["lf_knee"]
    assert [one[0] for one in about["tries"]] == [None] * 3
    assert about["says"].startswith("looks right, by the drawing alone")
    assert hardware.angle("lf_lower") == pytest.approx(-1.19, abs=0.03)  # laid down again
    assert hardware.angle("lf_upper") == pytest.approx(1.82, abs=0.03)
    assert max(body(hardware).farthest.values()) < e.BEHIND + 2 * e.STEP + 0.02  # never pressed on
    sent = orders(person, 1)  # fewer counts: farther out
    assert sent[sent.index(min(sent)) + 1] > 500 - 1.9 / COUNT  # it goes back at once
    all_limp(hardware)


def key(person: Person) -> None:
    person.type("x")


def word(person: Person) -> None:
    person.type("stop\n")


def button(person: Person) -> None:
    person.hardware.press(1)


@pytest.mark.parametrize("stop", [key, word, button])
@pytest.mark.parametrize("phase", ["raising", "turning", "coming back"])
def test_a_person_stops_it(
    begin: Callable[..., Person], hardware: Hardware, stop: Callable[[Person], None], phase: str
) -> None:
    person = begin("--joint", "lf_knee")
    person.go()
    match phase:
        case "raising":
            until(lambda: hardware.angle("lf_lower") > -1.0)
        case "turning":
            until(lambda: hardware.angle("lf_lower") > 1.0)
        case _:
            person.until("ends at")
    stop(person)
    assert person.ends() == 1
    assert "A key or button K1 stopped it." in person.text
    assert "The leg is laid down now" not in person.text  # nothing moves any more
    all_limp(hardware)


def test_the_word_stop_at_the_question(begin: Callable[..., Person], hardware: Hardware) -> None:
    person = begin("--joint", "lf_knee")
    person.answer('"s" to leave it out: ', "stop")
    assert person.ends() == 1
    assert hardware.board.counts["moves"] == 0


def test_something_in_the_way_is_no_end(begin: Callable[..., Person], hardware: Hardware) -> None:
    person = begin("--joint", "lf_knee")
    with hardware.lock:
        body(hardware).ends["lf_lower"] = -1.6, 0.9
    person.go()
    person.until("long before it can end")
    assert person.ends() == 1
    assert hardware.angle("lf_lower") == pytest.approx(-1.19, abs=0.03)
    all_limp(hardware)


def tilt(hardware: Hardware) -> None:
    hardware.body.tilt = (0.0, 0.08)


def warm(hardware: Hardware) -> None:
    servos = hardware.body.servos
    servos.temperature[servos.names.index("lf_lower")] += e.WARMER + 2


def low(hardware: Hardware) -> None:
    hardware.board.battery = 9.7


@pytest.mark.parametrize(
    ("what", "why"), [(tilt, "The body tilted"), (warm, "is too warm"), (low, "The battery is too low")]
)
def test_it_stops_by_itself_and_lays_the_leg_down(
    begin: Callable[..., Person], hardware: Hardware, what: Callable[[Hardware], None], why: str
) -> None:
    person = begin("--joint", "lf_knee")
    person.go()
    until(lambda: hardware.angle("lf_lower") > 0.6)
    with hardware.lock:
        what(hardware)
    person.until(why)
    assert person.ends() == 1
    assert hardware.angle("lf_lower") == pytest.approx(-1.19, abs=0.03)
    all_limp(hardware)


def test_a_silent_servo(begin: Callable[..., Person], hardware: Hardware) -> None:
    person = begin("--joint", "lf_knee")
    person.go()
    until(lambda: hardware.angle("lf_lower") > 0.6)
    hardware.fault("servo-silent", "lf_lower")
    person.until("did not answer twice in a row")
    person.until("The legs were let go.")
    with hardware.lock:
        servos = hardware.body.servos
        assert [n for n, on in zip(servos.names, servos.on, strict=True) if on] == ["lf_lower"]  # it hears nothing
    hardware.clear("servo-silent", "lf_lower")
    person.go()  # it may hold, so it is told once more
    person.ends()
    all_limp(hardware)


@pytest.mark.parametrize(("joint", "angle"), [("limb_shoulder", 0.5), ("limb_yaw", 0.3)])
def test_the_arm_must_be_folded(begin: Callable[..., Person], hardware: Hardware, joint: str, angle: float) -> None:
    person = begin("--joint", "lf_knee")
    person.turn(joint, angle)
    person.go()
    person.until("The arm is not folded")
    assert person.ends() == 1
    assert hardware.board.counts["moves"] == 0


def test_a_leg_far_from_where_it_should_lie(begin: Callable[..., Person], hardware: Hardware) -> None:
    person = begin("--joint", "lf_knee")
    person.turn("lf_upper", 0.4)
    person.turn("lf_lower", 1.9)
    person.turn("lf_hip", 0.7)  # outside the limits of the robot file, too
    person.go()
    assert person.ends() == 0, person.text
    assert "It is brought to 34.4" in person.text
    all_limp(hardware)


def test_wrong_arguments(begin: Callable[..., Person], hardware: Hardware) -> None:
    for arguments, says in (
        ((), "say what to measure"),
        (("--joint", "lf_upper"), "--joint takes"),
        (("--knees", "--box", "30"), r"the box must be at least \d\d mm high"),
    ):
        person = begin(*arguments)
        assert person.ends() == 2
        assert re.search(says, " ".join(person.text.split()))
    assert hardware.board.counts["moves"] == 0


def end(at: float, met: bool = True) -> e.End:
    return e.End(at, met, 0.4)


def test_what_ends_say() -> None:
    drawn = (-1.6, 1.9)
    good = [(end(-1.6), end(1.9))] * 5

    def says(low: e.End | None, high: e.End | None, like: list[e.Pair] = [*good], turn: int = 1) -> str:  # noqa: B006
        return e.verdict(drawn, (low, high), [*like, (low, high)], turn)

    assert says(end(-1.58), end(1.93)) == "looks right"
    assert says(end(-1.35), end(2.04, met=False)) == "about one tooth off, higher"
    assert says(None, end(2.04, met=False)) == "about one tooth off, higher"
    assert says(end(-1.85), end(1.65)) == "about one tooth off, lower"
    assert says(end(-1.85), end(1.65), turn=-1) == "about one tooth off, higher"
    assert says(end(-1.6), end(1.65)).startswith("not sure: its two ends do not agree")
    assert says(end(-1.6), end(2.04, met=False)).startswith("not sure: one end")
    assert says(end(-1.5), end(2.0)).startswith("not sure: +6 degrees")
    assert says(end(-1.85), end(2.04, met=False), []).startswith("not sure")  # the ends contradict each other
    assert says(end(-1.35), end(2.04, met=False), []).startswith("about one tooth off, higher, by the drawing")
    assert says(None, end(1.65), []).startswith("not sure: -14 degrees")  # one end, and only the drawing
    assert says(end(-1.85), end(1.65), []).startswith("about one tooth off, lower, by the drawing alone")
    # All robots differ from the drawing in the same way: that is not a fault of one joint.
    assert says(end(-1.4), end(1.7), [(end(-1.4), end(1.7))] * 5) == "looks right"


def test_a_raised_leg_stays_above_the_floor() -> None:
    """The places of the script, by the shape of the leg, even when the upper leg sits a tooth off."""
    leg = json.loads(ROBOT_JSON.read_text("utf-8"))["leg"][0]
    floor = -e.HIPS_ABOVE_BELLY
    for upper, knee in (e.UP, e.KNEE_OUT, *e.TURN.values()):
        assert min(e.height(leg, upper + tooth, knee) for tooth in (-TOOTH, 0, TOOTH)) > floor + 0.005
    assert e.height(leg, e.KNEE_IN[0], -1.6) < floor  # so this end needs a box
    assert 0.04 < e.lowest_box([leg]) <= 0.06  # 60 mm are named in the text of the script


def test_hips_turn_away_from_the_middle_leg() -> None:
    """By the shape of the legs: the wrong way, a raised leg would run into its neighbor."""
    robot = json.loads(ROBOT_JSON.read_text("utf-8"))
    nowhere: Any = None  # without a port: anything sent would fail
    ends = e.Ends(nowhere, e.f.load(ROBOT_JSON)[0], robot, 0.0)
    for leg in robot["leg"]:
        x, turn = leg["hip_at"][0], ends.kind(f"{leg['name']}_hip")[1]
        ahead = math.cos(leg["zero"][0] + 0.3 * turn) - math.cos(leg["zero"][0])
        assert ahead * (x or -1) > 0, leg["name"]  # front legs ahead, rear and middle legs back
