"""Every address of /api/v1, over a real connection."""

import asyncio
import hashlib
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.routing import APIRoute
from tests.web.fakes import ASSISTANT, KEY, OWNER_FILE, PASSWORD, Robot, until

from hexodus.codes import ERRORS, RENAMED
from hexodus.wire import clock
from hexodus.wire.messages import Refusal
from hexodus.wire.messages.sensors import SensorItem
from hexodus_robot import paths, settings
from hexodus_robot.messages import HTTP, http
from hexodus_robot.web import __main__, access, openapi, sensors
from hexodus_robot.web.__main__ import show_address, spare_the_battery
from hexodus_robot.web.app import Web, create_app
from hexodus_robot.web.guard import STOP_EVERY
from patience import HANG

NEW = "another long password"
# What the table of section 12.3 says: who besides a signed-in page.
PROGRAM_TOO = {
    "GET /computer", "POST /display", "GET /media", "GET /media/{name}", "GET /media/{name}/cover",
    "POST /recording", "POST /recording/end",
    "POST /update/power-off",  # the assistant only after it laid the robot down
}  # fmt: skip
ASSISTANT_TOO = {
    "GET /state", "GET /stops", "GET /robot", "GET /robot/urdf", "GET /robot/model", "POST /stop",
    "GET /sensors/{name}/{kind}",
    "POST /media/picture", "GET /video", "POST /video", "POST /video/end", "GET /meters",
    "GET /recording",
    "GET /replay", "POST /replay",
}  # fmt: skip
ANYBODY = {"GET /session", "POST /login", "POST /setup"}


def _code(answer: httpx.Response) -> str:
    body = http.ErrorBody.model_validate_json(answer.content)
    assert body.error.message.endswith((".", ")")) or answer.status_code == 400
    known = ERRORS[body.error.code].http
    assert answer.status_code == known or answer.status_code in (404, 405)
    return body.error.code


def _routes(robot: Robot) -> list[tuple[str, str]]:
    prefix = "/api/v1"
    return [
        (method, route.path.removeprefix(prefix))
        for route in create_app(robot.web).routes
        if isinstance(route, APIRoute) and route.path.startswith(prefix)
        for method in route.methods or ()
    ]


async def test_who_may_do_what(robot: Robot) -> None:
    clients = {"nobody": robot.client(), "program": robot.client(KEY), "assistant": robot.client(ASSISTANT)}
    routes = _routes(robot)
    assert {f"{m} {p}" for m, p in routes} >= PROGRAM_TOO | ASSISTANT_TOO | ANYBODY
    for method, path in routes:
        name = f"{method} {path}"
        if name in ANYBODY:
            continue
        some = "picture-000001-no-date.jpg" if "media" in path else "camera"
        address = path[1:].format(name=some, kind="color", action="restart", key="0" * 16)
        for who, client in clients.items():
            answer = await client.request(method, address, json={"text": "Hello"} if path == "/display" else None)
            allowed = who != "nobody" and (name in ASSISTANT_TOO or (who == "program" and name in PROGRAM_TOO))
            wanted = "" if allowed else "not_signed_in" if who == "nobody" else "not_allowed"
            code = _code(answer) if answer.is_error else ""
            assert code == wanted or (allowed and code in ("no_data", "recorder_missing", "not_found")), (
                name,
                who,
                code,
            )
    assert robot.updates.got == OFF, "by the program"


async def test_session(robot: Robot) -> None:
    client = robot.client()
    assert (await client.get("session")).json() == {"name": robot.web.info.name, "signed_in": False}
    wrong = await client.post("login", json={"password": "guess", "name": "x"})
    assert (wrong.status_code, _code(wrong)) == (401, "not_signed_in")
    assert wrong.json()["error"]["message"] == "Wrong password."
    page = await robot.page("Desktop")
    cookie = (await page.get("session")).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "max-age=" in cookie
    assert (await page.get("session")).json() == {
        "name": robot.web.info.name, "signed_in": True, "computer": "Desktop", "assistant": True,
    }  # fmt: skip
    assert (await page.post("computer-name", json={"name": "Workbench"})).status_code == 204
    assert (await page.get("session")).json()["computer"] == "Workbench"
    assert (await page.post("logout")).status_code == 204
    assert _code(await page.get("state")) == "not_signed_in"


