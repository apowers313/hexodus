"""MuJoCo, the physics engine. It brings types for a part of itself only, so here it is untyped as a whole."""

import importlib
import os
from typing import Any

os.environ.setdefault("MUJOCO_GL", "egl")  # draws without a screen; "osmesa" does it without a graphics card
try:
    mujoco: Any = importlib.import_module("mujoco")
except ModuleNotFoundError:
    raise ModuleNotFoundError(
        "The simulated body needs MuJoCo: pip install 'hexodus-robot[sim]'. Or start with --no-physics."
    ) from None
