"""Finds the class Body that a name stands for: ours, or one in the owner's folder of gaits."""

import importlib.util
import sys
from pathlib import Path

from hexodus_robot import paths
from hexodus_robot.motion import legged
from hexodus_robot.motion.interface import Body

OURS = "legged"


class GaitMissing(Exception):
    """There is no such gait, or it has no class Body."""


def load(name: str) -> type[Body]:
    """The gait of the setting `motion.program`. Errors in an own gait come through as they are."""
    return legged.Body if name == OURS else load_folder(paths.etc_dir() / "gaits" / name)


def load_folder(folder: Path) -> type[Body]:
    file = folder / "__init__.py"
    if not file.is_file():
        raise GaitMissing(f"There is no gait in {folder}: it has no file __init__.py")
    # A package of its own name, so that it may have more files: from .steps import ...
    spec = importlib.util.spec_from_file_location("own_gait", file, submodule_search_locations=[str(folder)])
    if spec is None or spec.loader is None:
        raise GaitMissing(f"{file} cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules["own_gait"] = module
    spec.loader.exec_module(module)
    body = getattr(module, "Body", None)
    if not isinstance(body, type):
        raise GaitMissing(f"{file} has no class Body")
    return body