async def test_a_sign_out_that_the_card_does_not_take_is_said(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> None:
    def read_only(*_: object) -> None:
        raise OSError(30, "Read-only file system")

    page = await robot.page()
    copied = robot.client()
    copied.cookies.update(page.cookies)
    assert (await copied.get("state")).status_code == 200
    with monkeypatch.context() as patch:
        patch.setattr(access.files, "write", read_only)
        answer = await page.post("logout")
    assert (answer.status_code, _code(answer)) == (507, "no_space")
    assert answer.json()["error"]["message"].startswith("You are signed out")
    assert not page.cookies, "this browser is signed out all the same"
    assert _code(await copied.get("state")) == "not_signed_in"


async def test_a_foreign_page_can_change_nothing(robot: Robot) -> None:
    page = await robot.page()
    for origin in ("https://robot", "http://evil.example", "http://robot:81", "null"):
        for address, body in (
            ("stop", None),
            ("login", {"password": PASSWORD, "name": "x"}),
            ("application-keys", {"name": "x"}),
        ):
            assert _code(await page.post(address, json=body, headers={"Origin": origin})) == "not_allowed"
    del page.headers["Origin"]
    assert _code(await page.post("stop")) == "not_allowed"
    assert (await page.get("state")).status_code == 200
    assert not robot.guard.of("stop")


async def test_state_and_robot(robot: Robot) -> None:
    program = robot.client(KEY, origin=None)
    state = (await program.get("state")).json()
    assert state["t"] == "state" and len(state["measured"]) == 24
    info = http.RobotInfo.model_validate_json((await program.get("robot")).content)
    assert info.round_seconds == pytest.approx(1 / 30) and info.battery and info.battery.lie_down == 9.6
    assert [j.name for j in info.joints] == robot.guard.joints and "walk" in info.actions
    assert {s.name for s in info.sensors} == {"scan", "camera"}
    urdf = await program.get("robot/urdf")
    about = json.loads(settings.about_path().read_text(encoding="utf-8"))
    assert (await program.get("robot")).json() == about["robot"] and urdf.text == about["urdf"]
    assert urdf.text.startswith("<") and "xml" in urdf.headers["content-type"]
    model = await program.get("robot/model")
    assert model.headers["content-encoding"] == "gzip" and len({p.get("servo") for p in model.json()["parts"]}) == 25
    plain = await program.get("robot/model", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.json() == model.json()
    computer = http.ComputerInfo.model_validate_json((await program.get("computer")).content)
    assert computer.title == "Laptop or test server" and computer.memory[0] < computer.memory[1]


async def test_a_text_on_the_display_stays_for_its_time(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(__main__, "DISPLAY_SECONDS", 0.05)
    task = asyncio.create_task(show_address(robot.web))
    shown = lambda: [m["text"] for m in robot.guard.of("show")]  # noqa: E731
    await until(lambda: len(shown()) > 1)
    program = robot.client(KEY)
    assert (await program.post("display", json={"text": "Hello", "seconds": 60})).status_code == 204
    await until(lambda: shown()[-3:] == ["Hello"] * 3)  # name and address wait, and a guard that restarted hears it
    with monkeypatch.context() as later:
        later.setattr(__main__, "clock", SimpleNamespace(now=lambda: clock.now() + 60))
        await until(lambda: shown()[-1] != "Hello")
    assert (await program.post("display", json={"text": "Again", "seconds": 60})).status_code == 204
    assert (await program.post("display", json={"text": ""})).status_code == 204
    await until(lambda: shown()[-1] not in ("Again", ""))
    for wrong in ({"text": "x" * 19}, {"text": "Gr\u00fc\u00dfe"}, {"text": "x", "seconds": 0}, {}):
        assert (await program.post("display", json=wrong)).status_code == 400
    with monkeypatch.context() as away:
        away.setattr(robot.web.shared, "show", AsyncMock(side_effect=Refusal("guard_silent")))
        assert (await program.post("display", json={"text": "Lost", "seconds": 60})).is_error
    before = len(shown())
    await until(lambda: len(shown()) > before + 2)
    assert "Lost" not in shown(), "a text that was refused does not hide name and address"
    task.cancel()


async def test_a_text_is_not_hidden_by_an_address_that_was_on_its_way(
    robot: Robot, monkeypatch: pytest.MonkeyPatch
) -> None:
    show, program = robot.web.shared.show, robot.client(KEY)

    async def slowly(text: str) -> None:
        if text != "Hello" and not [m for m in robot.guard.of("show") if m["text"] == "Hello"]:
            assert (await program.post("display", json={"text": "Hello", "seconds": 60})).status_code == 204
        await show(text)

    monkeypatch.setattr(robot.web.shared, "show", slowly)
    monkeypatch.setattr(__main__, "DISPLAY_SECONDS", HANG)
    task = asyncio.create_task(show_address(robot.web))
    await until(lambda: len(robot.guard.of("show")) == 3)
    texts = [m["text"] for m in robot.guard.of("show")]
    assert texts[0] == texts[2] == "Hello" != texts[1]
    task.cancel()


async def test_own_build_is_said(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> None:
    assert robot.web.info.own_build is None
    monkeypatch.setenv("HEXODUS_OWN_BUILD", "1")
    assert Web(settings.load_joined()).info.own_build


async def test_stop(robot: Robot) -> None:
    page = await robot.page("Laptop")
    assert (await page.post("stop", json={"reason": "page_stop"})).status_code == 204
    assert (await robot.client(KEY).post("stop")).status_code == 204
    assert (await robot.client(ASSISTANT).post("stop", content=b"not JSON")).status_code == 204, "Stop is obeyed"
    by = [(stop["by"], stop["reason"]) for stop in robot.guard.of("stop")]
    assert by == [
        ({"kind": "page", "name": "Laptop"}, "page_stop"),
        ({"kind": "program", "name": "program"}, ""),
        ({"kind": "assistant", "name": "Assistant"}, ""),
    ]


async def test_a_stop_that_nobody_confirms_is_an_error(robot: Robot) -> None:
    program = robot.client(KEY)
    robot.guard.silent = True
    assert _code(await program.post("stop")) == "guard_silent"
    await robot.guard.close()
    await until(lambda: not robot.web.shared.round)
    assert _code(await program.post("stop", json={"reason": "nobody heard it"})) == "guard_silent"
    assert _code(await program.get("state")) == "guard_silent"
    robot.guard.silent = False
    await robot.guard.start()
    await until(lambda: [s["reason"] for s in robot.guard.of("stop")][-1:] == ["nobody heard it"])
    await until(lambda: robot.web.shared.round)
    assert (await program.post("stop")).status_code == 204


async def test_a_guard_that_hangs_is_noticed(robot: Robot) -> None:
    robot.guard.hangs = True
    await until(lambda: not robot.web.shared.round)
    assert _code(await robot.client(KEY).get("state")) == "guard_silent"


async def test_the_list_of_stops(robot: Robot) -> None:
    stop: dict[str, Any] = {"round": 90, "now": clock.now() - 5, "by": {"kind": "guard", "name": "guard"}}
    stop |= {"reason": "joint_blocked", "part": "lf_hip"}
    robot.guard.fields = {"last_stop": stop}
    program = robot.client(KEY)
    await until(lambda: robot.web.stops.newest_first.stops)
    robot.guard.fields = {"last_stop": stop | {"now": stop["now"] + 2, "reason": "Too close", "part": "lf_upper"}}
    await until(lambda: len(robot.web.stops.newest_first.stops) == 2)
    found = http.Stops.model_validate_json((await program.get("stops")).content).stops
    assert [(s.reason, s.part, s.boot) for s in found] == [
        ("Too close", "lf_upper", clock.boot_id()),
        ("joint_blocked", "lf_hip", clock.boot_id()),
    ]
    file = paths.var_dir() / "web/stops.json"
    await until(lambda: file.exists() and len(json.loads(file.read_text())["stops"]) == 2)
    assert Web(settings.load_joined()).stops.newest_first.stops == found
    stored = file.read_text()
    for old, now in RENAMED.items():
        file.write_text(stored.replace("Too close", old))
        assert Web(settings.load_joined()).stops.newest_first.stops[0].reason == now


async def test_a_stop_that_is_repeated_is_listed_once(robot: Robot) -> None:
    def stopped(now: float, name: str = "Desktop", kind: str = "page", reason: str = "page_stop") -> None:
        by = {"kind": kind, "name": name}
        robot.guard.fields = {"last_stop": {"round": 90, "now": now, "by": by, "reason": reason}}

    def listed() -> list[tuple[str, float]]:
        return [(stop.by.name, stop.now) for stop in robot.web.stops.newest_first.stops]

    async def seen() -> None:
        here = robot.guard.round
        await until(lambda: robot.web.shared.round > here + 1)

    for now in (1.0, 1.002, 1.5):  # on `live`, as POST, and pressed again
        stopped(now)
        await seen()
    assert listed() == [("Desktop", 1.0)]
    stopped(2.0, "K1", "button", "robot_button")
    await seen()
    assert listed() == [("K1", 2.0), ("Desktop", 1.0)], "another source is a new entry"
    stopped(2.1)
    await seen()
    shared = next(number for number, (_, hello) in robot.guard.open.items() if hello.state)
    await robot.guard.tell(shared, t="event", round=1, what="stop_cleared")
    await seen()
    assert len(listed()) == 2, "clearing is no stop"
    stopped(3.0)
    await seen()
    assert listed() == [("Desktop", 3.0), ("K1", 2.0), ("Desktop", 1.0)]


async def test_stops_that_come_together_are_joined(robot: Robot) -> None:
    page, program = await robot.page(), robot.client(KEY)
    begun = clock.now()
    flood = [asyncio.create_task(program.post("stop")) for _ in range(100)]
    await until(lambda: robot.guard.of("stop"))
    assert (await page.post("stop", json={"reason": "page_stop"})).status_code == 204
    assert {(await one).status_code for one in flood} == {204}
    most = 2 + (clock.now() - begun) / STOP_EVERY
    kinds = [stop["by"]["kind"] for stop in robot.guard.of("stop")]
    assert kinds.count("page") == 1 and kinds.count("program") <= min(most, 50)


async def test_a_program_gets_no_more_pictures_at_once_than_it_may(
    robot: Robot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sensors, "FIRST_WAIT_MS", 10_000)
    page, program = await robot.page(), robot.client(KEY)  # the camera has nothing yet, so every request waits
    asked = [asyncio.create_task(program.get("sensors/camera/color")) for _ in range(20)]
    await until(lambda: sum(one.done() for one in asked) == 16)
    robot.camera.publish(b"one", clock.now())
    assert (await page.get("sensors/camera/color")).status_code == 200
    codes = [(await one).status_code for one in asked]
    assert codes.count(200) == 4 and codes.count(409) == 16


async def test_sensors(robot: Robot) -> None:
    robot.camera.publish(b"one", clock.now())
    program = robot.client(KEY)
    answer = await program.get("sensors/camera/color")
    assert (answer.content, answer.headers["content-type"]) == (b"one color jpeg", "image/jpeg")
    item = SensorItem.model_validate_json(answer.headers["robot-item"])
    assert item.number == 1 and item.parts[0].bytes == len(answer.content)
    raw = await program.get("sensors/camera/gray?as=raw")
    assert (raw.content, raw.headers["content-type"]) == (b"one gray raw", "application/octet-stream")
    for address, code in {
        "sensors/scan/scan": "sensor_missing",
        "sensors/nose/color": "not_supported",
        "sensors/camera/scan": "not_supported",
        "sensors/camera/color?as=bmp": "bad_message",
        "sensors/..%2Fapi/color": "not_supported",
    }.items():
        assert _code(await program.get(address)) == code, address
    robot.camera.fail("not_installed", "no library")
    failed = await program.get("sensors/camera/color")
    assert failed.json()["error"] == {"code": "not_installed", "message": "no library"}


@pytest.mark.parametrize("body", [b"", b"[]", b"{", b'{"password":1,"name":"x"}', b'{"password":"x","name":"x","a":1}'])
async def test_wrong_bodies(robot: Robot, body: bytes) -> None:
    assert _code(await robot.client().post("login", content=body)) == "bad_message"


async def test_a_long_body_is_not_read(robot: Robot) -> None:
    answer = await robot.client().post("login", content=b"x" * 200_000)
    assert _code(answer) == "bad_message" and "too long" in answer.text


async def test_password_and_key(robot: Robot) -> None:
    mine, other = await robot.page(), await robot.page("Laptop")
    assert _code(await mine.post("password", json={"current": "x", "new": NEW})) == "not_allowed"
    assert _code(await mine.post("password", json={"current": PASSWORD, "new": "short"})) == "bad_message"
    assert (await mine.post("password", json={"current": PASSWORD, "new": NEW})).status_code == 204
    assert (await mine.get("state")).status_code == 200
    assert _code(await other.get("state")) == "not_signed_in"


async def test_application_keys(robot: Robot) -> None:
    page = await robot.page()

    async def keys() -> dict[str, http.ApplicationKey]:
        found = http.ApplicationKeys.model_validate_json((await page.get("application-keys")).content)
        return {key.name: key for key in found.keys}

    first = (await keys())["Programs"]  # the one of an older release, which goes on working
    assert first.created is None and (await robot.client(KEY).get("state")).status_code == 200
    laptop = (await page.post("application-keys", json={"name": "Laptop"})).json()["key"]
    for key in (KEY, laptop):
        assert (await robot.client(key).get("state")).status_code == 200
    told = await page.get("application-keys")
    assert laptop not in told.text and hashlib.sha256(laptop.encode()).hexdigest() not in told.text
    new = (await page.post(f"application-keys/{first.id}")).json()["key"]
    assert _code(await robot.client(KEY).get("state")) == "not_signed_in"
    assert (await robot.client(new).get("state")).status_code == 200
    assert list(await keys()) == ["Programs", "Laptop"]
    at = f"application-keys/{(await keys())['Laptop'].id}"
    for client in (robot.client(new), robot.client(ASSISTANT)):  # none makes or deletes another
        assert _code(await client.get("application-keys")) == "not_allowed"
        assert _code(await client.post("application-keys", json={"name": "x"})) == "not_allowed"
        assert _code(await client.request("DELETE", at)) == "not_allowed"
    assert (await page.request("DELETE", at)).status_code == 204
    assert _code(await robot.client(laptop).get("state")) == "not_signed_in" and list(await keys()) == ["Programs"]
    assert _code(await page.request("DELETE", at)) == "not_supported"
    for wrong in ({}, {"name": ""}, {"name": "x" * 41}):
        assert _code(await page.post("application-keys", json=wrong)) == "bad_message"


async def test_settings(robot: Robot) -> None:
    page = await robot.page()
    report = http.SettingsReport.model_validate_json((await page.get("settings")).content)
    rows = {row.path: row for row in report.values}
    assert rows["robot"].origin.endswith("robot.toml") and rows["recorder.keep_gib"].origin == "default"
    assert not report.mistakes


async def test_a_wrong_line_in_the_settings_is_shown(robot: Robot) -> None:
    """The page still opens and says file and line."""
    settings.owner_path().write_text(OWNER_FILE + "[limits]\nwalk_speed = 99.0\n")
    robot.web.joined = settings.join_and_store()
    page = await robot.page()
    report = http.SettingsReport.model_validate_json((await page.get("settings")).content)
    assert [(m.line, m.path) for m in report.mistakes] == [(6, "limits.walk_speed")]
    assert report.mistakes[0].file.endswith("robot.toml") and report.mistakes[0].allowed
    assert report.values, "the last good ones"
    check = http.CheckReport.model_validate_json((await page.get("check")).content)
    item = next(i for i in check.items if i.name == "settings")
    assert item.ok is False and "line 6" in item.text


async def test_the_battery_warning_is_set_on_the_page_and_counts_after_a_restart(robot: Robot) -> None:
    page = await robot.page()
    for wrong in (4, 51, 10.5, "20", None):
        assert _code(await page.post("settings/battery-warning", json={"percent": wrong})) == "bad_message"
    assert (await page.post("settings/battery-warning", json={"percent": 25})).status_code == 204
    report = http.SettingsReport.model_validate_json((await page.get("settings")).content)
    now = http.RobotInfo.model_validate_json((await page.get("robot")).content)
    assert report.battery_warning == 25 and now.battery and now.battery.warning == 10
    assert settings.join_and_store().owner.battery_warning == 25


async def test_the_time_to_lie_down_is_set_on_the_page_and_counts_at_once(robot: Robot) -> None:
    page = await robot.page()
    for wrong in (9.9, 601, "20", None):
        assert _code(await page.post("settings/lie-down-after", json={"seconds": wrong})) == "bad_message"
    for client in (robot.client(KEY), robot.client(ASSISTANT)):
        assert _code(await client.post("settings/lie-down-after", json={"seconds": 20})) == "not_allowed"
    assert (await page.post("settings/lie-down-after", json={"seconds": 300})).status_code == 204
    assert robot.guard.of("lie_down_after")[-1]["seconds"] == 300
    now = http.RobotInfo.model_validate_json((await page.get("robot")).content)
    assert now.lie_down_after == 300 and settings.join_and_store().owner.lie_down_after == 300

    # A guard that starts again has read an older file. It hears it anew, without anybody asking.
    told = len(robot.guard.of("lie_down_after"))
    for lines, _ in list(robot.guard.open.values()):
        await lines.close()
    await until(lambda: len(robot.guard.of("lie_down_after")) > told)
    assert robot.guard.of("lie_down_after")[-1]["seconds"] == 300


TILT = {"acceleration": [0.1, 0.0, 9.8], "turn": [0.0, 0.01, 0.0]}


async def _stopped(robot: Robot, force: str = "limp") -> None:
    robot.guard.fields = {"status": "stopped", "force": force}
    await until(lambda: robot.web.shared.state.status == "stopped" and robot.web.shared.state.force == force)


async def test_calibration(robot: Robot) -> None:
    joint = settings.JointCalibration(range=(-0.4, 0.4), zero=0.01, offset=-5)  # made by hand once: it stays
    settings.store_calibration(settings.CalibrationFile(format=1, joint={"lf_hip": joint}))
    page = await robot.page()
    body = {"tilt": TILT}
    assert _code(await page.post("calibration", json=body)) == "not_stopped"
    await _stopped(robot, "holding")
    assert _code(await page.post("calibration", json=body)) == "motors_on"
    await _stopped(robot)
    assert (await page.post("calibration", json=body)).status_code == 204
    stored = settings.load_calibration()
    assert stored.joint == {"lf_hip": joint} and stored.tilt and stored.tilt.acceleration == (0.1, 0.0, 9.8)
    joined = settings.join_and_store()
    assert joined.joint["lf_hip"].calibrated and joined.tilt and not joined.refused


@pytest.mark.parametrize(
    ("body", "code", "part"),
    [
        ({"tilt": {"acceleration": [0, 0, 0], "turn": [0, 0, 0]}}, "outside_limits", "tilt"),
        ({"tilt": {"acceleration": [0, 0, 9.8], "turn": [0, 0, 2]}}, "outside_limits", "tilt"),
        ({"tilt": {"acceleration": [0, 2.2, 9.5], "turn": [0, 0, 0]}}, "outside_limits", "tilt"),  # a slope
        ({}, "bad_message", None),
        ({"tilt": TILT, "joints": {"lf_hip": {"range": [-0.4, 0.4], "zero": 0.0}}}, "bad_message", None),
    ],
)
async def test_a_wrong_calibration_is_not_stored(robot: Robot, body: dict[str, Any], code: str, part: str) -> None:
    page = await robot.page()
    await _stopped(robot)
    answer = await page.post("calibration", json=body)
    assert (_code(answer), answer.json()["error"].get("part")) == (code, part), answer.text
    assert not settings.calibration_path().exists()


async def test_set_level_leaves_a_file_with_a_slip_alone(robot: Robot) -> None:
    """Its ranges were written by hand and may be tighter. Until it is corrected that entry does not count."""
    path = settings.calibration_path()
    slip = "format = 1\n[joint.lf_hip]\nrange = [-0.3, 0.35]\nzero = 0.0\nofset = -5\n"
    path.write_text(slip)
    page = await robot.page()
    await _stopped(robot)
    answer = await page.post("calibration", json={"tilt": TILT})
    assert _code(answer) == "settings_refused"
    assert "line 5: joint.lf_hip.ofset is not a known name" in answer.json()["error"]["message"]
    assert path.read_text() == slip
    path.write_bytes(bytes(9))  # nothing in it can be read, so nothing is lost
    assert (await page.post("calibration", json={"tilt": TILT})).status_code == 204
    assert settings.load_calibration().tilt


async def test_updates(robot: Robot) -> None:
    page = await robot.page()
    robot.updates.answer = {"t": "status", "ok": True, "running": "0.1.0", "good": "0.1.0", "host": 1}
    assert (await page.get("update")).json() == robot.updates.answer
    robot.updates.answer = {"t": "result", "ok": True}
    for action in ("check", "go-back", "restart"):
        assert (await page.post(f"update/{action}")).json() == robot.updates.answer
    assert (await page.post("update/install", json={"version": "1.3.0"})).status_code == 200
    assert _code(await page.post("update/install", json={"version": "../1"})) == "bad_message"
    assert _code(await page.post("update/format")) == "bad_message"
    assert [r["t"] for r in robot.updates.got] == ["status", "check", "go_back", "restart", "install"]
    assert robot.updates.got[-1] == {"t": "install", "version": "1.3.0"}
    robot.updates.answer = {"t": "result", "ok": False, "error": "motors_on"}
    assert _code(await page.post("update/restart")) == "motors_on"
    await robot.updates.close()
    assert _code(await page.get("update")) == "not_supported"


OFF = [{"t": "power_off"}]
LAID = {"who": {"kind": "assistant", "name": "Assistant"}, "reason": "lay_down"}


async def test_a_page_and_a_program_shut_the_computer_down(robot: Robot) -> None:
    for client in (await robot.page(), robot.client(KEY)):
        robot.updates.got.clear()
        assert http.ShutDown.model_validate_json((await client.post("update/power-off")).content).within > 0
        assert robot.updates.got == OFF
    assert _code(await robot.client().post("update/power-off")) == "not_signed_in"
    foreign = robot.client(origin="http://elsewhere")
    foreign.cookies = (await robot.page()).cookies
    assert _code(await foreign.post("update/power-off")) == "not_allowed"
    assert robot.updates.got == OFF


async def test_nobody_shuts_down_what_somebody_else_has_in_hand_or_what_stands(robot: Robot) -> None:
    page = await robot.page()
    robot.updates.answer = {"t": "result", "ok": False, "error": "motors_on"}  # the host has asked the guard
    assert _code(await page.post("update/power-off")) == "motors_on"
    robot.updates.got.clear()
    robot.guard.fields["holder"] = {"kind": "program", "name": "walk.py", "client": 9, "since": 1.0}
    await until(lambda: robot.web.shared.state.holder)
    answer = await page.post("update/power-off")
    assert _code(answer) == "held_by_other" and answer.json()["error"]["holder"]["name"] == "walk.py"
    assert not robot.updates.got


@pytest.mark.parametrize(
    ("end", "may"),
    [
        ({}, True),
        ({"reason": "permission_ended"}, False),  # the owner took it back
        ({"reason": "released"}, False),
        ({"who": {"kind": "page", "name": "Desktop"}}, False),
        ({"now": 1.0}, False),  # long ago
        (None, False),
    ],
)
async def test_the_assistant_shuts_down_only_what_it_was_allowed_to_lay_down(
    robot: Robot, end: dict[str, object] | None, may: bool
) -> None:
    if end is not None:
        robot.guard.fields["last_end"] = {"now": robot.guard.state().now} | LAID | end
        await until(lambda: robot.web.shared.state.last_end)
    answer = await robot.client(ASSISTANT).post("update/power-off")
    assert robot.updates.got == (OFF if may else [])
    assert may or _code(answer) == "not_allowed"


async def test_the_log_file(robot: Robot, secrets: Path) -> None:
    page = await robot.page()
    robot.updates.log = b"guard: ready\n" * 20_000
    robot.guard.fields = {
        "last_stop": {"round": 9, "now": 1.0, "by": {"kind": "page", "name": "Laptop"}, "reason": "page_stop"}
    }
    fault = paths.var_dir() / "recordings/faults/00000124-20261230T141101Z-joint_blocked"
    fault.mkdir(parents=True)
    await until(lambda: robot.web.stops.newest_first.stops)
    answer = await page.get("logs")
    text = answer.text
    assert text.endswith("guard: ready\n") and text.count("guard: ready") == 20_000
    assert "attachment" in answer.headers["content-disposition"]
    for part in ("Hexodus 0.1.0", "Kernel: ", 'robot = "rospider"', "Laptop: page_stop", str(fault)):
        assert part in text, part
    for name in ("password", "program-key", "assistant-key", "sessions.json"):
        assert (secrets / name).read_text().strip() not in text
    assert PASSWORD not in text and KEY not in text
    await robot.updates.close()
    assert "Not available" in (await page.get("logs")).text


async def test_log_lines(robot: Robot) -> None:
    page = await robot.page()
    robot.updates.lines = [
        (1798674752123456, "camera", "hexodus-camera 0.1.3: aurora930, waiting for readers"),
        (1798674752000003, "website", "WARNING hexodus_robot.web.stops: Stopped by page Mac: stop_button "),
        (1798674752000002, "website", "WRONG       Lidar: The sensor is not connected. Check its cable."),
        (1798674752000002, "website", "not checked Servos: Unknown without servo power."),
        (1798674752000002, "website", "ok          Camera: 0.1 s old."),
        (1798674752000002, "website", "INFO __main__: System check:"),
        (1798674752000001, "website", "INFO __main__: Ready: /run/hexodus/web/api.sock"),
    ]
    answer = (await page.get("logs/lines")).json()
    assert robot.updates.got[-1] == {"t": "logs", "lines": "200"}
    assert answer == {
        "lines": [
            {"time": "2026-12-30T23:52:32.123456Z", "part": "camera",
             "text": "hexodus-camera 0.1.3: aurora930, waiting for readers"},
            {"time": "2026-12-30T23:52:32.000003Z", "part": "website",
             "text": "Warning: Stopped by page Mac: stop_button "},
            {"time": "2026-12-30T23:52:32.000002Z", "part": "system", "result": "wrong",
             "text": "Lidar: The sensor is not connected. Check its cable."},
            {"time": "2026-12-30T23:52:32.000002Z", "part": "system", "result": "not_checked",
             "text": "Servos: Unknown without servo power."},
            {"time": "2026-12-30T23:52:32.000002Z", "part": "system", "result": "ok", "text": "Camera: 0.1 s old."},
            {"time": "2026-12-30T23:52:32.000001Z", "part": "website", "text": "Ready: /run/hexodus/web/api.sock"},
        ]
    }  # fmt: skip
    # the system check is found under System, and nothing else of the web program
    only = (await page.get("logs/lines?part=system&lines=500")).json()
    assert robot.updates.got[-1] == {"t": "logs", "lines": "500", "part": "system"}
    assert {line["part"] for line in only["lines"]} == {"system"} and len(only["lines"]) == 3


async def test_older_log_lines_come_whole_and_once(robot: Robot) -> None:
    page = await robot.page()
    times = [9, 8, 7, 7, 7, 6, 5, 5, *[4] * 9, 3]
    robot.updates.lines = [(1798674752000000 + t, "camera", f"line {n}") for n, t in enumerate(times)]
    read, before = list[str](), ""
    for _ in times:
        found = (await page.get(f"logs/lines?lines=4{before and f'&before={before}'}")).json()
        read += [line["text"] for line in found["lines"]]
        if not (before := found.get("before", "")):
            break
    assert not before
    assert read == [line[2] for line in robot.updates.lines]


@pytest.mark.parametrize(
    "asks",
    ["lines=0", "lines=501", "lines=many", "part=ssh.service", "part=", "before=yesterday", "follow=1",
     "before=2026-02-31T00:00:00.000000Z", "before=1969-02-01T00:00:00.000000Z", "before=2026-12-30T23:52:32Z"],
)  # fmt: skip
async def test_a_wrong_question_for_log_lines_goes_no_farther(robot: Robot, asks: str) -> None:
    page = await robot.page()
    assert _code(await page.get(f"logs/lines?{asks}")) == "bad_message"
    assert not robot.updates.got


async def test_log_lines_are_for_a_signed_in_page_and_a_newer_host(robot: Robot) -> None:
    assert _code(await robot.client().get("logs/lines")) == "not_signed_in"
    assert _code(await robot.client(KEY).get("logs/lines")) == "not_allowed"
    page = await robot.page()
    robot.updates.answer = {"t": "result", "ok": False, "error": "bad_message"}
    answer = await page.get("logs/lines")
    assert _code(answer) == "needs_host" and "Download the logs" in answer.text
    await robot.updates.close()
    assert _code(await page.get("logs/lines")) == "not_supported"


async def test_the_check_names_what_is_wrong(robot: Robot) -> None:
    page = await robot.page()
    robot.camera.publish(b"x", clock.now())
    silent = {"code": "part_missing", "part": "lf_hip"}  # its last angle is still in the state
    robot.guard.fields = {
        "warnings": [
            silent,
            {"code": "no_tilt"},
            {"code": "motion_missing"},
            {"code": "battery_low"},
            {"code": "servo_exchanged", "part": "rr_lower"},
        ]
    }
    await until(lambda: robot.web.shared.state.warnings)
    (paths.run_dir() / "host-update").touch()
    items = {i.name: i for i in http.CheckReport.model_validate_json((await page.get("check")).content).items}
    wrong = {name for name, item in items.items() if item.ok is False}
    assert wrong - {"clock", "storage"} == {
        "joints", "tilt", "motion", "battery", "sensor_scan", "host", "calibration",
    }  # fmt: skip
    assert "Left front hip (servo 5)" in items["joints"].text and items["sensor_camera"].ok
    assert "Right rear knee (servo 14)" in items["calibration"].text
    settings.calibration_path().write_text("format = 1\n[joint.lf_hip]\nrange = [-9.0, 9.0]\n")
    robot.web.joined = settings.join()
    items = {i.name: i for i in http.CheckReport.model_validate_json((await page.get("check")).content).items}
    assert items["calibration"].ok is False and "line 3: joint.lf_hip.range" in items["calibration"].text
    settings.calibration_path().write_bytes(bytes(9))
    items = {i.name: i for i in http.CheckReport.model_validate_json((await page.get("check")).content).items}
    assert items["calibration"].ok is False and "damaged" in items["calibration"].text
    assert all(items[name].fix for name in wrong)
    await robot.guard.close()
    await until(lambda: not robot.web.shared.round)
    items = {i.name: i for i in http.CheckReport.model_validate_json((await page.get("check")).content).items}
    assert items["guard"].ok is False and "board" not in items


async def test_the_page_is_served(robot: Robot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    built = tmp_path / "page"
    (built / "assets").mkdir(parents=True)
    (built / "index.html").write_text("<!doctype html><title>x</title>")
    (built / "assets/a-1f.js").write_text("1")
    (tmp_path / "secret.txt").write_text("secret")
    monkeypatch.setattr(paths, "page_dir", lambda: built)
    client = robot.client()
    for address in ("http://robot/", "http://robot/drive", "http://robot/media/video-000001-20261231T073246Z.webm"):
        answer = await client.get(address)
        assert answer.text.startswith("<!doctype") and answer.headers["cache-control"] == "no-cache"
        assert answer.headers["content-security-policy"] == (
            "default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; frame-ancestors 'none'"
        )
    script = await client.get("http://robot/assets/a-1f.js")
    assert "javascript" in script.headers["content-type"] and "immutable" in script.headers["cache-control"]
    assert (await client.get("http://robot/manifest.webmanifest")).status_code == 404  # a release without one
    (built / "manifest.webmanifest").write_text('{"id": "/", "name": "Robot"}')
    (built / "worker.js").write_text("1")
    manifest = await client.get("http://robot/manifest.webmanifest")
    name = robot.web.info.name
    assert manifest.json() == {"id": "/", "name": name, "short_name": name}
    assert manifest.headers["content-type"] == "application/manifest+json"
    worker = await client.get("http://robot/worker.js")
    assert "javascript" in worker.headers["content-type"]
    assert {a.headers["cache-control"] for a in (manifest, worker)} == {"no-cache"}  # a new release counts at once
    odd = ("..%2fsecret.txt", "assets/%2e%2e/%2e%2e/secret.txt", "none.js", "%00", "assets/%00x")
    for address in (*odd, "api/v2/state", "api/v1/nothing"):
        assert (await client.get(f"http://robot/{address}")).status_code == 404, address
    assert (await client.get("session")).headers["cache-control"] == "no-store"


async def test_openapi_file_is_current(folders: Path) -> None:
    """If this fails: tools/dev python -m hexodus_robot.web.openapi"""
    text = openapi.text()
    assert (paths.TREE / "contracts/openapi.json").read_text(encoding="ascii") == text
    schemas = json.loads(text)["components"]["schemas"]
    of_messages = {
        name for name in HTTP if name not in ("UpdateStatus", "AskLogLines")
    }  # the latter stands in the address
    assert of_messages <= set(schemas)
    assert schemas["SessionInfo"]["required"] == ["name", "signed_in"]
    refs = {part.split('"')[0] for part in text.split("#/components/schemas/")[1:]}
    assert refs <= set(schemas)


async def test_a_flood_of_sign_ins_does_not_delay_stop(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop is answered while a password is still being checked."""
    begun, may_end, ended = threading.Event(), threading.Event(), list[bool]()

    def endless(_: str, __: str) -> bool:
        begun.set()
        ended.append(may_end.wait(HANG))
        may_end.set()  # one is enough
        return False

    monkeypatch.setattr(access, "password_fits", endless)
    program, stranger = robot.client(KEY), robot.client()
    flood = [asyncio.create_task(stranger.post("login", json={"password": "guess", "name": "x"})) for _ in range(40)]
    await until(begun.is_set)
    for _ in range(10):
        assert (await program.post("stop")).status_code == 204
    assert not ended
    may_end.set()
    await asyncio.gather(*flood)
    assert all(ended)


async def test_a_flat_battery_is_seen_by_the_shared_connection(robot: Robot) -> None:
    task = asyncio.create_task(spare_the_battery(robot.web))
    here = robot.guard.round
    await until(lambda: robot.web.shared.round > here + 2)
    assert not robot.updates.got
    robot.guard.fields = {"warnings": [{"code": "battery_flat"}]}
    await until(lambda: robot.updates.got)
    here = robot.guard.round
    await until(lambda: robot.web.shared.round > here + 5)
    assert robot.updates.got == [{"t": "power_off"}]
    task.cancel()


async def test_chimes(robot: Robot) -> None:
    page = await robot.page()
    report = http.Chimes.model_validate_json((await page.get("chimes")).content)
    rows = {row.name: row for row in report.situations}
    assert len(rows) == 6 and report.sounds
    assert rows["sleep"].chime.chime == rows["sleep"].original and rows["sleep"].chime.notes
    assert len(report.library) == 15 and all(entry.chime.notes for entry in report.library)

    assert (await page.post("chimes", json={"situation": "sleep", "chime": "off"})).status_code == 204
    report = http.Chimes.model_validate_json((await page.get("chimes")).content)
    row = next(row for row in report.situations if row.name == "sleep")
    assert row.chime.chime == "off"
    told = robot.guard.of("chime")
    assert [(line["name"], line["notes"]) for line in told] == [("sleep", [])], "it counts at once"
    for lines, _ in list(robot.guard.open.values()):
        await lines.close()  # a guard that starts again has read an older file
    await until(lambda: len(robot.guard.of("chime")) == 2)
    assert robot.guard.of("chime")[-1]["name"] == "sleep" and settings.join_and_store().owner.chimes.sleep == "off"

    for body in (
        {"situation": "nap", "chime": "off"},
        {"situation": "about_to_move", "chime": "C6:0.9"},
        {"chime": "off"},
    ):
        assert _code(await page.post("chimes", json=body)) == "bad_message"
    answer = (await page.post("chimes/check", json={"chime": "C6:0.9", "situation": "about_to_move"})).json()
    assert answer["problem"] == "This lasts 0.90 seconds, and 0.5 are the most here." and not answer["notes"]
    answer = (await page.post("chimes/check", json={"chime": "C6:0.9"})).json()
    assert answer["notes"] == [[0.0, 1047, 0.9]] and "problem" not in answer


async def test_a_chime_is_heard_on_the_robot_for_a_page_only(robot: Robot) -> None:
    page = await robot.page()
    body = {"chime": "C6:0.2 E6:0.2"}
    assert (await page.post("chimes/play", json=body)).status_code == 204
    assert robot.guard.of("try_chime")[0]["notes"] == [[0.0, 1047, 0.2], [0.22, 1319, 0.2]]
    for wrong in ("off", "C6", "-:0.5"):
        assert _code(await page.post("chimes/play", json={"chime": wrong})) == "bad_message"
    robot.guard.answers["try_chime"] = {"ok": False, "error": "busy"}
    answer = await page.post("chimes/play", json=body)
    assert _code(answer) == "busy" and "chime of its own" in answer.text
    count = len(robot.guard.of("try_chime"))
    for client in (robot.client(KEY), robot.client(ASSISTANT)):
        assert _code(await client.post("chimes/play", json=body)) == "not_allowed"
        assert _code(await client.post("chimes", json={"situation": "sleep", "chime": "off"})) == "not_allowed"
    settings.owner_path().write_text(OWNER_FILE + "sounds = false\n")
    robot.web.joined = settings.join()
    assert "sounds = false" in (await page.post("chimes/play", json=body)).text
    assert len(robot.guard.of("try_chime")) == count


async def test_a_wrong_chime_in_the_file_is_shown_and_the_robot_moves(robot: Robot) -> None:
    settings.owner_path().write_text(OWNER_FILE + "[chimes]\nsleep = 'C6'\n")
    robot.web.joined = settings.join_and_store()
    page = await robot.page()
    report = http.SettingsReport.model_validate_json((await page.get("settings")).content)
    assert not report.mistakes and [m.path for m in report.ignored] == ["chimes.sleep"]
    found = http.Chimes.model_validate_json((await page.get("chimes")).content)
    row = next(row for row in found.situations if row.name == "sleep")
    assert row.problem and "line 6" in row.problem and row.chime.chime == row.original
