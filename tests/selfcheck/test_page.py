"""The self-check as the page asks for it, on the simulated robot."""

import asyncio
import math
import os
import signal
import tomllib
from functools import partial
from pathlib import Path

import httpx
import pytest
from tests.system.driving import Live, by_hand

import patience
from hexodus.wire.connection import Connection
from hexodus.wire.messages.guard import WebHello
from hexodus_robot import settings
from hexodus_robot.selfcheck import Check
from hexodus_robot.selfcheck import check as check_module
from hexodus_robot.sim import Simulation
from hexodus_robot.sim.board import Sub
from hexodus_robot.sim.body import COUNT, TOOTH
from patience import HANG

until = partial(patience.until, every=0.1)  # most ask the web program, for minutes of the robot


def asked(page: Live) -> dict[str, object]:
    return page.http.get("self-check").raise_for_status().json()


def words(page: Live) -> dict[str, str]:
    return {servo["joint"]: servo["result"] for servo in asked(page)["servos"]}  # type: ignore[attr-defined, index]


def test_a_page_starts_it_watches_it_and_ends_it() -> None:
    with Simulation(physics=False) as robot, Live(robot) as page:
        nothing = asked(page)
        assert nothing["running"] is False
        assert set(words(page).values()) == {"not_checked"}
        assert list(words(page)) == [joint.name for joint in robot.robot.joint]
        page.do("take")
        until(lambda: page.state.get("holder"))
        assert page.http.post("self-check").json()["error"]["code"] == "held_by_other"
        page.do("release")
        until(lambda: not page.state.get("holder"))
        page.http.post("self-check").raise_for_status()
        assert page.http.post("self-check").json()["error"]["code"] == "busy"
        until(lambda: asked(page)["doing"] == "Raising the arm")
        assert page.state["holder"]["name"] == "Self-check"
        page.http.post("self-check/end").raise_for_status()
        until(lambda: not asked(page)["running"])
        assert asked(page)["ended"] == "You ended the check."
        assert len(asked(page)["servos"]) == 24  # type: ignore[arg-type]
        page.becomes(force="limp", posture="lying")
        assert (robot.folder / "var/web/self-check.json").exists()


def test_each_servo_says_from_the_start_how_it_goes_on() -> None:
    with Simulation(physics=False) as robot, Live(robot) as page:
        page.http.post("self-check").raise_for_status()
        everything = [joint.name for joint in robot.robot.joint]
        left = [float(asked(page)["left"])]  # type: ignore[arg-type]
        until(lambda: asked(page)["doing"] == "Raising the arm")
        assert "good" not in words(page).values()  # what the last check found is gone
        until(lambda: asked(page)["doing"] == "Base turn")
        assert words(page) == dict.fromkeys(everything, "not_checked") | {"limb_yaw": "in_progress"}
        robot.hardware.fault("joint-blocked", "limb_wrist")
        left.append(float(asked(page)["left"]))  # type: ignore[arg-type]
        until(lambda: asked(page)["doing"] == "Shoulder")
        assert words(page)["limb_yaw"] == "good"
        until(lambda: words(page)["limb_wrist"] == "attention")  # at once, not at the end
        until(lambda: asked(page)["doing"] == "Wrist turn")
        left.append(float(asked(page)["left"]))  # type: ignore[arg-type]
        assert left == sorted(left, reverse=True)
        assert left[0] > left[-1]  # within a part, too
        robot.hardware.clear("joint-blocked", "limb_wrist")
        until(lambda: asked(page)["doing"] == "Left front leg", lambda: {**asked(page), "servos": attention(page)})
        now = words(page)
        assert {name for name, word in now.items() if word == "in_progress"} == {"lf_hip", "lf_upper", "lf_lower"}
        assert asked(page)["running"]
        page.http.post("self-check/end").raise_for_status()
        until(lambda: not asked(page)["running"])
        assert "in_progress" not in words(page).values()
        assert words(page)["limb_wrist"] == "attention"
        assert words(page)["rr_hip"] == "not_checked"


def test_a_page_in_control_gives_it_back_and_starts_at_once() -> None:
    with Simulation(physics=False) as robot, Live(robot) as page:
        page.do("take")
        page.do("arm")
        until(lambda: page.state.get("holder"))
        page.do("release")  # as the page does it: the next request comes before the next state
        page.http.post("self-check").raise_for_status()
        until(lambda: page.state.get("holder", {}).get("name") == "Self-check")


