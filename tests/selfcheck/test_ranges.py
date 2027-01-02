"""What the check concludes from where the joints end, without a robot."""

import math
from dataclasses import replace

import pytest

from hexodus_robot import robotfile
from hexodus_robot.selfcheck.ranges import DEGREE, Ended, Finding, Known, Pair, drawn, judge

ROBOT = robotfile.load_robot("rospider")
JOINTS = {joint.name: joint for joint in ROBOT.joint}
LEGS = [name for leg in ROBOT.leg for name in leg.joints]
SCALE = math.radians(120)


def healthy() -> Known:
    def stop(name: str, side: int) -> Ended:
        end = drawn(JOINTS[name])[side]
        return Ended(JOINTS[name].limits[side], "free") if end is None else Ended(end, "end")

    return Known(
        stops={name: (stop(name, 0), stop(name, 1)) for name in LEGS},
        limits={name: JOINTS[name].limits for name in LEGS},
        scale=dict.fromkeys(LEGS, (-SCALE, SCALE)),
    )


def ended(known: Known, name: str, low: float | None, high: float | None, why: str = "end") -> Known:
    """Its ends lie off by so many degrees, both counted upward. None: as before."""
    stops = [
        stop if off is None or stop is None else Ended(stop.at + off * DEGREE, why)  # type: ignore[arg-type]
        for stop, off in zip(known.stops[name], (low, high), strict=True)
    ]
    return replace(known, stops={**known.stops, name: (stops[0], stops[1])})


def held(known: Known, name: str, at: Pair) -> Known:
    """Something holds it there."""
    low, high = known.stops[name]
    stops = (Ended(at[0], "held") if at[0] is not None else low, Ended(at[1], "held") if at[1] is not None else high)
    return replace(known, stops={**known.stops, name: stops})


def test_a_healthy_robot_has_nothing_to_say_and_nothing_to_store() -> None:
    assert set(judge(ROBOT, healthy()).values()) == {Finding()}


@pytest.mark.parametrize("off", [2.5, 4, 7, 14.4, 15.4, -2.5, -4, -7, -14.4])
def test_both_ends_of_a_knee_off_alike_are_its_zero_point(off: float) -> None:
    known = ended(healthy(), "lm_lower", off - 0.5, off + 0.5)
    if 109 + off > 120:  # beyond what a servo reports: it runs freely to there
        known = replace(known, stops={**known.stops, "lm_lower": (known.stops["lm_lower"][0], Ended(SCALE, "free"))})
    found = judge(ROBOT, known)
    assert math.degrees(found["lm_lower"].shift) == pytest.approx(off, abs=0.6)
    assert not found["lm_lower"].said
    assert all(found[name] == Finding() for name in LEGS if name != "lm_lower")


@pytest.mark.parametrize(
    ("low", "high"),
    [
        (1, 1),  # play
        (0.5, 1.5),
    ],
)
def test_a_small_shift_is_neither_stored_nor_named(low: float, high: float) -> None:
    assert judge(ROBOT, ended(healthy(), "lm_lower", low, high))["lm_lower"] == Finding()


@pytest.mark.parametrize(
    ("joint", "low", "high", "word"),
    [
        ("lm_lower", 0, -6, "6 degrees early"),  # one end only
        ("lm_lower", 4, -4, "4 degrees early"),  # to different sides
        ("lm_lower", -4, -8, "8 degrees early"),  # not by the same
        ("lm_lower", 18, 18, "18 degrees"),  # more than a tooth
        ("lf_hip", 4, None, "4 degrees early"),
        ("lr_hip", None, 4, "4 degrees late"),
    ],
)
def test_what_has_another_reason_is_said_and_not_stored(
    joint: str, low: float | None, high: float | None, word: str
) -> None:
    found = judge(ROBOT, ended(healthy(), joint, low, high))[joint]
    assert word in " ".join(found.said)
    assert (found.shift, found.limits) == (0.0, (None, None))


