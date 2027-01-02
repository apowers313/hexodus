"""The robot file: robots/<name>/robot.toml, its JSON copy for the guard, and the drawing robot.urdf."""

import json
from pathlib import Path

from hexodus_robot.paths import robot_dir
from hexodus_robot.robotfile.description import Joint, Leg, PairLimit, RobotDescription, describe
from hexodus_robot.robotfile.model import RobotFile
from hexodus_robot.robotfile.shape import mounted, shape
from hexodus_robot.tomlfile import TomlFile


def load(path: Path, shown: str | None = None) -> RobotFile:
    """Reads and checks a robot.toml. Raises tomlfile.FileRefused."""
    return TomlFile(path, shown).read(RobotFile)


def load_robot(name: str) -> RobotFile:
    """The robot of that name, from the release."""
    return load(robot_dir(name) / "robot.toml", f"robots/{name}/robot.toml")


def urdf_text(name: str) -> str:
    """robot.urdf of that robot."""
    return (robot_dir(name) / "robot.urdf").read_text(encoding="utf-8")


def model_text(name: str) -> str | None:
    """model.json of that robot: what it looks like, for people. A robot can do without."""
    path = robot_dir(name) / "model.json"
    return path.read_text(encoding="utf-8") if path.is_file() else None


def as_json(robot: RobotFile, urdf: str) -> str:
    """robot.json: every value of the checked file, defaults filled in, names in pose lists written out.

    `shape` is added from robot.urdf, one line for each link: what the arm must not touch.
    """
    text = robot.model_dump_json(indent=1, exclude_none=True)
    lines = ",\n".join("  " + json.dumps(link) for link in shape(robot, urdf))
    return text.removesuffix("\n}") + (f',\n "shape": [\n{lines}\n ]' if lines else "") + "\n}\n"


__all__ = [
    "Joint",
    "Leg",
    "PairLimit",
    "RobotDescription",
    "RobotFile",
    "as_json",
    "describe",
    "load",
    "load_robot",
    "mounted",
    "urdf_text",
]