def test_it_pauses_between_two_movements_while_no_page_looks_and_goes_on_when_one_does() -> None:
    """A glance at another tab: the arm stays where it is, control stays, and nothing is lost."""
    with Simulation(physics=False) as robot, Live(robot) as page:
        page.http.post("self-check").raise_for_status()
        until(lambda: asked(page)["doing"] == "Base turn")
        targets: list[tuple[float, list[float]]] = []

        def holds_still() -> bool:  # for longer than a joint rests between two movements
            now = page.state["now"]
            if not targets or targets[-1][1] != page.state["commanded"]:
                targets.append((now, page.state["commanded"]))
            return bool(now - targets[-1][0] > 3)

        until(holds_still)
        assert page.state["holder"]["name"] == "Self-check"
        assert page.state["force"] == "holding"
        assert asked(page)["doing"] == "Paused until this tab is in front again"
        until(lambda: asked(page)["doing"] == "Shoulder")  # it goes on where it was
        assert words(page)["limb_yaw"] == "good"
        page.http.post("self-check/end").raise_for_status()
        until(lambda: not asked(page)["running"])


def test_it_ends_when_no_page_looks_for_long(monkeypatch: pytest.MonkeyPatch) -> None:
    said: list[str] = []

    async def alone() -> None:
        hello = WebHello(t="hello", v=1, kind="program", name="Self-check")
        guard = await Connection.open(Path(robot.run) / "guard/web.sock", hello)
        check = Check(guard, robot.robot, settings.description(robot.joined), watched=lambda: False)
        await check.run()
        await guard.close()
        said.append(check.ended)

    monkeypatch.setattr(check_module, "PATIENCE", 2.0)
    with Simulation(physics=False, programs={"guard", "motion"}) as robot:
        asyncio.run(alone())
        state = robot.witness.state
        assert said == ["Check servos was not in front for 1 min, so the check ended."]
        assert (state["posture"], state["force"], state.get("holder")) == ("lying", "limp", None)


def test_it_ends_when_the_safety_program_hangs() -> None:
    with Simulation(physics=False) as robot, Live(robot) as page:
        page.http.post("self-check").raise_for_status()
        until(lambda: asked(page)["doing"] == "Base turn")
        pid = robot.programs["guard"].pid
        assert pid
        os.kill(pid, signal.SIGSTOP)
        try:
            until(lambda: not asked(page)["running"])
        finally:
            os.kill(pid, signal.SIGCONT)
        assert "The safety program stopped answering" in str(asked(page)["ended"])


def test_somebody_presses_stop() -> None:
    with Simulation(physics=False) as robot, Live(robot) as page:
        page.http.post("self-check").raise_for_status()
        until(lambda: asked(page)["doing"] == "Base turn")
        page.http.post("stop").raise_for_status()
        until(lambda: not asked(page)["running"])
        assert "Somebody stopped the robot" in str(asked(page)["ended"])
        until(lambda: page.state["status"] == "stopped")
        assert page.http.post("self-check").json()["error"]["code"] == "stopped"


def attention(page: Live) -> list[str]:
    return [servo["joint"] for servo in asked(page)["servos"] if servo["result"] == "attention"]  # type: ignore[attr-defined, index]


def test_a_limp_arm_that_moved_since_it_was_last_driven_is_healthy() -> None:
    """It sinks when the robot lies down, or somebody turns it. What it was told before that is no order any more."""
    with Simulation(physics=False) as robot, Live(robot) as page:
        page.stand_up()
        page.lie_down()
        by_hand(robot, {"limb_yaw": 0.6, "limb_shoulder": 1.0, "limb_wrist": -1.72 - 3 * COUNT})
        page.http.post("self-check").raise_for_status()
        until(lambda: asked(page)["doing"] not in ("Getting ready", "Folding legs and arm", "Raising the arm"))
        assert (asked(page)["doing"], attention(page)) == ("Base turn", [])


