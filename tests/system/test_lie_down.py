"""Down and up on a floor with friction: the guard alone, without a walking program, and a body with weight."""

import contextlib
import itertools
from typing import Any

import numpy as np
import pytest
from tests.guard.test_program import GUARD, Page
from tests.motion.test_geometry import LEGS, ROBOT
from tests.system.driving import by_hand

from hexodus_robot.motion.geometry import into_body
from hexodus_robot.robotfile import load_robot
from hexodus_robot.settings.chimes import SITUATIONS, parse
from hexodus_robot.sim import Simulation
from hexodus_robot.sim.body import COUNT
from hexodus_robot.sim.engine import mujoco

pytestmark = pytest.mark.skipif(GUARD is None, reason="the guard is not built: tools/check cpp")
FILE = load_robot("rospider")
NAMES = list(ROBOT.joints)
SLEEP = parse(SITUATIONS["sleep"].versions[0])
STANDING = dict.fromkeys(NAMES, 0.0) | FILE.limb_pose["carry"] | FILE.pose_list.stand[-1].joints


def body(robot: Simulation) -> Any:
    """The simulated body, with what only the one with weight has."""
    return robot.hardware.body


def standing(
    pose: tuple[float, float, float], off: list[list[int]], friction: float, limb: dict[str, float] | None = None
) -> Simulation:
    """A robot whose servos hold it with its feet that many millimeters off their places: how a walk left them."""
    angles = np.array(list((STANDING | (limb or {})).values()))
    feet = LEGS.feet(angles[LEGS.joints])
    feet[:, :2] += np.array(off) / 1000
    feet[:, 2] = 0.0
    angles[LEGS.joints] = LEGS.angles(into_body(feet, np.array(pose)))
    robot = Simulation(programs={"guard"})
    world, servos = body(robot), robot.hardware.body.servos
    world.model.geom_friction[:, 0] = friction
    servos.angle[:] = angles
    world.lay()
    for i in range(len(servos)):
        servos.hold(world.now, i)
    return robot


def feet_down(robot: Simulation) -> int:
    """How many feet press on the floor."""
    force, down = np.zeros(6), set[str]()
    model, data = body(robot).model, body(robot).data
    with robot.hardware.lock:
        for i in range(data.ncon):
            mujoco.mj_contactForce(model, data, i, force)
            shapes = data.contact[i].geom
            if force[0] > 0.2 and model.geom("floor").id in shapes:
                down.add(str(model.body(model.geom_bodyid[max(shapes)]).name).partition("_")[0])
    return len(down & {leg.name for leg in ROBOT.legs})


def begin(page: Page) -> None:
    page.until(lambda: page.state.get("status") == "stopped")  # it was found standing
    assert page.ask("lie_down")["ok"]
    page.until(lambda: page.state.get("playing") == "lie_down")


def lies(page: Page) -> None:
    page.until(lambda: page.state["force"] == "limp" and page.state["status"] == "stopped")
    assert page.state["posture"] == "lying"


# As walks left them in the simulator. Dragged over the floor, two of these feet catch at a friction of 1.0 or 1.2.
WALKED = ((0.094, 0.0, 0.0), [[-30, -33], [4, 7], [-13, -32], [-4, 1], [-22, -38], [12, 1]])
LEANING = ((0.081, 0.084, 0.101), [[-8, -2], [-1, 16], [9, -14], [-12, 29], [1, -14], [9, -11]])
# A walk that was halted in the middle of a step, as when the camera or the lidar goes missing.
HALTED = ((0.094, 0.0, 0.0), [[-9, 9], [10, 20], [10, -8], [-1, -5], [1, -5], [22, 37]])
LOW = ((0.067, 0.016, -0.025), [[11, -5], [-19, 10], [28, -5], [-27, 5], [20, -11], [-10, 5]])


