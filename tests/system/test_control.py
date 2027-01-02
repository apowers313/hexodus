"""Lost connections and control: everything runs through the real programs, on the simulated board."""

import contextlib
import hashlib
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from tests.system.driving import WALK, Cable, Joints, Live, Ros, Talk, WallClock, until, walker, watched

from hexodus import ControlLost, Robot, RobotError
from hexodus.wire import clock
from hexodus_robot import paths
from hexodus_robot.settings.chimes import SITUATIONS, parse
from hexodus_robot.sim import Simulation
from hexodus_robot.sim.world import World
from patience import ROUND, meanwhile, pause


def _built() -> bool:
    try:
        return paths.guard_program().is_file()
    except FileNotFoundError:
        return False


pytestmark = pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")
slow = pytest.mark.slow

ASSISTANT = "assistant-key-of-the-tests"
# Seconds of the guard, which are rounds of it: the computer of a test may be late (CONTRIBUTING.md).
WISH = 0.5  # after the last wish the ending begins (Q1)
ENDING = 0.9 + 0.15  # its longest time, and the servos behind it
HALT = 0.3  # in which everything but a step comes to rest: a joint slows down, the servos follow
ALONE = 10 + 2  # without anybody, as the owner of this robot has it, and of sound
SILENT = 0.25 + 0.1  # the board counts as silent, and everybody has heard it
ALL = {"guard", "motion", "web"}


@contextlib.contextmanager
def _robot(*more: str, physics: bool = False, before: Callable[[Simulation], object] = id) -> Generator[Any]:
    robot = Simulation(physics=physics, programs=ALL | set(more), owner="lie_down_after = 10")
    (robot.folder / "etc/secrets/web/assistant-key").write_text(hashlib.sha256(ASSISTANT.encode()).hexdigest() + "\n")
    before(robot)
    with robot, watched(robot) as joints:
        _whole(robot)
        yield robot, joints


def _state(robot: Simulation) -> dict[str, Any]:
    return robot.witness.state


def _warnings(robot: Simulation) -> set[str]:
    return {warning["code"] for warning in _state(robot).get("warnings", [])}


def _whole(robot: Simulation) -> None:
    until(lambda: _state(robot)["status"] != "not_known" and "motion_missing" not in _warnings(robot))


def _bring(page: Talk, doing: str) -> None:
    """From lying into the middle of what is asked."""
    if doing == "lying":
        return
    page.get_ready()
    page.do("stand")
    if doing == "standing up":
        page.becomes(playing="stand")
        pause(page, 1.5)
        return
    page.becomes(status="ready", posture="standing")
    pause(page, 0.3)  # the servos are a little behind
    match doing:
        case "walking":
            page.walk(0.7)
        case "lying down":
            page.do("lie_down")
            page.becomes(playing="lie_down")
            pause(page, 0.7)
        case "stopped":
            page.do("stop", reason="page_stop")
            page.becomes(status="stopped")
        case "limb" | "gripper":
            name = {"limb": "limb_yaw", "gripper": "gripper"}[doing]
            page.wish = {"joints": {name: 0.5}, "within": 0.5}
            page.becomes(status="moving")
            page.becomes(status="ready")
            page.wish = {"joints": {name: -0.5}, "within": 0.5}
            page.becomes(status="moving")
            pause(page, 0.15)
        case _:
            pass


def _down(robot: Simulation, page: Talk) -> None:
    """Back to lying, limp and not stopped, whatever happened."""
    _whole(robot)
    until(lambda: _state(robot)["status"] not in ("moving", "settling"))
    if _state(robot)["status"] == "stopped":
        until(lambda: page.state["status"] == "stopped")
        page.do("clear_stop")
    if _state(robot)["status"] != "lying_down":
        page.lie_down()
    until(lambda: _state(robot)["force"] == "limp" and _state(robot)["status"] == "watching")


# ---------------------------------------------------------------- a client that disappears (Q1)


