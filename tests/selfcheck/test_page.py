"""The self-check as the page asks for it, on the simulated robot."""

import time

import httpx
from tests.system.driving import Live, until

from rospider_os.sim import Simulation


def asked(page: Live) -> dict[str, object]:
    return page.http.get("self-check").raise_for_status().json()


def test_a_page_starts_it_watches_it_and_ends_it() -> None:
    with Simulation(physics=False) as robot, Live(robot) as page:
        nothing = asked(page)
        assert (nothing["running"], nothing["servos"]) == (False, [])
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
        until(lambda: not asked(page)["running"], 30)
        assert asked(page)["ended"] == "You ended the check."
        assert len(asked(page)["servos"]) == 24  # type: ignore[arg-type]
        page.becomes(10, force="limp", posture="lying")
        assert (robot.folder / "var/web/self-check.json").exists()


def test_a_page_in_control_gives_it_back_and_starts_at_once() -> None:
    with Simulation(physics=False) as robot, Live(robot) as page:
        page.do("take")
        page.do("arm")
        until(lambda: page.state.get("holder"))
        page.do("release")  # as the page does it: the next request comes before the next state
        page.http.post("self-check").raise_for_status()
        until(lambda: page.state.get("holder", {}).get("name") == "Self-check")


def test_it_ends_when_no_page_looks_and_when_somebody_presses_stop() -> None:
    with Simulation(physics=False) as robot, Live(robot) as page:
        page.http.post("self-check").raise_for_status()
        time.sleep(1)
        page.becomes(30, force="limp")
        until(lambda: not asked(page)["running"])
        assert asked(page)["ended"] == "The page was closed, so the check ended."
        until(lambda: not page.state.get("holder"))
        page.http.post("self-check").raise_for_status()
        until(lambda: asked(page)["doing"] == "Base turn", 20)
        page.http.post("stop").raise_for_status()
        until(lambda: not asked(page)["running"], 3)
        assert "Somebody stopped the robot" in str(asked(page)["ended"])
        until(lambda: page.state["status"] == "stopped")
        assert page.http.post("self-check").json()["error"]["code"] == "stopped"


def test_programs_and_assistants_cannot_start_it() -> None:
    with Simulation(physics=False) as robot:
        for key in (robot.key, robot.assistant_key):
            answer = httpx.post(f"{robot.address}/api/v1/self-check", headers={"Authorization": f"Bearer {key}"})
            assert answer.status_code in (401, 403)