def test_a_knee_held_past_its_limit_but_before_its_end_is_said() -> None:
    at = 80 * DEGREE  # its limit is 69 and its end 109
    for known in (held(healthy(), "lm_lower", (None, at)), held(healthy(), "lm_lower", (-88 * DEGREE, None))):
        again = replace(known, before={"lm_lower": (-88 * DEGREE, at)})
        for one in (judge(ROBOT, known)["lm_lower"], judge(ROBOT, again)["lm_lower"]):
            assert "held at" in " ".join(one.said)
            assert "before its end" in " ".join(one.said)
            assert one == Finding(said=one.said)  # its range is whole, so there is nothing to store


@pytest.mark.parametrize(
    ("stored", "off", "shift"),
    [
        (10, 4, 4),
        (-7, 7, 7),
        (13, 2.5, 1.9),  # a whole tooth, read a little too large: as much as is allowed, 14.9
        (10, 7, 0),  # 17 degrees are more than a tooth
        (14.9, 2.1, 0),
        (-10, -7, 0),
    ],
)
def test_with_what_is_stored_already_a_zero_point_is_no_more_than_a_tooth(
    stored: float, off: float, shift: float
) -> None:
    known = replace(ended(healthy(), "lm_lower", off, off), zeros={"lm_lower": stored * DEGREE})
    found = judge(ROBOT, known)["lm_lower"]
    assert math.degrees(found.shift) == pytest.approx(shift, abs=0.01)
    assert bool(found.said) == (shift == 0 and abs(off) > 3)  # so good is the drawing


def test_all_knees_alike_are_a_wrong_drawing_and_said_only() -> None:
    known = healthy()
    knees = [leg.joints[2] for leg in ROBOT.leg]
    for knee in knees:
        known = ended(known, knee, 5, 5)
    found = judge(ROBOT, known)
    assert all(found[knee].shift == 0 and found[knee].said for knee in knees)


def test_from_a_few_legs_alone_nothing_is_stored() -> None:
    known = ended(healthy(), "lm_lower", 7, 7)
    few = replace(known, stops={name: known.stops[name] for name in LEGS[:9]})
    found = judge(ROBOT, few)["lm_lower"]
    assert found.shift == 0
    assert found.said


def test_touches_that_differ_and_an_end_that_is_missing_are_said() -> None:
    assert "different places" in judge(ROBOT, ended(healthy(), "lm_lower", None, 0, "unsure"))["lm_lower"].said[0]
    missing = ended(healthy(), "lf_hip", -18, None, "free")
    assert "met no end" in judge(ROBOT, missing)["lf_hip"].said[0]


@pytest.mark.parametrize("joint", ["lm_lower", "lm_upper", "lm_hip"])
def test_what_holds_a_joint_inside_its_range_narrows_it_only_the_second_time(joint: str) -> None:
    at = JOINTS[joint].limits[1] - 12 * DEGREE
    first = judge(ROBOT, held(healthy(), joint, (None, at)))[joint]
    assert first.held == (None, at)
    assert "inside its range" in first.said[0]
    assert (first.shift, first.limits) == (0.0, (None, None))

    again = held(healthy(), joint, (None, at + 1.5 * DEGREE))
    second = judge(ROBOT, replace(again, before={joint: first.held}))[joint]
    assert second.limits[0] is None
    assert second.limits[1] == pytest.approx(at - 0.5 * DEGREE)
    elsewhere = held(healthy(), joint, (None, at - 3 * DEGREE))
    assert judge(ROBOT, replace(elsewhere, before={joint: first.held}))[joint].limits == (None, None)
    narrowed = replace(again, before={joint: first.held}, limits={**again.limits, joint: (-1.0, at - 0.5 * DEGREE)})
    assert judge(ROBOT, narrowed)[joint].limits == (None, None)  # that is in force already


def test_a_knee_whose_inner_end_lies_inside_its_range_because_of_its_horn_is_not_held_by_a_cable() -> None:
    known = ended(healthy(), "rr_lower", 14.4, None)
    known = replace(known, stops={**known.stops, "rr_lower": (known.stops["rr_lower"][0], Ended(SCALE, "free"))})
    assert judge(ROBOT, known)["rr_lower"].held == (None, None)