def test_a_killed_client_leaves_a_robot_at_rest() -> None:
    with _robot() as (robot, joints), walker(robot) as process:
        pause(robot.witness, 0.5)
        assert _state(robot)["status"] == "moving"
        gone = joints.round()
        process.kill()
        until(lambda: "holder" not in _state(robot))
        assert joints.rest(joints.told("control_ended", gone)) < ENDING
        assert _state(robot)["status"] == "watching"
        assert _state(robot)["last_end"]["reason"] == "closed"


@pytest.mark.parametrize("to_the_floor", [False, pytest.param(True, marks=slow)])
def test_a_network_that_falls_silent(to_the_floor: bool) -> None:
    with _robot() as (robot, joints):
        cable = Cable(robot.port)
        with contextlib.closing(cable), Live(robot, "Laptop", port=cable.port) as page:
            page.stand_up()
            page.walk(0.5)
            cable.whole.clear()
            gone, begun = clock.now(), joints.round()
            assert joints.rest(begun) < WISH + 0.1 + ENDING
            ended = joints.told("control_ended", begun)  # some seconds after its last message, for a page
            assert (ended - begun) * ROUND > 2
            until(lambda: "last_end" in _state(robot))  # the event can arrive before the state that tells the same
            assert _state(robot)["last_end"]["reason"] == "silent"
            if to_the_floor:
                until(lambda: _state(robot)["status"] == "lying_down")
                assert clock.now() - gone > 10
                until(lambda: _state(robot)["force"] == "limp")
            # All its wishes come at once. They move nothing, and it learns what happened.
            cable.whole.set()
            until(lambda: page.happened("control_ended") or page.closed)
            joints.stay(0.7)
            assert "holder" not in _state(robot)


@slow
def test_a_program_learns_why_it_lost_control_while_it_stood_up() -> None:
    """The web program is held up for longer than a wish counts, as on a computer that is far too busy."""
    with _robot() as (robot, joints), Robot(robot.address, robot.key) as client:
        web = robot.programs["web"].pid
        for _ in range(4):
            with client.control("test") as control:
                control.arm()

                def freeze() -> None:
                    until(lambda: _state(robot).get("playing") == "stand")
                    pause(robot.witness, 0.5)
                    os.kill(web, signal.SIGSTOP)
                    pause(robot.witness, 0.8)
                    os.kill(web, signal.SIGCONT)

                with meanwhile(freeze), pytest.raises(ControlLost) as lost:
                    control.stand()
                assert lost.value.reason == "silent"
            joints.stay(0.5)
            with client.control("test") as control:
                control.lie_down()


@slow
@pytest.mark.parametrize("name", ["guard", "motion", "web"])
def test_a_program_that_hangs_for_a_moment_in_mid_walk(name: str) -> None:
    with _robot() as (robot, joints), Live(robot) as page:
        page.stand_up()
        page.walk()
        pid = robot.programs[name].pid
        assert pid
        begun, frozen = joints.round(), joints.body_time()
        os.kill(pid, signal.SIGSTOP)
        until(lambda: joints.body_time() - frozen > 1)  # the guard itself may be the one that counts no rounds
        os.kill(pid, signal.SIGCONT)
        until(lambda: _state(robot)["status"] in ("watching", "stopped"))
        assert joints.rest(begun) < 1 + ENDING  # of the guard: while it hangs itself, no round begins
        page.wish = {}
        joints.stay(1)
        if name != "motion":  # a page keeps control, and only a new order moves the robot again
            assert _state(robot)["holder"]["client"] == page.number
            page.do("arm")
            page.walk(0.3)
        else:
            assert _state(robot)["last_end"]["reason"] == "stopped"
            assert _state(robot)["last_stop"]["reason"] == "walking_silent"
        assert robot.programs[name].pid == pid


# ---------------------------------------------------------------- the cable of the board (Q8)


