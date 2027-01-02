"""The way of a newcomer, on every Python we promise: python tests/package.py

Installs the wheels of dist/ (tools/wheels) into empty environments: the library alone, where every module of it must
load, then both. There it starts the simulator, asks for the page, runs the first ten lines, the tools of the assistant
and the check of a gait, and ends it as Ctrl-C does.
"""

import os
import re
import signal
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "client/tests"))
from patience import HANG

# A run that a shell started in the background ignores Ctrl-C, and so would the simulator: it would never end.
signal.signal(signal.SIGINT, signal.default_int_handler)

ROOT = Path(__file__).parents[1]
CLOCK = ROOT / "build/dev/tests/simulated_time/simulated-time"  # tests/simulated_time/README.md
PYTHONS = ("3.12", "3.13", "3.14")


def run(*command: str | Path, **env: str) -> str:
    done = subprocess.run(
        command, stdin=subprocess.DEVNULL, capture_output=True, text=True, env=os.environ | env, timeout=HANG
    )
    if done.returncode:
        raise SystemExit(f"{' '.join(map(str, command))}\n{done.stdout}{done.stderr}")
    return done.stdout


def installed(version: str, folder: Path, *packages: str) -> Path:
    uv = ROOT / "tools/dev"
    run(uv, "uv", "venv", "--no-project", "--python", version, folder)
    run(uv, "uv", "pip", "install", "--python", folder / "bin/python", *packages)
    return folder / "bin/python"


def library_alone(python: Path) -> None:
    """Every module of the library, without our programs."""
    code = (
        "import hexodus, importlib, pkgutil\n"
        "for module in pkgutil.walk_packages(hexodus.__path__, 'hexodus.'):\n"
        "    print(importlib.import_module(module.name).__name__)"
    )
    assert "hexodus.wire.messages.guard" in run(python, "-I", "-c", code)


def try_it(python: Path, folder: Path) -> None:
    os.chdir(folder)  # nothing may come from the source tree
    command = [python, "-W", "error::DeprecationWarning", "-m", "hexodus_robot.sim"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as process:
        assert process.stdout
        said = ""
        while "Ready." not in said:
            line = process.stdout.readline()
            assert line, f"the simulator ended: {said}"
            said += line
        try:
            env = dict(re.findall(r"export (\w+)=(\S+)", said))
            with urllib.request.urlopen(env["HEXODUS_ADDRESS"], timeout=HANG) as answer:
                page = answer.read().decode()
            script = re.search(r'src="(/[^"]+\.js)"', page)
            assert script, "the page is not in the package"
            with urllib.request.urlopen(env["HEXODUS_ADDRESS"] + script[1], timeout=HANG) as answer:
                assert len(answer.read()) > 50_000
            run(python, ROOT / "client/examples/first_ten_lines.py", **env)
            run(python, "-m", "hexodus_robot.mcp", **env)  # nobody speaks to it, so it ends at once
        finally:
            process.send_signal(signal.SIGINT)
        rest = process.stdout.read()
        assert process.wait(HANG) == 0, rest
    assert "gait may move a robot" in run(python, "-m", "hexodus_robot.motion.check", "--robot", "rospider")


def main() -> int:
    if len(sys.argv) > 1:  # below the clock
        try_it(*map(Path, sys.argv[1:]))
        return 0
    robot, client = (next((ROOT / "dist").glob(f"{name}-*.whl"), None) for name in ("hexodus_robot", "hexodus"))
    if not robot or not client:
        raise SystemExit("There are no packages in dist/; tools/wheels makes them.")
    os.environ.pop("PYTHONPATH", None)  # the source tree, from tools/dev: it would hide what the packages lack
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        for version in PYTHONS:
            place = folder / version
            library_alone(installed(version, folder / f"{version}-library", str(client)))
            python = installed(version, place, f"{robot}[sim]", str(client))
            # The simulated robot and who speaks to it have a clock that waits for both, however busy this computer is.
            run(CLOCK, sys.executable, Path(__file__).resolve(), python, place)
            print(f"Python {version}: installed, walked, ended")
    return 0


if __name__ == "__main__":
    sys.exit(main())
