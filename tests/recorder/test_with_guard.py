"""The recorder beside the real guard and the real lidar program, on the simulated robot."""

import json
from pathlib import Path
from typing import Any

import pytest
from mcap.reader import make_reader

from hexodus.wire.lines import BlockingLines
from hexodus_robot import paths
from hexodus_robot.sim import Simulation
from hexodus_robot.sim.lidar import NEAREST
from patience import HANG, pause, until


def _built() -> bool:
    try:
        return paths.guard_program().is_file()
    except FileNotFoundError:
        return False


pytestmark = pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")


def arm(robot: Simulation) -> BlockingLines:
    """As a ROS program would. Control ends with the connection."""
    lines = BlockingLines(robot.run / "guard/ros.sock")

    def ask(t: str, **more: Any) -> dict[str, Any]:
        lines.send(json.dumps({"t": t, "v": 1, "id": 1, "seen": robot.witness.state["round"]} | more).encode() + b"\n")
        while heard := lines.wait(HANG):
            for line in heard:
                answer = json.loads(line)
                if answer["t"] == "result":
                    assert answer["ok"], answer
                    return answer
        raise AssertionError("the guard says nothing")

    lines.send(b'{"t":"hello","v":1,"name":"test","state":false}\n')
    ask("arm", lease=ask("take")["lease"])
    return lines


def read(folder: Path) -> dict[str, list[dict[str, Any]]]:
    found: dict[str, list[dict[str, Any]]] = {}
    for path in sorted(folder.glob("*.mcap")):
        with path.open("rb") as file:
            for _, channel, message in make_reader(file).iter_messages():
                found.setdefault(channel.topic, []).append(json.loads(message.data))
    return found


def test_a_fault_of_the_real_guard_and_a_killed_recorder() -> None:
    with Simulation(programs={"guard", "motion", "lidar", "recorder"}) as robot:
        folder = robot.folder / "var/recordings"
        until(lambda: any(folder.glob("*.mcap")) or robot.programs["recorder"].pid)
        pause(robot.witness, 2)
        lines = arm(robot)
        until(lambda: robot.witness.state["force"] == "holding")
        begun = robot.witness.state["round"]
        until(lambda: robot.witness.state["round"] > begun + 150)
        robot.hardware.fault("board-silent")
        until(lambda: robot.witness.state["status"] == "not_known")
        robot.hardware.clear("board-silent")  # only now can the guard stop anything, and does
        until(lambda: any((folder / "faults").iterdir()))
        lines.close()
        [fault] = (folder / "faults").iterdir()
        pause(robot.witness, 1)

        before = robot.programs["recorder"].starts
        robot.kill("recorder")  # in the middle of a file
        until(lambda: robot.programs["recorder"].starts > before)
        until(lambda: "were saved" in (robot.logs / "recorder.log").read_text())
        found = read(fault)
        assert robot.witness.events, "the witness heard nothing"
        stopped = [e for e in found["/event"] if e["what"] == "stopped"]
        assert [e["by"]["kind"] for e in stopped] == ["guard"]
        assert fault.name.endswith(f"-{stopped[0]['reason']}")
        assert len(found["/hello"][0]["joints"]) == 24
        rounds = [s["round"] for s in found["/state"]]
        assert len(rounds) > 120
        assert rounds == list(range(rounds[0], rounds[0] + len(rounds)))  # none is missing, none is there twice
        assert {"ready", "not_known", "stopped"} <= {s["status"] for s in found["/state"]}
        assert len(found["/scan"]) > len(rounds) / 10  # one comes with every third round
        ranges = found["/scan"][0]["ranges"]
        assert ranges[0] is ranges[-1] is None  # straight behind, where the lidar sees only the robot
        assert min(r for r in ranges if r) >= NEAREST  # while it lies, a leg is 6 cm away
        log = (robot.logs / "recorder.log").read_text()
        assert "not understood" not in log
        assert "Traceback" not in log