@pytest.mark.parametrize(
    "doing", ["standing", *(pytest.param(d, marks=slow) for d in ("standing up", "walking", "lying down", "stopped"))]
)
def test_the_cable_of_the_board_is_pulled_and_put_back(doing: str) -> None:
    with _robot() as (robot, joints), Live(robot) as page:
        _bring(page, doing)
        starts = {name: program.starts for name, program in robot.programs.items()}
        robot.hardware.plug(False)
        pulled = joints.body_time()
        until(lambda: page.state["status"] == "not_known")
        assert joints.rest_without_guard(pulled, still=0.2) < 0.2
        assert "board_silent" in {warning["code"] for warning in page.state["warnings"]}
        assert "holder" not in page.state
        assert page.ask("take")["error"] == "board_not_known"
        robot.hardware.plug(True)
        until(lambda: page.state["status"] == "stopped")
        joints.stay(1)
        assert page.state["last_stop"]["reason"] == ("page_stop" if doing == "stopped" else "board_silent")
        assert starts == {name: program.starts for name, program in robot.programs.items()}
        if doing != "standing":  # that takes too long for every change
            _down(robot, page)


# ---------------------------------------------------------------- the wall clock


def test_the_wall_clock_jumps(tmp_path: Path) -> None:
    walls: list[WallClock] = []
    with _robot(before=lambda robot: walls.append(WallClock(robot, tmp_path))) as (robot, _), Live(robot) as page:
        page.stand_up()
        page.walk(0)
        for years in (10, -10, 0):
            walls[0].jump(years)
            jumped = clock.now()
            before, shift = time.time(), years * 365 * 86400
            shown = subprocess.run(
                [sys.executable, "-Sc", "import time; print(time.time())"], env=robot.env, capture_output=True
            )
            assert before < float(shown.stdout) - shift < time.time()
            pause(page, 0.4)
            answer = page.http.get("stops")
            assert answer.status_code == 200, (years, answer.text)  # still signed in
            assert page.state["status"] == "moving", years
            until(lambda since=jumped: min(page.state["taken"]) > since)
            assert max(page.state["taken"]) <= page.state["now"] <= clock.now()
        assert not page.happened("control_ended")
        page.wish = {}


# ---------------------------------------------------------------- several clients (Q11)


@slow
def test_many_take_control_at_the_same_moment() -> None:
    with _robot() as (robot, _), contextlib.ExitStack() as open_:
        clients: list[Talk] = [open_.enter_context(Live(robot, name)) for name in ("Desktop", "Laptop")]
        clients += [open_.enter_context(Live(robot, name, key=robot.key)) for name in ("one", "two")]
        clients.append(open_.enter_context(Ros(robot)))
        for _ in range(30):
            answers: dict[int, dict[str, Any]] = {}
            together = threading.Barrier(len(clients))

            def take(i: int, together: threading.Barrier = together, answers: Any = answers) -> None:
                together.wait()
                answers[i] = clients[i].ask("take")

            threads = [threading.Thread(target=take, args=(i,)) for i in range(len(clients))]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            (winner,) = [i for i, answer in answers.items() if answer["ok"]]
            number = clients[winner].number
            for i, answer in answers.items():
                assert i == winner or (answer["error"], answer["holder"]["client"]) == ("held_by_other", number)
            until(lambda n=number: all(c.state.get("holder", {}).get("client") == n for c in clients))
            clients[winner].do("release")
            clients[winner].lease = ""
            until(lambda: all("holder" not in c.state for c in clients))


@slow
def test_commands_of_two_clients_never_mix_and_a_page_takes_over() -> None:
    with (
        _robot() as (robot, joints),
        Live(robot, "Laptop") as page,
        Live(robot, "Desktop") as other,
        Live(robot, "program", key=robot.key) as program,
    ):
        old = other.do("take")["lease"]
        other.do("release")
        other.lease = ""
        page.stand_up()
        page.walk(0)
        wrong: list[Any] = []
        for i in range(1170):  # more than 10,000 messages in all, nine in each round
            for client in (other, program, other) * 3:
                client.tell("wish", lease=old, velocity=[-0.1, 0.0, 0.0])
            velocity = page.state.get("wish", {}).get("velocity")
            if velocity != WALK["velocity"]:
                wrong.append((i, page.state["status"], velocity))
            pause(page, ROUND)
        assert not wrong
        assert page.lease
        assert program.ask("take", from_other=True)["error"] == "not_allowed"

        asked = joints.round()
        other.do("take", from_other=True)
        assert joints.rest(joints.told("control_ended", asked)) < ENDING
        until(lambda: page.state["holder"]["name"] == "Desktop")
        (told,) = [event for event in page.happened("control_ended") if event["client"] == page.number]
        assert told["reason"] == "taken_over"
        assert told["by"]["name"] == "Desktop"
        joints.stay(0.5)


