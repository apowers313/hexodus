"""The way of a newcomer, on every Python we promise: python tests/package.py

Installs the wheels of dist/ (tools/wheels) into empty environments, starts the simulator there, asks for the page, runs
the first ten lines and an own gait, and ends it as Ctrl-C does. The client alone is also tried on Python 3.11.
"""

import os
import re
import signal
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parents[1]
PYTHONS = ("3.12", "3.13", "3.14")


def run(*command: str | Path, **env: str) -> str:
    done = subprocess.run(command, capture_output=True, text=True, env=os.environ | env, timeout=300, check=False)
    if done.returncode:
        raise SystemExit(f"{' '.join(map(str, command))}\n{done.stdout}{done.stderr}")
    return done.stdout


def installed(version: str, folder: Path, *packages: str) -> Path:
    uv = ROOT / "tools/dev"
    run(uv, "uv", "venv", "--no-project", "--python", version, folder)
    run(uv, "uv", "pip", "install", "--python", folder / "bin/python", *packages)
    return folder / "bin/python"


def try_it(python: Path, folder: Path) -> None:
    os.chdir(folder)  # nothing may come from the source tree
    command = [python, "-W", "error::DeprecationWarning", "-m", "rospider_os.sim"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as process:
        assert process.stdout
        said = ""
        while "Ready." not in said:
            line = process.stdout.readline()
            assert line, f"the simulator ended: {said}"
            said += line
        try:
            env = dict(re.findall(r"export (\w+)=(\S+)", said))
            with urllib.request.urlopen(env["ROSPIDER_ADDRESS"], timeout=10) as answer:
                page = answer.read().decode()
            script = re.search(r'src="(/[^"]+\.js)"', page)
            assert script, "the page is not in the package"
            with urllib.request.urlopen(env["ROSPIDER_ADDRESS"] + script[1], timeout=10) as answer:
                assert len(answer.read()) > 50_000
            run(python, ROOT / "client/examples/first_ten_lines.py", **env)
        finally:
            process.send_signal(signal.SIGINT)
        rest = process.stdout.read()
        assert process.wait(60) == 0, rest
    assert "gait may move a robot" in run(python, "-m", "rospider_os.motion.check", "--robot", "rospider")


def main() -> int:
    robot, client = (next((ROOT / "dist").glob(f"{name}-*.whl"), None) for name in ("rospider_os", "rospider_client"))
    if not robot or not client:
        raise SystemExit("There are no packages in dist/; tools/wheels makes them.")
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        run(installed("3.11", folder / "client", str(client)), "-c", "import rospider_client")
        for version in PYTHONS:
            place = folder / version
            try_it(installed(version, place, f"{robot}[sim]", str(client)), place)
            print(f"Python {version}: installed, walked, ended")
    return 0


if __name__ == "__main__":
    sys.exit(main())
