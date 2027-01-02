"""Judge and update service of the host, asking the real programs of the release on the simulated robot."""

import json
import socket
import threading
from pathlib import Path
from typing import Any

import pytest
from tests.host.conftest import Computer
from tests.host.test_releases import add, make_release, result

from hexodus.wire.lines import BlockingLines
from hexodus_host import trial, update
from hexodus_host.files import read_json
from hexodus_robot import __version__, paths
from hexodus_robot.sim import Simulation
from patience import HANG, until


def _built() -> bool:
    try:
        return paths.guard_program().is_file()
    except FileNotFoundError:
        return False


pytestmark = pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")


def arm(run: Path) -> tuple[BlockingLines, str]:
    """As a ROS program would. Returns why it was refused, or nothing. Control ends with the connection."""
    lines = BlockingLines(run / "guard/ros.sock")
    state: dict[str, Any] = {}

    def answer(kind: str, found: dict[str, Any]) -> dict[str, Any]:
        while heard := lines.wait(HANG):
            for line in heard:
                message = json.loads(line)
                if message["t"] == "state":
                    state.update(message)
                if message["t"] == kind:
                    return found | message
        raise AssertionError("the guard says nothing")

    lines.send(b'{"t":"hello","v":1,"name":"test"}\n')
    answer("state", {})
    lines.send(json.dumps({"t": "take", "v": 1, "id": 1, "seen": state["round"]}).encode() + b"\n")
    taken = answer("result", {})
    if not taken["ok"]:
        return lines, taken["error"]
    arming = {"t": "arm", "v": 1, "id": 2, "seen": state["round"], "lease": taken["lease"]}
    lines.send(json.dumps(arming).encode() + b"\n")
    return lines, answer("result", {}).get("error", "")


def test_the_real_programs_pass_the_check_and_the_real_guard_holds_the_lock(computer: Computer) -> None:
    place = computer.place
    found = add(computer, "0.0.1")
    with Simulation() as robot:
        place.run = robot.run
        description = paths.robot_dir("rospider") / "robot.json"
        (robot.run / "settings/robot.json").write_bytes(description.read_bytes())
        trial.remember_sensors(place)
        before = json.loads((place.host_var / "sensors.json").read_text())["present"]
        assert before  # the simulated robot has a camera or a lidar
        assert trial.check(place, __version__, before) == ""
        assert __version__ in trial.check(place, "99.0.0", before)

        # On trial it does not arm. Once it is the good one it does, without a new start.
        found.add(make_release(computer.root / "made", "0.0.2"))
        found.try_out("0.0.2")
        lines, error = arm(robot.run)
        lines.close()
        assert error == "on_trial"
        found.accept()
        lines, error = arm(robot.run)
        assert error == ""
        # With force in its legs nothing is exchanged.
        assert result(computer, {"t": "restart"}).error == "motors_on"
        lines.close()


def test_after_a_shutdown_was_accepted_nobody_arms_until_the_guard_has_ended(
    computer: Computer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(update, "OFF_BEGINS", 1)  # a minute of a simulated robot costs minutes on a busy computer
    add(computer, "0.0.1")
    asked = computer.root / "asked"
    (computer.root / "tools/systemctl").write_text(
        f'#!/bin/sh\n[ "$1" != is-system-running ] || {{ echo stopping; touch {asked}; }}\n'
    )
    with Simulation(physics=False, programs={"guard"}) as robot:  # only the guard is asked
        computer.place.run = robot.run
        ours, theirs = socket.socketpair()
        service = threading.Thread(target=update.Service(computer.place, theirs).serve)
        with ours, theirs, ours.makefile("rb") as answer:
            ours.sendall(b'{"t":"power_off"}\n')
            service.start()
            assert json.loads(answer.readline())["ok"]
            until(asked.exists)  # the order was queued long ago, and the computer still works
            lines, error = arm(robot.run)
            lines.close()
            assert error == "busy"
            assert service.is_alive()
    service.join(HANG)  # the guard has ended, and with it the service
    assert not service.is_alive()
    assert "power_off" not in json.dumps(read_json(computer.place.host_var / "last.json"))