# ---------------------------------------------------------------- Stop (Q12)


@slow
@pytest.mark.parametrize("doing", ["standing up", "walking", "lying down", "limb", "gripper"])
def test_stop_from_every_source(doing: str) -> None:
    times: dict[str, float] = {}
    with (
        _robot() as (robot, joints),
        Live(robot, "driver", key=robot.key) as driver,
        Live(robot, "Laptop") as page,
        Live(robot, key=ASSISTANT) as assistant,
        Robot(robot.address, robot.key) as client,
        Ros(robot) as ros,
    ):
        sources: list[tuple[str, str, Callable[[], object]]] = [
            ("page", "page", lambda: page.do("stop", reason="page_stop")),
            ("page over HTTP", "page", lambda: page.http.post("stop", json={}).raise_for_status()),
            ("client", "program", lambda: client.stop("enough")),
            ("assistant", "assistant", lambda: assistant.do("stop")),
            ("ROS", "ros", lambda: ros.do("stop")),
            ("button", "button", lambda: robot.hardware.press(1)),
        ]
        for name, kind, stop in sources:
            _bring(driver, doing)
            until(lambda: joints.round() - joints.moved_in < 2)  # in the middle of a movement
            pressed = joints.round()
            stop()
            times[name] = joints.rest(joints.told("stopped", pressed))
            assert times[name] < (ENDING if doing == "walking" else HALT), (name, times)
            assert _state(robot)["status"] == "stopped"
            assert _state(robot)["last_stop"]["by"]["kind"] == kind
            assert driver.ask("take")["error"] == "stopped"
            joints.stay(0.5)
            _down(robot, page)
    print(f"Seconds to rest from {doing}: " + ", ".join(f"{name} {t:.2f}" for name, t in times.items()))


@slow
def test_the_body_rests_soon_after_a_stop() -> None:
    """At several moments of a step, with weight and floor."""
    with _robot(physics=True) as (robot, _), Live(robot) as page:
        world = robot.hardware.body
        assert isinstance(world, World)

        def place() -> Any:
            with robot.hardware.lock:
                return np.array(world.place()[0])

        page.stand_up()
        found: list[tuple[float, float]] = []
        for i in range(8):
            page.wish = {"velocity": [0.15 if i % 2 else -0.15, 0.0, 0.0]}
            page.becomes(status="moving")
            pause(page, 1 + 0.09 * i)
            page.do("stop")
            pause(page, 0.2)
            before = place()
            page.becomes(status="stopped")
            pause(page, 0.3)
            found.append(tuple(np.abs(place() - before)[:2].tolist()))
            assert place()[2] > 0.08
            page.get_ready()
        print("Meters that the body still moved, 0.2 s after a stop:", np.round(found, 4).tolist())
        assert np.max(found) < 0.008
        page.lie_down()


# ---------------------------------------------------------------- a joint fails, and why it stopped (Q9, Q37)


