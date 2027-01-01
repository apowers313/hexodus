"""Runs the bridge against the whole simulated robot: real guard, walking program, lidar and camera program. Then once
more against one that lacks limb, gripper and camera.

tools/dev python ros/simulated.py [ARGUMENTS OF PYTEST]

The simulator runs here and ROS in the sandbox; the folder in /dev/shm with the sockets is visible to both.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from rospider_os import paths
from rospider_os.sim.run import Simulation

sys.path.append(str(paths.TREE / "tests/robots"))
from parts import without

INSIDE = """
cd /src/ros/hexodus_bridge
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST PYTHONPATH=/src/src:/src/client/src
. /opt/ros/lyrical/setup.sh
. /src/build/ros/install/setup.sh
ip link set lo up
# Its own memory: what killed programs of ROS leave there would fill that of this computer. Only the robot is in both.
mount --bind "$HEXODUS_RUN" /mnt
mount -t tmpfs tmpfs /dev/shm
mkdir "$HEXODUS_RUN"
mount --bind /mnt "$HEXODUS_RUN"
exec python3 -m pytest -p no:cacheprovider "$@"
"""


def test(robot: Simulation, file: str, *settings: str) -> int:
    with robot:
        robot.wait()
        enter = [str(paths.TREE / "tools/sandbox/enter"), "unshare", "--net", "env", f"HEXODUS_RUN={robot.run}"]
        command = [*enter, *settings, "bash", "-c", INSIDE, "bash", f"test/{file}", *sys.argv[1:]]
        return subprocess.run(command, check=False, env=os.environ | {"SHARED": str(robot.run)}).returncode


def main() -> int:
    whole = Simulation()
    failed = test(whole, "test_simulated.py", f"HEXODUS_SIMULATED={whole.run}")
    with tempfile.TemporaryDirectory(dir=paths.TREE / "build/ros") as name:  # the sandbox sees this folder as well
        folder = Path(name)
        robots = f"/src/{folder.relative_to(paths.TREE)}/robots"
        lacking = Simulation(without(folder / "drawn", "limb", "gripper"), folder=folder)
        return failed | test(lacking, "test_parts_missing.py", f"HEXODUS_ROBOTS={robots}", "HEXODUS_PARTS_MISSING=yes")


if __name__ == "__main__":
    sys.exit(main())
