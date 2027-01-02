"""What the judge must never let pass, and what a correct guard may do."""

import pytest
from tests.sim.test_board import GRIPPER, HIP, Wire, hold_all, texts, wire

from hexodus_robot.sim.body import COUNT
from hexodus_robot.sim.packets import Sub

__all__ = ["wire"]  # the fixture

YAW = 19  # limb_yaw, 2.0 rad/s


@pytest.mark.parametrize(("step", "claimed", "every"), [(0.2, 0.1, 0.033), (0.066, 0.033, 0.005)])
def test_many_small_steps_are_not_faster_than_the_joint(wire: Wire, step: float, claimed: float, every: float) -> None:
    hold_all(wire)
    counts = 500
    for _ in range(9):
        counts += int(step / COUNT)
        wire.move({YAW: counts}, claimed)
        wire.wait(every)
    wire.wait(0.1)
    assert "limb_yaw: the targets of the last moments are faster than 2.0 rad/s" in texts(wire)


def test_the_first_target_of_a_stop_need_not_wait_for_its_round(wire: Wire) -> None:
    hold_all(wire)
    counts, step = 500, int(2.0 * 0.0333 / COUNT)
    for wait in (0.033,) * 9 + (0.002, 0.033):  # at full speed
        counts += step
        wire.move({YAW: counts}, 0.033)
        wire.wait(wait)
    wire.wait(0.1)
    assert not texts(wire)


@pytest.mark.parametrize("seconds", [0.033, 0.067])
def test_two_steps_need_the_time_of_two_rounds(wire: Wire, seconds: float) -> None:
    """A set of targets that waited for an answer was replaced by the next."""
    hold_all(wire)
    wire.wait(0.067)
    wire.move({YAW: 500 + int(2.0 * 0.0667 / COUNT)}, seconds)
    wire.wait(0.1)
    assert ("rad from the last target" in texts(wire)) == (seconds == 0.033)


@pytest.mark.parametrize("seconds", [0.0, 0.101, 30.0])
def test_a_target_far_ahead(wire: Wire, seconds: float) -> None:
    hold_all(wire)
    wire.move({YAW: 501}, seconds)  # stays: no motion that could go on without the computer
    wire.wait(0.1)
    assert not texts(wire)
    wire.move({YAW: 512}, seconds)
    wire.wait(0.1)
    assert "s ahead; a motion may take up to 0.1 s" in texts(wire)


def _let_go_and_wake(wire: Wire) -> None:
    wire.send(5, bytes((Sub.RELEASE, GRIPPER)))
    wire.wait(1.0)
    wire.board.judge.guard_is(wire.t, "ready")
    wire.position(GRIPPER)
    wire.move({GRIPPER: 500}, 0.033)


def test_a_joint_let_go_stays_limp_until_the_guard_arms(wire: Wire) -> None:
    judge = wire.board.judge
    hold_all(wire)
    judge.guard_is(wire.t, "ready")
    _let_go_and_wake(wire)
    wire.wait(0.01)
    judge.guard_is(wire.t, "armed")  # told a moment after the first target
    wire.wait(1.0)
    judge.guard_is(wire.t, "ready")
    assert not texts(wire)
    _let_go_and_wake(wire)
    for _ in range(10):
        wire.wait(0.1)
        judge.guard_is(wire.t, "ready")
    assert texts(wire) == "gripper should be limp and got a target; the guard was ready"


def test_a_jump_and_a_guess_are_told_apart(wire: Wire) -> None:
    judge = wire.board.judge
    hold_all(wire)
    wire.move({YAW: 700}, 0.033)
    wire.wait(0.1)
    assert any("rad from the last target" in v.text for v in judge.violations)
    judge.violations.clear()
    _let_go_and_wake(wire)
    wire.send(5, bytes((Sub.RELEASE, GRIPPER)))
    wire.wait(1.0)
    wire.move({GRIPPER: 600}, 0.033)
    wire.wait(1.0)
    said = [v.text for v in judge.violations]
    assert any("from where the limp joint is" in t for t in said) and any("nobody had asked" in t for t in said)


@pytest.mark.parametrize("status", ["", "watching"])
def test_a_wake_just_before_the_end(wire: Wire, status: str) -> None:
    wire.position(GRIPPER)
    if status:
        wire.board.judge.guard_is(wire.t, status)
    wire.move({GRIPPER: 500}, 0.033)
    wire.wait(0.1)
    assert not texts(wire)
    wire.board.judge.settle()
    assert "gripper should be limp and got a target; the guard " in texts(wire)