def test_from_any_posture_it_folds_legs_and_arm_by_itself() -> None:
    """Nobody shall need to touch the robot: neither for legs that lie anywhere nor for a joint beyond its range."""
    with Simulation(physics=False) as robot, Live(robot) as page:
        by_hand(robot, {"limb_shoulder": -2.05, "lf_upper": 0.3, "rr_hip": 0.5})
        page.becomes(posture="other")
        page.http.post("self-check").raise_for_status()
        until(lambda: asked(page)["doing"] == "Folding legs and arm", lambda: asked(page))
        until(lambda: asked(page)["doing"] == "Base turn", lambda: asked(page))
        assert page.state["posture"] == "lying"
        assert page.state["holder"]["name"] == "Self-check"
        assert attention(page) == []
        page.http.post("self-check/end").raise_for_status()
        until(lambda: not asked(page)["running"])
        assert asked(page)["ended"] == "You ended the check."


def test_a_robot_that_stands_lies_down_first() -> None:
    with Simulation(physics=False) as robot, Live(robot) as page:
        page.stand_up()
        page.do("release")
        page.http.post("self-check").raise_for_status()
        until(lambda: asked(page)["doing"] == "Lying down", lambda: asked(page))
        until(lambda: asked(page)["doing"] == "Base turn", lambda: asked(page))
        assert page.state["posture"] == "lying"
        page.http.post("self-check/end").raise_for_status()
        until(lambda: not asked(page)["running"])
        assert asked(page)["ended"] == "You ended the check."


def test_it_can_be_ended_and_stopped_while_it_folds() -> None:
    with Simulation(physics=False) as robot, Live(robot) as page:
        for how, ended in (("self-check/end", "You ended the check."), ("stop", "Somebody stopped the robot")):
            by_hand(robot, {"lf_upper": 0.3, "rr_hip": 0.5})
            page.becomes(posture="other")
            page.http.post("self-check").raise_for_status()
            until(lambda: page.state.get("playing") in ("lie_down", "rest_limb"))
            page.http.post(how).raise_for_status()
            until(lambda: not asked(page)["running"])
            assert ended in str(asked(page)["ended"])


def test_a_joint_that_is_held_on_its_end_stop_is_named_and_the_check_goes_on() -> None:
    with Simulation(physics=False) as robot, Live(robot) as page:
        by_hand(robot, {"limb_wrist": -1.72 - 3 * COUNT})
        robot.hardware.fault("joint-blocked", "limb_wrist")
        page.http.post("self-check").raise_for_status()
        until(lambda: asked(page)["doing"] == "Standing up" or not asked(page)["running"])
        assert asked(page)["running"], asked(page)["ended"]
        assert attention(page) == ["limb_wrist"]


def test_a_stop_while_it_lies_down_at_the_end_ends_it_and_is_told() -> None:
    with Simulation(physics=False) as robot, Live(robot) as page:
        page.http.post("self-check").raise_for_status()
        until(lambda: asked(page)["doing"] == "Base turn")
        page.http.post("self-check/end").raise_for_status()
        until(lambda: asked(page)["running"] and page.state["status"] == "lying_down")
        page.http.post("stop").raise_for_status()
        page.becomes(status="stopped")
        until(lambda: not asked(page)["running"])
        ended = str(asked(page)["ended"])
        assert "You ended the check." in ended
        assert "stopped while it lay down" in ended


def test_a_servo_that_does_not_tell_its_limits_is_waited_for_and_control_is_kept() -> None:
    robot = Simulation(physics=False)
    board, knee = robot.hardware.board, robot.hardware.body.servos.number[robot.hardware.check("servo-hot", "lf_lower")]
    reply = board._reply  # pyright: ignore[reportPrivateUsage]

    def quiet(t: float, sub: Sub, number: int, lost: bool) -> None:
        reply(t, sub, number, lost or (sub == Sub.ANGLE_LIMITS and number == knee))

    board._reply = quiet  # type: ignore[method-assign]
    with robot, Live(robot) as page:
        page.http.post("self-check").raise_for_status()
        until(lambda: asked(page)["doing"] == "Base turn" or not asked(page)["running"])
        assert asked(page)["running"], asked(page)["ended"]