@pytest.mark.parametrize(
    ("left", "friction"),
    [
        (WALKED, 1.2),
        (LEANING, 1.0),
        (HALTED, 1.0),
        pytest.param(LOW, 1.2, marks=pytest.mark.slow),
        *(pytest.param(left, 0.4, marks=pytest.mark.slow) for left in (WALKED, LEANING, HALTED, LOW)),
    ],
)
def test_no_foot_catches_after_a_walk(
    left: tuple[tuple[float, float, float], list[list[int]]], friction: float
) -> None:
    with standing(*left, friction) as robot, contextlib.closing(Page(robot)) as page:
        begin(page)
        begun, least = page.state["round"], 6
        while page.state.get("playing") == "lie_down":
            page.hear()
            if body(robot).place()[0][2] > 0.03:
                least = min(least, feet_down(robot))
        assert (page.state["round"] - begun) / 30 < 6.5  # seconds of the guard
        lies(page)
        assert page.state["last_stop"]["reason"] == "restarted", page.state["last_stop"]
        assert least >= 3


def test_a_stop_holds_a_foot_in_the_air_and_the_next_lie_down_puts_it_down() -> None:
    with standing(*WALKED, 1.2) as robot, contextlib.closing(Page(robot)) as page:
        begin(page)
        page.until(lambda: feet_down(robot) == 5 and page.state["now"])
        assert page.ask("stop")["ok"]
        page.until(lambda: page.state["status"] == "stopped")
        page.rest(0.3)
        held = robot.hardware.body.servos.angle.copy()
        page.rest(1)
        assert np.abs(robot.hardware.body.servos.angle - held).max() < 0.01
        begin(page)
        lies(page)


@pytest.mark.parametrize("way", ["stand", "lie_down"])
def test_stopped_halfway_up_it_comes_down_without_rising_first(way: str) -> None:
    with Simulation(programs={"guard"}) as robot, contextlib.closing(Page(robot)) as page:

        def height() -> float:
            return float(body(robot).place()[0][2])

        if way == "stand":
            page.until(lambda: page.state)
            page.lease = page.ask("take")["lease"]
            assert page.ask("arm")["ok"]
            assert page.ask("stand")["ok"]
            page.until(lambda: height() > 0.05)
        else:
            page.stand_up()
            assert page.ask("lie_down")["ok"]
            page.until(lambda: height() < 0.06)
        page.lease = ""
        assert page.ask("stop")["ok"]
        page.until(lambda: page.state["status"] == "stopped")
        page.rest(0.5)
        begun = highest = height()
        assert 0.04 < begun < 0.07, begun
        begin(page)  # while the stop still stands
        while page.state["force"] != "limp":
            page.hear()
            highest = max(highest, height())
        assert highest < begun + 0.003
        lies(page)


def test_heat_lies_it_down_on_five_legs_and_the_motor_that_is_off_stays_off() -> None:
    with standing(*WALKED, 1.0) as robot, contextlib.closing(Page(robot)) as page:
        page.until(lambda: page.state.get("status") == "stopped")
        page.rest(1)
        code = page.ask("motors_off", joints=["lf_lower"], seen=page.round)["code"]
        assert page.ask("motors_off", joints=["lf_lower"], code=code, seen=page.round)["ok"]
        robot.hardware.body.servos.temperature[NAMES.index("rm_upper")] = 82
        page.until(lambda: page.state.get("playing") == "lie_down")
        while page.state.get("playing") == "lie_down":
            page.hear()
            assert not robot.hardware.body.servos.on[NAMES.index("lf_lower")]
        page.until(lambda: page.state["force"] == "limp" and page.state["status"] == "stopped")
        # The limp knee swings to where its metal ends it, farther than counts as lying. The others are in place.
        at = dict(zip(NAMES, robot.hardware.body.servos.angle, strict=True))
        assert at["lf_lower"] == pytest.approx(-1.6, abs=0.05)
        for leg in ROBOT.legs:
            assert at[leg.joints[1]] == pytest.approx(1.821, abs=0.35), leg.name
            assert leg.name == "lf" or at[leg.joints[2]] == pytest.approx(-1.190, abs=0.35), leg.name


