"""Where things are: on the robot, in an installed package, and in the working tree."""

import os
from pathlib import Path

PACKAGE = Path(__file__).parent
TREE = PACKAGE.parents[1]  # the repository, when the package is used from it


def run_dir() -> Path:
    """What the host tells. In it a folder for each program that makes files, where nobody else can. In memory."""
    return Path(os.environ.get("ROSPIDER_RUN", "/run/rospider"))


def guard_socket(name: str) -> Path:
    """`web`, `ros`, `watch`, `motion` or `service`."""
    return run_dir() / "guard" / f"{name}.sock"


def web_socket() -> Path:
    """The web program for clients on the robot."""
    return run_dir() / "web/api.sock"


def recorder_socket() -> Path:
    """The recorder for the web program: pictures and videos."""
    return run_dir() / "recorder/recorder.sock"


def media_dir() -> Path:
    """Pictures and videos of the owner. The recorder writes there, the web program reads."""
    return var_dir() / "recordings/media"


def sensor_socket(name: str) -> Path:
    """The `socket` of a sensor in the robot file: lidar.sock lies in the folder sensors/lidar/."""
    return run_dir() / "sensors" / Path(name).stem / name


def etc_dir() -> Path:
    """The owner's files."""
    return Path(os.environ.get("ROSPIDER_ETC", "/etc/rospider"))


def var_dir() -> Path:
    """What the robot keeps, in a folder for each program: web/, settings/, recordings/."""
    return Path(os.environ.get("ROSPIDER_VAR", "/var/lib/rospider"))


def _data(kind: str, name: str) -> Path:
    if not name or name.startswith(".") or "/" in name or len(name) > 40:
        raise FileNotFoundError(f"{name!r} is not the name of a folder in {kind}/")
    candidates = [PACKAGE / kind / name, TREE / kind / name, TREE / "tests" / kind / name]
    if kind == "robots" and (own := os.environ.get("ROSPIDER_ROBOTS")):  # a robot file that is being written
        candidates.insert(0, Path(own) / name)
    for folder in candidates:
        if folder.is_dir():
            return folder
    raise FileNotFoundError(f"There is no folder {kind}/{name}")


def robot_dir(name: str) -> Path:
    """The folder of a robot: robot.toml, robot.json, robot.urdf."""
    return _data("robots", name)


def board_dir(name: str) -> Path:
    """The folder of a computer board: board.toml and more."""
    return _data("boards", name)


def page_dir() -> Path:
    """The built page, inside the package or from `npm run build`. It may not be there."""
    packed = PACKAGE / "page"
    return packed if packed.is_dir() else TREE / "page/dist"


def guard_program() -> Path:
    """The compiled guard: named by ROSPIDER_GUARD, inside the package, or built in the working tree."""
    given = os.environ.get("ROSPIDER_GUARD")
    candidates = [Path(given)] if given else [PACKAGE / "bin/rospider-guard", TREE / "build/dev/guard/rospider-guard"]
    for program in candidates:
        if program.is_file():
            return program
    raise FileNotFoundError(f"The guard is not built: {candidates[-1]} does not exist. Run: tools/check cpp")


def video_program() -> Path | None:
    """The compiled rospider-video: named by ROSPIDER_VIDEO, in the release, or built in the working tree."""
    given = os.environ.get("ROSPIDER_VIDEO")
    places = [Path(given)] if given else [Path("/opt/rospider/bin"), TREE / "build/dev/camera"]
    return next((p for place in places if (p := place if given else place / "rospider-video").is_file()), None)