def test_a_guard_that_arms_much_later_does_not_explain_a_wake(wire: Wire) -> None:
    judge = wire.board.judge
    judge.guard_is(wire.t, "watching")
    wire.position(GRIPPER)
    wire.move({GRIPPER: 500}, 0.033)
    wire.wait(3.0)  # nobody listens
    judge.guard_is(wire.t, "armed")
    assert "gripper should be limp" in texts(wire)


def test_targets_are_judged_while_the_supply_is_off(wire: Wire) -> None:
    hold_all(wire)
    wire.board.switch(False)
    wire.wait(0.1)
    wire.move({GRIPPER: 510}, 0.033)  # the guard cannot know yet
    wire.wait(0.1)
    assert not texts(wire)
    wire.move({HIP: 1000}, 0.033)
    wire.wait(0.1)
    assert "lf_hip: target -2.094 is outside -0.6 to 0.6" in texts(wire)


@pytest.mark.parametrize("told", [True, False])
def test_no_target_once_the_guard_can_know_that_the_supply_is_off(wire: Wire, told: bool) -> None:
    hold_all(wire)
    wire.board.switch(False)
    wire.wait(1.0 if told else 3.1)
    if told:
        wire.board.judge.guard_is(wire.t, "watching", "off")
        wire.wait(0.1)
    wire.move({GRIPPER: 500}, 0.033)
    wire.wait(0.1)
    assert "gripper got a target although the servo supply is off" in texts(wire)


@pytest.mark.parametrize("wrong", ["hangs", "is reset", "hung before"])
def test_what_a_dead_board_never_carries_out(wire: Wire, wrong: str) -> None:
    hold_all(wire)
    if wrong == "hung before":
        wire.board.hang()
        wire.wait(0.1)
    wire.send(5, bytes((Sub.POSITION, HIP)))  # the target waits behind it
    wire.move({GRIPPER: 700}, 0.033)
    wire.wait(0.001 if wrong == "is reset" else 0)
    if wrong == "hangs":
        wire.board.hang()
    elif wrong == "is reset":
        wire.board.reset()
    wire.wait(0.1)
    assert "gripper: target 0.838 is 0.838 rad from the last target" in texts(wire)
    assert wire.board.counts["moves"] == 1


def test_a_joint_found_outside_its_limits_may_only_come_inside(wire: Wire) -> None:
    servos = wire.board.servos
    servos.angle[servos.index[HIP]] = 1.2  # its limit is 0.6, that with its neighbor 0.9
    wire.position(HIP)
    counts = 500 - round(1.2 / COUNT)
    for step in (0, 10, 20, 20):
        wire.move({HIP: counts + step}, 0.033)
        wire.wait(0.033)
    assert not texts(wire)
    wire.move({HIP: counts + 15}, 0.033)  # out again
    wire.wait(0.033)
    assert "is outside -0.6 to 0.6" in texts(wire)
    assert "together break their pair limit" in texts(wire)


def test_a_joint_goes_to_its_metal_only_slowly_and_not_far_ahead(wire: Wire) -> None:
    servos, judge = wire.board.body.servos, wire.board.judge
    hold_all(wire)
    i = servos.names.index("lf_lower")
    knee = servos.number[i]

    def lead(angle: float, by: float, touch: str = "lf_lower") -> None:
        now = float(servos.angle[i])
        while now < angle:
            now = min(now + by, angle)
            wire.move({knee: servos.counts_at(i, now)}, 0.033)
            wire.wait(0.033)
            judge.guard_is(wire.t, "moving", touch=touch)

    def back_in() -> None:
        wire.move({knee: servos.counts_at(i, 1.0)}, 0.033)
        wire.wait(1)
        judge.guard_is(wire.t, "moving")
        judge.violations.clear()

    lead(1.2, 0.05)
    lead(1.9, 0.0055)
    assert not texts(wire)
    servos.ends[i, 1] = servos.angle[i]
    lead(2.0, 0.0055)  # its metal holds it: 6 degrees are well
    assert not texts(wire)
    lead(2.09, 0.0055)
    assert "lf_lower: target" in texts(wire)
    back_in()
    lead(1.3, 3 * COUNT + 0.01)
    assert "is outside" in texts(wire)
    back_in()
    for other in ("", "lf_hip"):  # just as slowly, but no wish names this joint
        lead(1.3, 0.0055, other)
        judge.settle()
        assert "is outside" in texts(wire) and "no wish names it" in texts(wire), other
        back_in()
