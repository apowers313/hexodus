"""Robots with parts missing: what is there works, and what is not is refused by name. The rest stays as it is."""

import re
from pathlib import Path

import pytest
from mcp_types import TextContent
from parts import without

from mcp import Client
from rospider_client import Refused, Robot
from rospider_os.mcp.tools import make_server
from rospider_os.sim import Simulation

pytestmark = pytest.mark.slow


@pytest.mark.parametrize(
    "parts", [("limb", "gripper", "scan", "camera"), ("limb", "gripper"), ("gripper",), ("scan",), ("camera",)]
)
async def test_what_is_there_works(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, parts: tuple[str, ...]) -> None:
    has = {"limb", "gripper", "scan", "camera"} - set(parts) - ({"camera"} if "limb" in parts else set())
    with Simulation(without(tmp_path / "partial", *parts)) as simulation:
        simulation.wait()
        with Robot(simulation.address, simulation.key) as robot, robot.control("partial") as c:
            c.arm()
            c.stand()
            assert c.walk(forward=0.1, seconds=2).estimated[0] == pytest.approx(0.2, abs=0.06)
            c.pose(roll=0.05)
            assert ("joints" in robot.description.actions, "gripper" in robot.description.actions) == (
                "limb" in has or "gripper" in has,
                "gripper" in has,
            )
            for part, use in {
                "limb": lambda: c.move_joints({"limb_yaw": 0.2}, seconds=1),
                "gripper": lambda: c.gripper(1),
                "scan": lambda: robot.lidar.scan(),
                "camera": lambda: robot.camera.frame(),
            }.items():
                if part in has:
                    use()
                else:
                    with pytest.raises(Refused) as refused:
                        use()
                    assert refused.value.code == "not_supported"
            c.lie_down()
            assert robot.state().warnings == ()
        monkeypatch.setenv("ROSPIDER_ADDRESS", simulation.address)
        monkeypatch.setenv("ROSPIDER_KEY", simulation.key)
        async with Client(make_server()) as assistant:
            for tool, part, missing in (("look_around", "scan", "no lidar"), ("take_picture", "camera", "no camera")):
                result = await assistant.call_tool(tool, {})
                text = "\n".join(p.text for p in result.content if isinstance(p, TextContent))
                assert bool(re.search(missing, text)) is (part not in has), text