@pytest.mark.slow
def test_the_whole_check_sets_knees_right_by_itself(tmp_path: Path) -> None:
    """In one piece, as the page starts it: every joint, the floor, what is stored, and nothing else said."""
    off = {"lm_lower": TOOTH, "rf_lower": -math.radians(7)}
    robot = Simulation(folder=tmp_path, programs={"guard", "motion", "web"})
    before = {name: robot.joined.joint[name].zero for name in off}
    for name, by in off.items():
        robot.hardware.body.servos.mount(robot.hardware.check("horn-off", name), by)
    with robot, Live(robot) as page:
        page.http.post("self-check").raise_for_status()
        while asked(page)["running"]:
            left = asked(page)["left"]
            until(lambda left=left: asked(page)["left"] != left or not asked(page)["running"])  # type: ignore[misc]
        now = asked(page)
        assert now.get("ended") is None
        assert set(words(page).values()) == {"good"}
        assert robot.witness.state.get("last_stop") is None
        notes: list[str] = now["notes"]  # type: ignore[assignment]
        assert "Set by itself: Left middle knee, -14 degrees; Right front knee, 7 degrees." in notes
        assert not [note for note in notes if "floor" in note]
        assert not robot.hardware.board.judge.violations
    after = tomllib.loads((tmp_path / "var/web/calibration.toml").read_text())["joint"]
    for name, by in off.items():
        assert after[name]["zero"] - before[name] == pytest.approx(-by, abs=math.radians(0.7))


def test_programs_and_assistants_cannot_start_it() -> None:
    with Simulation(physics=False) as robot:
        for key in (robot.key, robot.assistant_key):
            answer = httpx.post(
                f"{robot.address}/api/v1/self-check", headers={"Authorization": f"Bearer {key}"}, timeout=HANG
            )
            assert answer.status_code in (401, 403)


LEANING = {"limb_yaw": 0.7, "limb_shoulder": 1.2, "limb_elbow": 1.2, "limb_wrist": 0.4, "limb_roll": -0.9}
ASIDE = {"limb_yaw": -0.8, "limb_shoulder": 1.5, "limb_elbow": -1.0, "limb_wrist": 0.9, "limb_roll": 1.2}


@pytest.mark.slow
def test_a_healthy_robot_is_called_healthy_every_time() -> None:
    """The arm alone, all of it, a Stop in the middle; after walks, and with the limp arm moved by hand."""

    def results(page: Live, joints: list[str]) -> set[str]:
        servos: list[dict[str, str]] = asked(page)["servos"]  # type: ignore[assignment]
        return {servo["result"] for servo in servos if servo["joint"] in joints}

    def check(page: Live, end: str = "", stop: str = "") -> object:
        page.http.post("self-check").raise_for_status()
        wanted, now = end or stop, asked(page)
        while now["running"]:
            if wanted and now["doing"] == wanted:
                page.http.post("self-check/end" if end else "stop").raise_for_status()
                wanted = ""
            seen = now["doing"], now["left"]  # both: a step may begin and end while the time left stays the same
            until(lambda seen=seen: (asked(page)["doing"], asked(page)["left"]) != seen or not asked(page)["running"])
            now = asked(page)
        assert not wanted, now.get("ended")
        print(end, stop, asked(page).get("ended"), attention(page), flush=True)
        assert attention(page) == []
        assert asked(page)["notes"] == []
        if not stop:
            page.becomes(force="limp", posture="lying")
            until(lambda: not page.state.get("holder"))
        return asked(page).get("ended")

    def up_and_down(page: Live) -> None:
        page.stand_up()
        page.walk()
        page.lie_down()
        until(lambda: not page.state.get("holder"))

    def clear(page: Live) -> None:
        page.becomes(status="stopped")
        page.do("clear_stop")
        page.lie_down()
        until(lambda: not page.state.get("holder"))

    with Simulation(programs={"guard", "motion", "web"}) as robot, Live(robot) as page:
        everything = [joint.name for joint in robot.robot.joint]
        arm = [joint.name for joint in robot.robot.joint if joint.direct]
        up_and_down(page)
        by_hand(robot, LEANING)
        assert check(page, end="Standing up") == "You ended the check."
        assert results(page, arm) == {"good"}
        assert check(page) is None
        assert results(page, everything) == {"good"}
        up_and_down(page)
        by_hand(robot, LEANING)
        for stop in ("Elbow", "Standing up", "Left middle leg"):
            assert "topped" in str(check(page, stop=stop))
            clear(page)
        by_hand(robot, ASIDE)
        assert check(page) is None
        assert results(page, everything) == {"good"}
