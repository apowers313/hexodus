"""How commands become one wish, round by round. No ROS and no socket: every round is one call."""

import asyncio
import math
from typing import Any

import pytest

from hexodus.moving import FRESH, REPEAT, Driver, Movement, Outcome, Tolerance, Walk
from hexodus.path import JointPath
from hexodus.wire.messages.guard import Keep, Pose, Result, State, Wish
from rospider_os import robotfile

ROUND = 1 / 30
ROBOT = robotfile.describe(robotfile.load_robot("rospider"), "")
NAMES = list(ROBOT.joints)
US = {"kind": "ros", "name": "ROS", "client": 7, "since": 0.0}


class Rounds:
    """Plays the guard's part: the next state, with joints that do what the last wish said."""

    def __init__(self) -> None:
        self.hints: list[str] = []
        self.driver = Driver(ROBOT.joints, self.hints.append)
        self.driver.client, self.driver.lease = 7, "abcdef"
        self.joints = dict.fromkeys(NAMES, 0.0)
        self.number, self.now = 0, 100.0
        self.fields: dict[str, Any] = {"status": "ready", "holder": US}
        self.sent: list[Wish | Keep | None] = []

    def next(self, **changes: Any) -> Wish | Keep | None:
        self.fields |= changes
        self.number += 1
        self.now += ROUND
        nothing = [None] * len(NAMES)
        state = State.model_validate(
            {
                "t": "state", "now": self.now, "round": self.number, "force": "holding", "posture": "standing",
                "supply": "on", "warnings": [], "cannot": {}, "battery": {}, "imu": [], "moved": (0.0, 0.0, 0.0),
                "gripped": False, "commanded": list(self.joints.values()), "measured": list(self.joints.values()),
                "taken": [self.now] * len(NAMES), "temperature": nothing, "voltage": nothing, "health_taken": nothing,
                "holding": nothing, "counters": {},
            } | {k: v for k, v in self.fields.items() if v is not None}
        )  # fmt: skip
        sent = self.driver.step(state, self.number)
        self.sent.append(sent)
        if isinstance(sent, Wish):
            self.joints |= sent.joints or {}
        return sent

    def answer(self, wish: Wish | Keep | None, **fields: Any) -> None:
        assert isinstance(wish, Wish)
        given: dict[str, Any] = {"ok": True} | fields
        assert self.driver.answered(Result(t="result", now=self.now, id=wish.id, **given))


@pytest.fixture
def rounds() -> Rounds:
    rounds = Rounds()
    rounds.next()
    return rounds


def limb(points: list[tuple[float, dict[str, float]]], **more: Any) -> Movement:
    path = JointPath(points, dict.fromkeys(NAMES, 0.0), ROBOT.joints)
    tolerance = more.pop("tolerance", Tolerance({}, {}, 1.0))
    return Movement(path, tolerance, asyncio.get_running_loop().create_future(), **more)


def test_at_rest_only_keep_is_sent_ten_times_a_second(rounds: Rounds) -> None:
    sent = [rounds.next() for _ in range(60)]
    assert not [s for s in sent if isinstance(s, Wish)]
    assert 15 <= len([s for s in sent if isinstance(s, Keep)]) <= 21


def test_nothing_is_sent_without_the_lease(rounds: Rounds) -> None:
    rounds.driver.lost("released")
    rounds.driver.drive((0.1, 0.0, 0.0), rounds.now)
    rounds.driver.pose(Pose(height=0.09))
    assert rounds.next(holder=None) is None
    rounds.driver.lease = "abcdef"  # taken again: what was asked meanwhile is not done now
    assert not isinstance(rounds.next(holder=US), Wish)


def test_silence_on_cmd_vel_stops_the_robot_and_keeps_control(rounds: Rounds) -> None:
    asked, seen = rounds.now, rounds.number
    rounds.driver.drive((0.1, 0.0, 0.2), asked)
    while True:
        wish = rounds.next(status="moving")
        assert isinstance(wish, Wish)
        if wish.velocity is None:
            break
        assert wish.velocity == (0.1, 0.0, 0.2)
        assert wish.seen == seen, "an old speed must not look new to the guard"
    assert FRESH < rounds.now - asked < 0.45, "before the guard gives up on the last wish"
    # Until it is at rest, wishes without speed go on, but not in every round: each makes the robot count as moving.
    later = [rounds.next() for _ in range(30)]
    wishes = [s for s in later if isinstance(s, Wish)]
    assert 1 / REPEAT - 1 <= len(wishes) <= 1 / REPEAT + 1
    assert all(w.velocity is None and w.pose is None and w.joints is None for w in wishes)
    assert rounds.driver.lease