@slow
def test_a_joint_that_fails_in_mid_walk_is_named_and_the_reason_is_kept() -> None:
    with _robot("recorder") as (robot, joints), Live(robot) as page:
        faults = [("joint-blocked", "joint_blocked", "rf_hip"), ("servo-silent", "joint_silent", "lm_upper")]
        for fault, reason, joint in faults:
            page.stand_up()
            page.walk(0.5)
            page.wish = {"velocity": [0.15, 0.0, 0.0]}
            begun = joints.round()
            robot.hardware.fault(fault, joint)
            until(lambda: "last_stop" in page.state and page.state["status"] in ("settling", "stopped"))
            assert joints.rest(begun) < 3 + ENDING
            page.becomes(status="stopped")
            assert (page.state["last_stop"]["reason"], page.state["last_stop"]["part"]) == (reason, joint)
            robot.hardware.clear(fault, joint)
            pause(page, 1)  # it is asked again
            newest = page.http.get("stops").raise_for_status().json()["stops"][0]
            assert (newest["reason"], newest["part"], newest["by"]["kind"]) == (reason, joint, "guard")
            _down(robot, page)
        page.stand_up()
        page.do("stop", reason="page_stop")
        newest = page.http.get("stops").raise_for_status().json()["stops"][0]
        assert (newest["reason"], newest["by"]["kind"], newest["by"]["name"]) == ("page_stop", "page", "Desktop")
        _down(robot, page)
        folder = robot.folder / "var/recordings/faults"
        kept = {path.name.rsplit("-", 1)[1] for path in folder.iterdir()}
        assert "joint_blocked" in kept  # the second one belongs to the same time, or has a folder of its own
        assert "page_stop" not in kept
        assert all(list(path.glob("*.mcap")) for path in folder.iterdir())


# ---------------------------------------------------------------- the assistant (Q13)


@slow
def test_the_assistant_moves_only_with_permission_and_never_for_long() -> None:
    with _robot() as (robot, joints), Live(robot, "Laptop") as page, Live(robot, key=ASSISTANT) as assistant:
        page.stand_up()
        page.do("release")
        page.lease = ""
        joints.rest(joints.round())
        joints.stay(0.5)
        for message in ("take", "arm", "stand", "lie_down", "clear_stop", "motors_off"):
            assert not assistant.ask(message, **({"lease": "0" * 32} if message != "take" else {}))["ok"], message
        assistant.tell("wish", lease="0" * 32, **WALK)
        joints.stay(0.5)

        page.visible = True
        asked = joints.round()
        page.do("allow_assistant", client=assistant.number)
        until(lambda: assistant.lease)
        assistant.wish = WALK
        allowed = joints.told("permission_given", asked)
        until(lambda: joints.moved_in > allowed)
        assert (joints.moved_in - allowed) * ROUND > 0.9  # first it sounds
        assert 10 < joints.rest(allowed) < 1.2 + 10 + ENDING  # though it goes on wishing
        assert assistant.lease
        for message in ("clear_stop", "motors_off"):
            assert assistant.ask(message)["error"] == "not_allowed"

        assistant.wish = {"velocity": [0.0, 0.0, 0.0]}
        pause(page, 0.5)
        assistant.wish = WALK
        assistant.becomes(status="moving")
        pause(page, 0.5)
        asked = joints.round()
        page.do("take", from_other=True)
        assert joints.rest(joints.told("control_ended", asked)) < ENDING
        assert not assistant.lease
        assert assistant.ask("take")["error"] == "not_allowed"

        page.do("allow_assistant", client=assistant.number)
        until(lambda: assistant.lease)
        assistant.wish = WALK
        assistant.becomes(status="moving")
        page.visible = False
        until(lambda: not assistant.lease)  # the last visible page is gone
        joints.rest(joints.round())
        assert _state(robot)["last_end"]["who"]["kind"] == "assistant"


# ---------------------------------------------------------------- programs that end (Q6, Q20)

STATES = ["lying", "standing", "standing up", "walking", "lying down", "stopped"]


