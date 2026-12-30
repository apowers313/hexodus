"""Runs the bridge against the whole simulated robot: real guard, walking program, lidar and camera program.

tools/dev python ros/simulated.py [ARGUMENTS OF PYTEST]

The simulator runs here and ROS in the sandbox; the sockets in /dev/shm are visible to both.
"""

import subprocess
import sys

from rospider_os import paths
from rospider_os.sim.run import Simulation

INSIDE = """
cd /src/ros/rospider_bridge
export ROSPIDER_SIMULATED=$ROSPIDER_RUN ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST PYTHONPATH=/src/src:/src/client/src
. /opt/ros/lyrical/setup.sh
. /src/build/ros/install/setup.sh
ip link set lo up
exec python3 -m pytest -p no:cacheprovider test/test_simulated.py "$@"
"""


def main() -> int:
    with Simulation() as robot:
        robot.wait()
        settings = f"ROSPIDER_RUN={robot.run}"
        enter = [str(paths.TREE / "tools/sandbox/enter"), "unshare", "--net", "env", settings]
        return subprocess.run([*enter, "bash", "-c", INSIDE, "bash", *sys.argv[1:]], check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