def test_a_zero_speed_stops_at_once_and_is_not_repeated_at_rest(rounds: Rounds) -> None:
    rounds.driver.drive((0.1, 0.0, 0.0), rounds.now)
    rounds.next()
    rounds.driver.drive((0.0, 0.0, 0.0), rounds.now)
    wish = rounds.next(status="moving")
    assert isinstance(wish, Wish) and wish.velocity == (0.0, 0.0, 0.0)
    rounds.next(status="ready")
    for _ in range(30):
        rounds.driver.drive((0.0, 0.0, 0.0), rounds.now)
        assert not isinstance(rounds.next(), Wish)


def test_a_pose_is_sent_until_it_is_accepted(rounds: Rounds) -> None:
    pose = Pose(height=0.09, roll=0.1, pitch=0.0)
    rounds.driver.pose(pose)
    first, second = rounds.next(), rounds.next(status="moving")
    assert isinstance(first, Wish) and isinstance(second, Wish) and first.pose == second.pose == pose
    rounds.answer(first)
    after = rounds.next()
    assert not (isinstance(after, Wish) and after.pose)


def test_while_the_robot_folds_something_first_the_wish_goes_on_and_the_path_waits(rounds: Rounds) -> None:
    async def play() -> None:
        movement = limb([(1.0, {"limb_yaw": 1.0})])
        rounds.driver.play("limb", movement)
        first = rounds.next()
        assert isinstance(first, Wish) and first.joints
        for _ in range(60):
            again = rounds.next(status="moving", playing="rest_limb")
            assert isinstance(again, Wish) and again.joints == first.joints
        after = rounds.next(playing=None)
        assert isinstance(after, Wish) and after.joints
        assert after.joints["limb_yaw"] == pytest.approx(first.joints["limb_yaw"] + ROUND, abs=1e-3)
        assert not movement.done.done()

        rounds.driver.stop_playing("limb", Outcome("canceled"))
        empty = rounds.next(playing="rest_limb")
        assert isinstance(empty, Wish) and not empty.joints

    asyncio.run(play())


def test_what_folds_for_standing_up_is_not_disturbed(rounds: Rounds) -> None:
    rounds.driver.drive((0.1, 0.0, 0.0), rounds.now)
    rounds.next()
    rounds.driver.standing_up = True
    rounds.next(status="moving")
    rounds.driver.standing_up = False
    assert not [s for s in (rounds.next(playing="rest_limb") for _ in range(30)) if isinstance(s, Wish)]


def test_a_refused_pose_does_not_end_a_path(rounds: Rounds) -> None:
    async def play() -> None:
        movement = limb([(2.0, {"limb_yaw": 1.0})])
        rounds.driver.play("limb", movement)
        rounds.driver.pose(Pose(height=0.5))
        rounds.driver.drive((0.1, 0.0, 0.0), rounds.now)
        wish = rounds.next()
        assert isinstance(wish, Wish) and wish.pose and wish.joints and wish.velocity
        rounds.answer(wish, ok=False, error="outside_limits", part="height", allowed=(0.06, 0.125))
        wish = rounds.next()
        assert isinstance(wish, Wish) and not wish.pose and wish.joints and wish.velocity
        assert not movement.done.done()
        assert "0.125" in rounds.hints[0]

    asyncio.run(play())


def test_what_the_robot_cannot_do_is_left_out_and_said(rounds: Rounds) -> None:
    async def play() -> None:
        rounds.driver.play("limb", limb([(2.0, {"limb_yaw": 1.0})]))
        rounds.driver.drive((0.1, 0.0, 0.0), rounds.now)
        wish = rounds.next(cannot={"walk": "locked_hot"})
        assert isinstance(wish, Wish) and wish.velocity is None and wish.joints
        assert "locked_hot" in rounds.hints[0]

    asyncio.run(play())