def _check_after(
    robot: Simulation, joints: Joints, page: Live, name: str, doing: str, killed: tuple[float, int]
) -> None:
    """What the robot does when that program is gone: at that time, in that round."""
    said = _state(robot)
    if doing == "stopped":
        joints.stay(1)
        _whole(robot)
        assert _state(robot)["status"] == "stopped"
        assert _state(robot)["last_stop"]["reason"] == "page_stop"
    elif doing == "lying":
        if name not in ("lidar", "camera"):  # with weight, limp joints may sag
            joints.stay(1)
        _whole(robot)
        assert (_state(robot)["status"], _state(robot)["force"]) == ("watching", "limp")
    elif name in ("lidar", "camera"):
        pause(robot.witness, 1)
        going = {"standing": "ready", "standing up": "moving", "walking": "moving", "lying down": "lying_down"}
        assert said["status"] == going[doing]
        assert page.lease
    elif doing == "lying down" and name != "guard":
        until(lambda: _state(robot)["force"] == "limp")
    elif name == "motion":
        match doing:
            case "standing":
                until(lambda: "motion_missing" in _warnings(robot))
                assert page.ask("wish", **WALK)["error"] == "motion_missing"
                joints.stay(0.5)
                _whole(robot)
                page.walk(0.5)
                page.wish = {"velocity": [0.0, 0.0, 0.0]}
                page.becomes(status="ready")
            case "standing up":
                page.becomes(status="ready", posture="standing")
            case _:
                assert joints.rest(joints.told("stopped", killed[1])) < ENDING
                assert _state(robot)["last_stop"]["reason"] == "walking_silent"
    elif name == "web":
        assert joints.rest(joints.told("control_ended", killed[1])) < (ENDING if doing == "walking" else HALT)
        assert _state(robot)["status"] == "watching"
        assert _state(robot)["last_end"]["reason"] == "closed"
    else:
        if doing == "walking":
            until(lambda: "ending_played" in {event["what"] for event in robot.witness.events})
        else:
            assert joints.rest_without_guard(killed[0]) < HALT
        joints.stay(1)
        assert _state(robot)["status"] == "watching"
        assert _state(robot)["force"] == "holding"


def _works(robot: Simulation, name: str) -> bool:
    if name in ("guard", "motion"):
        return "motion_missing" not in _warnings(robot) and _state(robot)["status"] != "not_known"
    with contextlib.suppress(RobotError, TimeoutError), Robot(robot.address, robot.key) as client:
        if name == "lidar":
            client.lidar.scan()
        elif name == "camera":
            client.camera.frame()
        return True
    return False


def test_ready_is_heard_once_after_the_computer_has_started() -> None:
    ready = [hertz for _, hertz, _ in parse(SITUATIONS["ready"].versions[0])]
    with _robot() as (robot, _), Live(robot) as page:
        sounds = robot.hardware.board.sounds
        until(lambda: len(sounds) >= len(ready))
        starts = robot.programs["guard"].starts
        robot.kill("guard")
        until(lambda: robot.programs["guard"].starts > starts and _state(robot).get("status") == "watching")
        _whole(robot)
        # A new guard would have said it before this: the web program that asks for it is what "ready" waits for.
        until(lambda: page.http.post("chimes/play", json={"chime": "C5:0.1"}).status_code == 204)
        until(lambda: sounds[-1].pitch == 523)
        assert [sound.pitch for sound in sounds] == [*ready, 523]


@slow
@pytest.mark.parametrize("name", ["guard", "motion", "web", "lidar", "camera"])
def test_a_program_is_killed_in_every_state(name: str) -> None:
    sensor, times = name in ("lidar", "camera"), list[float]()
    with _robot(*([name] if sensor else []), physics=sensor) as (robot, joints):
        with Live(robot) as page:
            cookies = page.http.cookies
        for doing in STATES:
            with Live(robot, cookies=cookies) as page:
                _bring(page, doing)
                robot.witness.events.clear()
                starts, killed = robot.programs[name].starts, (joints.body_time(), joints.round())
                robot.kill(name)
                _check_after(robot, joints, page, name, doing, killed)
                until(lambda n=starts: robot.programs[name].starts > n)
            until(lambda: _works(robot, name))
            times.append(round(joints.body_time() - killed[0], 1))
            with Live(robot, cookies=cookies) as page:
                _down(robot, page)

    print(
        f"Seconds until {name} worked again, tests of the robot included:", times
    )  # Q20: on the robot, tests/board/check.py