def test_standing_up_lifts_a_limb_that_sank() -> None:
    sunk = {"limb_shoulder": 0.3, "limb_elbow": -1.1}
    robot = Simulation(programs={"guard"})
    servos = robot.hardware.body.servos
    for name, angle in sunk.items():
        servos.angle[NAMES.index(name)] = servos.wanted[NAMES.index(name)] = angle
    body(robot).lay()
    with robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        page.rest(0.2)
        rests = FILE.limb_pose["carry"]
        for name in sunk:
            assert abs(robot.hardware.angle(name) - rests[name]) < 0.05, name


def test_standing_up_brings_joints_inside_their_limits() -> None:
    """As a robot was found that somebody had carried: the arm at 103 degrees, limit then 86; a leg 0.1 beyond."""
    found = {"limb_shoulder": 1.95, "lf_upper": 2.13}
    robot = Simulation(physics=False, programs={"guard"})  # with weight the limp arm sinks
    servos = robot.hardware.body.servos
    for name, angle in found.items():
        servos.angle[NAMES.index(name)] = servos.wanted[NAMES.index(name)] = angle
    with robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()  # the simulator also judges the speed of every step
        page.rest(0.2)
        for name in found:
            low, high = next(joint.limits for joint in FILE.joint if joint.name == name)
            assert low < robot.hardware.angle(name) < high, name


def test_from_anywhere_it_folds_first_and_stands_up_without_a_hand() -> None:
    """Limp on the floor, legs drawn in askew, the arm thrown forward: before, it had to be laid out by hand."""
    found = {"limb_yaw": 0.7, "limb_shoulder": 0.9, "limb_elbow": 1.2, "limb_wrist": 0.4}
    found |= {"lf_upper": 1.3, "lf_lower": -0.4, "rm_hip": 0.5, "rr_upper": 1.2, "lr_lower": -0.5}
    with Simulation(programs={"guard"}) as robot, contextlib.closing(Page(robot)) as page:
        page.until(lambda: page.state.get("force") == "limp")
        by_hand(robot, found)
        page.until(lambda: page.state["posture"] == "other")
        assert "stand" not in page.state["cannot"]
        page.lease = page.ask("take")["lease"]
        assert page.ask("arm")["ok"]
        begun = page.state["round"]
        assert page.ask("stand")["ok"]
        played, highest = list[str](), 0.0
        while page.state["posture"] != "standing" or page.state["status"] != "ready":
            page.until(lambda seen=page.round: page.round > seen)
            now = page.state.get("playing")
            if now and (not played or played[-1] != now):
                played.append(now)
            if now == "lie_down":
                highest = max(highest, abs(page.state["tilt"][0]), abs(page.state["tilt"][1]))
            assert page.state["status"] in ("ready", "moving"), page.state.get("last_stop")
        assert played == ["lie_down", "stand"]
        assert highest < 0.35  # radians: it does not topple
        print("seconds of the guard:", (page.state["round"] - begun) / 30, "tilt:", highest)
        for name, angle in (STANDING | FILE.pose_list.stand[0].joints | FILE.pose_list.stand[-1].joints).items():
            assert abs(robot.hardware.angle(name) - angle) < 0.1, name