def test_a_path_is_played_one_tenth_ahead_and_ends_when_measured(rounds: Rounds) -> None:
    async def play() -> None:
        movement = limb([(1.0, {"limb_yaw": 0.5}), (2.0, {"limb_yaw": 0.5, "limb_roll": -0.4})])
        rounds.driver.play("limb", movement)
        wish = rounds.next()
        assert isinstance(wish, Wish) and wish.joints == {
            "limb_yaw": pytest.approx(0.05),
            "limb_roll": pytest.approx(-0.02),
        }
        began = rounds.now
        while not movement.done.done():
            rounds.next(status="moving")
        assert movement.done.result() == Outcome()
        assert 2.2 <= rounds.now - began < 2.5
        assert rounds.joints["limb_yaw"] == pytest.approx(0.5) and rounds.joints["limb_roll"] == pytest.approx(-0.4)
        rounds.next(status="ready")
        assert not isinstance(rounds.next(), Wish), "after its end a path says nothing any more"

    asyncio.run(play())


def test_a_joint_that_does_not_arrive_is_named(rounds: Rounds) -> None:
    async def play() -> None:
        movement = limb([(0.5, {"limb_yaw": 0.5, "limb_roll": 0.1})])
        rounds.driver.play("limb", movement)
        while not movement.done.done():
            measured = [0.0 if name == "limb_yaw" else angle for name, angle in rounds.joints.items()]
            rounds.next(measured=measured)
        outcome = movement.done.result()
        assert outcome.code == "goal_tolerance" and "limb_yaw is 0.500 rad off" in outcome.text

    asyncio.run(play())


def test_a_joint_that_leaves_its_path_ends_it(rounds: Rounds) -> None:
    async def play() -> None:
        movement = limb([(1.0, {"limb_yaw": 1.0})], tolerance=Tolerance({"limb_yaw": 0.3}, {}, 1.0))
        rounds.driver.play("limb", movement)
        began = rounds.now
        while not movement.done.done():
            rounds.next(measured=[0.0] * len(NAMES))
        assert movement.done.result().code == "path_tolerance"
        assert rounds.now - began == pytest.approx(0.35, abs=0.05)

    asyncio.run(play())


def test_a_gripper_that_holds_something_is_done(rounds: Rounds) -> None:
    async def play() -> None:
        movement = limb([(0.3, {"gripper": -0.4})], grips=True)
        rounds.driver.play("gripper", movement)
        while not movement.done.done():
            sent = [0.0] * len(NAMES)  # it stays where it touched the object
            rounds.next(commanded=sent, measured=sent, gripped=True)
        assert movement.done.result() == Outcome(stalled=True)

    asyncio.run(play())


@pytest.mark.parametrize("reason", ["stopped", "taken_over"])
def test_the_end_of_control_ends_everything_for_good(rounds: Rounds, reason: str) -> None:
    async def play() -> None:
        both = [limb([(2.0, {"limb_yaw": 1.0})]), limb([(1.0, {"gripper": 0.5})])]
        for controller, movement in zip(("limb", "gripper"), both, strict=True):
            rounds.driver.play(controller, movement)
        rounds.driver.drive((0.1, 0.0, 0.0), rounds.now)
        rounds.next()
        end = {"now": rounds.now, "who": {"kind": "ros", "name": "ROS"}, "reason": reason}
        assert rounds.next(status="settling", holder=None, last_end=end) is None
        assert [m.done.result().code for m in both] == [reason, reason]
        rounds.driver.lease = "123456"  # control again: nothing moves
        sent = [rounds.next(status="ready", holder=US) for _ in range(30)]
        assert not [s for s in sent if isinstance(s, Wish)]

    asyncio.run(play())


def test_no_wish_while_the_robot_stands_up(rounds: Rounds) -> None:
    rounds.driver.standing_up = True
    rounds.driver.drive((0.1, 0.0, 0.0), rounds.now)
    assert not isinstance(rounds.next(status="moving"), Wish), "it would end the standing up"
    rounds.driver.standing_up = False
    rounds.driver.pose(Pose(height=0.09))
    sent = [rounds.next(playing="stand") for _ in range(30)]
    assert not [s for s in sent if isinstance(s, Wish)] and len([s for s in sent if isinstance(s, Keep)]) >= 7
    assert not isinstance(rounds.next(status="ready", playing=None), Wish), "the pose from before is out of date"


def test_why_a_goal_is_refused(rounds: Rounds) -> None:
    driver = rounds.driver
    assert driver.refusal("joints") == ""
    rounds.next(status="watching")
    assert driver.refusal("joints") == "not_armed"
    rounds.next(status="moving", playing="stand")
    assert driver.refusal("joints") == "busy"
    rounds.next(playing=None, cannot={"joints": "locked_battery"})
    assert driver.refusal("joints") == "locked_battery"
    rounds.next(holder=None)
    assert driver.refusal("joints") == "no_lease"
    driver.disconnected()
    assert driver.refusal("joints") == "guard_silent"


