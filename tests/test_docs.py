"""The programs in the tutorials and how-to pages run as they are printed there. The ROS one: ros/simulated.py."""

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from patience import HANG, until
from rospider_host import setupfile
from rospider_os import errors
from rospider_os.paths import TREE
from rospider_os.sim.run import Simulation

BLOCK = re.compile(r"^```\w+ (\S+)\n(.*?)^```", re.MULTILINE | re.DOTALL)


def blocks(page: str) -> dict[str, str]:
    """The code of a page by the name behind the language."""
    return dict(BLOCK.findall((TREE / "docs" / page).read_text(encoding="utf-8")))


def run(folder: Path, env: dict[str, str], *arguments: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, *arguments]
    return subprocess.run(command, cwd=folder, env=os.environ | env, capture_output=True, text=True, timeout=HANG)


@pytest.mark.slow
def test_first_programs_in_python(tmp_path: Path) -> None:
    programs = blocks("tutorials/python.md")
    with Simulation() as robot:
        for name in ("walk.py", "approach.py"):
            (tmp_path / name).write_text(programs[name])
            done = run(tmp_path, robot.env, name)
            assert done.returncode == 0, done.stdout + done.stderr
            assert robot.witness.state["posture"] == "lying"
            if name == "walk.py":
                walked = float(done.stdout.split()[1])
                assert 0.4 < walked < 0.55
                assert (tmp_path / "view.jpg").stat().st_size > 1000
            else:
                *_, last = re.findall(r"free ahead: (\S+)", done.stdout)
                assert 0.3 < float(last) < 0.5


@pytest.mark.slow
def test_own_gait(tmp_path: Path) -> None:
    code = blocks("tutorials/own-gait.md")
    lean, hasty = tmp_path / "lean", tmp_path / "hasty"
    for folder in (lean, hasty):
        folder.mkdir()
    (lean / "__init__.py").write_text(code["lean/__init__.py"])
    ours = (TREE / "src/rospider_os/motion/legged.py").read_text(encoding="utf-8")
    changed, times = re.subn(r"^SHARES = .*$", code["shares"].strip(), ours, flags=re.MULTILINE)
    assert times == 1
    (hasty / "__init__.py").write_text(changed)
    check = ("-m", "rospider_os.motion.check")
    good, bad = (run(tmp_path, {}, *check, name, "--robot", "rospider") for name in ("lean", "hasty"))
    assert good.stdout.startswith("This gait may move a robot.\n"), good.stderr
    assert bad.returncode == 1 and "does not walk that way" in bad.stderr

    program = """
import time
from hexodus import Robot
with Robot() as robot, robot.control("curve") as c:
    c.arm()
    c.stand()
    for turn in (0.3, -0.3):
        end = robot.state().round + 120
        while robot.state().round < end:
            c.drive(forward=0.05, turn=turn)
            time.sleep(0.1)
        print(robot.state().tilt[0])
    c.lie_down()
"""
    with Simulation(gait=lean) as robot:
        done = run(tmp_path, robot.env, "-c", program)
        assert not done.returncode, done.stderr
    left, right = map(float, done.stdout.split())
    assert left < -0.05 and right > 0.05, "it does not lean into the curve"


@pytest.mark.slow
def test_new_sensor(tmp_path: Path) -> None:
    code = blocks("how-to/new-sensor.md")
    for name in ("air.py", "read_air.py"):
        (tmp_path / name).write_text(code[name])
    drawn = TREE / "robots/rospider"
    (tmp_path / "robot.urdf").write_bytes((drawn / "robot.urdf").read_bytes())
    (tmp_path / "robot.toml").write_text((drawn / "robot.toml").read_text(encoding="utf-8") + code["robot.toml"])
    with Simulation(tmp_path / "robot.toml", physics=False) as robot:
        sensor = subprocess.Popen([sys.executable, "air.py"], cwd=tmp_path, env=os.environ | robot.env)
        try:
            until(lambda: list((robot.run / "sensors").rglob("air*.sock")) or sensor.poll())
            done = run(tmp_path, robot.env, "read_air.py")
        finally:
            sensor.terminate()
            sensor.wait(HANG)
    assert re.fullmatch(r"2\d\.\d C, measured \d\.\d s ago\n", done.stdout), done.stderr


@pytest.mark.skipif(not (shutil.which("nvcc") and shutil.which("nvidia-smi")), reason="no NVIDIA card here")
def test_own_code_on_the_graphics_processor(tmp_path: Path) -> None:
    page = "how-to/own-gpu-code.md"
    (tmp_path / "mine.cu").write_text(blocks(page)["mine.cu"])
    commands = re.findall(r"^nvcc .*$", (TREE / "docs" / page).read_text(encoding="utf-8"), re.MULTILINE)
    assert len(commands) == 2
    subprocess.run(commands[0].split(), cwd=tmp_path, check=True, capture_output=True)
    library = ctypes.CDLL(str(tmp_path / "libmine_cuda.so"))
    library.extract.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    picture = np.random.default_rng(1).integers(0, 256, (400, 640), dtype=np.uint8)
    assert library.extract(picture.ctypes.data, 640, 400) == (picture > 200).sum()


def test_the_setup_file_on_the_page_is_accepted() -> None:
    setup, _ = setupfile.read(blocks("how-to/setup-file.md")["setup.toml"].encode())
    assert setup.web_server is None and setup.wifi


def test_every_example_named_on_a_page_is_there_and_the_index_knows_every_page() -> None:
    index = (TREE / "docs/README.md").read_text(encoding="utf-8")
    pages = [p for folder in ("tutorials", "how-to", "reference") for p in (TREE / "docs" / folder).glob("*.md")]
    assert not [str(p) for p in pages if f"({p.parent.name}/{p.name})" not in index]
    assert f"{len(list((TREE / 'client/examples').glob('*.py')))} examples" in index


def test_safety_page_names_what_exists() -> None:
    """Each code in it is one of ours, each reason to stop or lie down is in it, and the numbers are the robot's."""
    page = (TREE / "SAFETY.md").read_text(encoding="utf-8")
    named = set(re.findall(r"`([a-z_0-9]+)`", page))
    assert named <= errors.REASONS.keys() | errors.WARNINGS.keys(), "SAFETY.md names a code that does not exist"
    reasons = list(errors.REASONS)
    by_itself = {*reasons[reasons.index("joint_blocked") : reasons.index("silent")]}
    by_itself |= {*reasons[reasons.index("nobody") : reasons.index("allowed")]}
    assert by_itself <= named, "SAFETY.md leaves out a reason to stop or to lie down"
    robot = json.loads((TREE / "robots/rospider/robot.json").read_text(encoding="utf-8"))
    power = robot["power"]["lipo-3s"]
    for value in (power["refuse_walk"], power["lie_down"], power["unlock"]):
        assert f"{value:.1f} V" in page
    assert f"{round(robot['body']['max_tilt'] * 57.2958)} degrees" in page
    for joint in robot["joint"]:
        for value in joint["temperature"].values():
            assert f"{value:.0f} C" in page


def test_the_setup_file_as_delivered_holds_every_name() -> None:
    """The reference shows this file and nothing else."""
    text = (TREE / "host/setup.toml").read_text(encoding="utf-8")
    assert not [name for name in setupfile.KNOWN | setupfile.KNOWN_WIFI if not re.search(rf"^\W*{name}\b", text, re.M)]