@pytest.mark.slow
@pytest.mark.parametrize(
    "found",
    [
        {"limb_yaw": 0.7, "limb_shoulder": 1.2, "limb_elbow": 1.2, "limb_wrist": 0.4, "limb_roll": -0.9},  # behind it
        {"limb_yaw": -0.8, "limb_shoulder": 1.5, "limb_elbow": -1.0, "limb_wrist": 0.9, "limb_roll": 1.2},
        {"limb_yaw": 0.3, "limb_shoulder": -1.2, "limb_elbow": -1.0, "limb_wrist": -0.5},  # before it
        {"limb_shoulder": -1.4, "limb_elbow": -1.8, "limb_wrist": -1.4},  # before it, folded onto its hand
        {"limb_yaw": 1.6, "limb_shoulder": -1.6, "limb_elbow": 0.9, "limb_wrist": 0.5},  # beside it, stretched out
    ],
)
def test_an_arm_that_lies_on_the_floor_is_lifted_before_it_folds(found: dict[str, float]) -> None:
    """Folded at once, the gripper was pushed into the floor and the robot stopped: joint_blocked."""
    with Simulation(programs={"guard"}) as robot, contextlib.closing(Page(robot)) as page:
        page.until(lambda: page.state.get("force") == "limp")
        by_hand(robot, found)
        since = page.state["now"]
        page.until(lambda: page.state["now"] > since + 2)  # it sinks
        page.lease = page.ask("take")["lease"]
        assert page.ask("arm")["ok"]
        assert page.ask("stand")["ok"]
        while page.state["posture"] != "standing" or page.state["status"] != "ready":
            page.until(lambda seen=page.round: page.round > seen)
            assert page.state["status"] in ("ready", "moving"), page.state.get("last_stop")
        assert abs(robot.hardware.angle("limb_elbow") - STANDING["limb_elbow"]) < 0.1


def test_left_alone_it_plays_its_chime_and_lies_down() -> None:
    robot = Simulation(physics=False, programs={"guard"}, owner="lie_down_after = 10")
    with robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        sounds = robot.hardware.board.sounds
        assert sounds == []  # what a page asks is silent
        lease, page.lease = page.lease, ""
        assert page.ask("release", lease=lease)["ok"]
        begun = page.state["round"]
        page.until(lambda: page.state.get("playing") == "lie_down")
        assert 11.5 < (page.state["round"] - begun) / 30 < 13  # seconds of the guard
        assert [(s.pitch, s.on) for s in sounds] == [(pitch, on) for _, pitch, on in SLEEP]
        assert all(s.times == 1 and s.off > 0 for s in sounds)  # none goes on for ever
        starts = [s.time for s in sounds]
        for note, following in itertools.pairwise(sounds):
            assert note.time + note.on < following.time + 0.01, "the board cuts a tone off when the next one comes"
        assert np.diff(starts) == pytest.approx(np.diff([at for at, _, _ in SLEEP]), abs=0.05)
        page.until(lambda: page.state["force"] == "limp")
        assert len(sounds) == len(SLEEP)


def test_an_arm_servo_that_rests_short_of_its_target_stays_cool() -> None:
    robot = Simulation(programs={"guard", "motion"})
    servos, i = robot.hardware.body.servos, NAMES.index("limb_yaw")
    servos.short[i], servos.strained[i] = 3 * COUNT, True
    with robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        page.until(lambda: abs(robot.hardware.angle("limb_yaw") - 0.3) < 4 * COUNT, joints={"limb_yaw": 0.3})
        page.rest(2)
        begin, place = servos.temperature[i], robot.hardware.angle("limb_yaw")
        page.rest(20)  # it warmed by 6 degrees in this time
        assert servos.temperature[i] < begin + 1
        assert abs(robot.hardware.angle("limb_yaw") - place) < COUNT


@pytest.mark.parametrize("gap", [0.05, 0.3, 1.0])
@pytest.mark.parametrize("walks", [False, True])
def test_a_short_loss_of_power_leaves_it_limp_and_ready_to_stand_up_again(gap: float, walks: bool) -> None:
    """The servos lose their supply, computer and board do not. No joint may snap back to where it stood."""
    with Simulation(programs={"guard", "motion"}) as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        if walks:
            page.walk(1.3)
        robot.hardware.fault("supply-off")
        page.rest(gap)
        robot.hardware.clear("supply-off")
        page.lease = ""
        page.rest(3)
        assert not robot.hardware.board.judge.violations
        assert (page.state["status"], page.state["force"], page.state["posture"]) == ("watching", "limp", "lying")
        page.stand_up()