def test_a_goal_that_names_no_limit_is_done_at_the_end_of_its_path(rounds: Rounds) -> None:
    async def play() -> None:
        movement = limb([(0.2, {"limb_yaw": 0.1})], tolerance=Tolerance({}, {"limb_yaw": math.inf}, 1.0))
        rounds.driver.play("limb", movement)
        while not movement.done.done():
            rounds.next(measured=[None] * len(NAMES))
        assert movement.done.result() == Outcome()

    asyncio.run(play())


def walked(number: int, gone: float, done: bool) -> dict[str, Any]:
    return {"number": number, "gone": gone, "reached": done, "done": done}


def test_a_walk_and_a_speed_name_their_gait(rounds: Rounds) -> None:
    async def play() -> None:
        rounds.driver.drive((0.1, 0.0, 0.0), rounds.now, "ripple")
        wish = rounds.next()
        assert isinstance(wish, Wish) and wish.gait == "ripple"
        rounds.driver.walk(Walk((0.1, 0.0, 0.0), "steps", 2, asyncio.get_running_loop().create_future(), gait="wave"))
        wish = rounds.next()
        assert isinstance(wish, Wish) and wish.gait == "wave"

    asyncio.run(play())


def test_a_walk_goes_on_beside_a_path_and_a_pose(rounds: Rounds) -> None:
    async def play() -> None:
        walk, movement = (
            Walk((0.1, 0.0, 0.0), "meters", 0.5, asyncio.get_running_loop().create_future()),
            limb([(2.0, {"limb_yaw": 1.0})]),
        )
        rounds.driver.walk(walk)
        rounds.driver.play("limb", movement)
        rounds.driver.pose(Pose(height=0.09))
        first = rounds.next(walked=walked(1, 0.5, True))  # of somebody's walk before
        assert isinstance(first, Wish) and first.pose and first.joints and first.velocity == (0.1, 0.0, 0.0)
        assert first.until and (first.until.unit, first.until.amount) == ("meters", 0.5)
        for _ in range(30):  # longer than a cmd_vel would count
            wish = rounds.next(status="moving", walked=walked(first.until.number, 0.2, False))
            assert isinstance(wish, Wish) and wish.until == first.until and wish.seen == rounds.number
        assert not walk.done.done() and walk.gone == 0.2
        wish = rounds.next(walked=walked(first.until.number, 0.5, True))
        assert walk.done.result() == Outcome()
        assert isinstance(wish, Wish) and wish.velocity is None and wish.until is None and wish.joints

    asyncio.run(play())


def test_what_the_limb_cannot_do_does_not_end_a_walk(rounds: Rounds) -> None:
    async def play() -> None:
        walk = Walk((0.1, 0.0, 0.0), "steps", 2, asyncio.get_running_loop().create_future())
        rounds.driver.walk(walk)
        rounds.next(cannot={"joints": "too_hot"})
        assert not walk.done.done()
        rounds.next(cannot={"walk": "too_hot"})
        assert walk.done.result().code == "too_hot"

    asyncio.run(play())


def alone(rounds: Rounds) -> None:
    """The Driver of one call of the library, in place of the one that several ROS programs share."""
    rounds.driver = Driver(ROBOT.joints, rounds.hints.append, alone=True)
    rounds.driver.client, rounds.driver.lease = 7, "abcdef"


def timed(seconds: float, **more: Any) -> Walk:
    return Walk((0.1, 0.0, 0.0), "seconds", seconds, asyncio.get_running_loop().create_future(), **more)


def test_a_walk_for_seconds_counts_the_accepted_speed_and_not_the_folding_before(rounds: Rounds) -> None:
    async def play() -> None:
        alone(rounds)
        walk = timed(1.0)
        rounds.driver.walk(walk)
        wish = rounds.next()
        assert isinstance(wish, Wish) and wish.velocity == (0.1, 0.0, 0.0) and wish.until is None
        rounds.answer(wish, velocity=(0.08, 0.0, 0.0))
        for _ in range(60):  # two seconds in which something is put back into its place
            again = rounds.next(status="moving", playing="rest_limb")
            assert isinstance(again, Wish) and again.velocity == (0.1, 0.0, 0.0)
        began = rounds.now
        rounds.fields["playing"] = None
        while not walk.done.done():
            assert isinstance(rounds.next(), Wish)
        assert rounds.now - began == pytest.approx(1.0, abs=2 * ROUND)
        assert (walk.commanded, walk.speed) == ((0.08, 0.0, 0.0), (0.08, 0.0, 0.0))

        turns = Walk((0.0, 0.0, 1.0), "seconds", 2.0, asyncio.get_running_loop().create_future())
        alone(rounds)
        rounds.driver.walk(turns)
        rounds.answer(rounds.next(), velocity=(0.0, 0.0, math.pi / 2))
        for _ in range(30):
            wish = rounds.next()
        rounds.answer(wish, velocity=(0.1, 0.0, 0.0))  # a speed that changes on the way: now along its left
        while not turns.done.done():
            rounds.next()
        assert turns.commanded == pytest.approx((0.0, 0.1, math.pi / 2), abs=0.06)

    asyncio.run(play())


def test_the_sound_before_the_step_of_an_assistant_is_no_walking(rounds: Rounds) -> None:
    async def play() -> None:
        walk = timed(0.5, announced=True)
        rounds.driver.walk(walk)
        for _ in range(30):
            wish = rounds.next(status="ready")
            assert isinstance(wish, Wish) and wish.velocity
            rounds.answer(wish, velocity=(0.1, 0.0, 0.0))
        assert walk.commanded == (0.0, 0.0, 0.0)
        began = rounds.now
        while not walk.done.done():
            rounds.next(status="moving")
        assert rounds.now - began == pytest.approx(0.5, abs=2 * ROUND)

    asyncio.run(play())


def test_a_walk_without_an_answer_is_noticed_and_does_not_end(rounds: Rounds) -> None:
    async def play() -> None:
        walk = timed(0.1)
        rounds.driver.walk(walk)
        first = rounds.next()
        for _ in range(10):
            rounds.next(status="moving")
        assert isinstance(first, Wish) and rounds.driver.unanswered == first.seen
        assert not walk.done.done(), "nobody knows whether it walks"

    asyncio.run(play())


def test_a_path_without_tolerance_ends_when_its_last_point_was_accepted(rounds: Rounds) -> None:
    async def play() -> None:
        alone(rounds)
        movement = limb([(0.5, {"limb_yaw": 0.1})], tolerance=None)
        rounds.driver.play("", movement)
        sent = [rounds.next(status="moving") for _ in range(30)]
        wish = sent[-1]
        assert not movement.done.done(), "every wish may have been too late"
        assert isinstance(wish, Wish) and wish.joints == {"limb_yaw": 0.1}
        rounds.answer(wish)
        rounds.next()
        assert movement.done.result() == Outcome()

    asyncio.run(play())


def test_a_path_is_made_anew_from_where_the_folding_has_left_the_joints(rounds: Rounds) -> None:
    async def play() -> None:
        alone(rounds)
        places = iter([0.5, 0.25, 0.0])

        def way() -> JointPath:
            return JointPath([(1.0, {"limb_yaw": 1.0})], {"limb_yaw": next(places)}, ROBOT.joints)

        movement = Movement(way(), None, asyncio.get_running_loop().create_future(), again=way)
        rounds.driver.play("", movement)
        rounds.next(status="moving", playing="rest_limb")  # it is folding already when the path is asked for
        for start in (0.25, 0.0):
            wish = rounds.next()
            assert isinstance(wish, Wish) and wish.joints
            assert wish.joints["limb_yaw"] == pytest.approx(start + 0.1 * (1 - start))
        rounds.next(playing=None)
        assert not movement.done.done()

    asyncio.run(play())


def test_the_refusal_of_the_robot_comes_with_the_outcome(rounds: Rounds) -> None:
    async def play() -> None:
        walk = timed(1.0)
        rounds.driver.walk(walk)
        rounds.answer(rounds.next(), ok=False, error="own_body", part="left front leg")
        refusal = walk.done.result().refusal
        assert refusal and (refusal.error, refusal.part) == ("own_body", "left front leg")

    asyncio.run(play())


def test_a_walk_without_speed_only_waits_wherever_the_robot_is(rounds: Rounds) -> None:
    async def play() -> None:
        walk = Walk((0.0, 0.0, 0.0), "seconds", 1.0, asyncio.get_running_loop().create_future())
        rounds.driver.walk(walk)
        assert isinstance(rounds.next(cannot={"walk": "wrong_posture"}), Wish)
        assert not walk.done.done()

    asyncio.run(play())
