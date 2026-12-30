"""Fifty sets of color and depth in the folder "recording". It moves nothing.

`rospider-camera --source recorded --path recording` plays them again and again, as if a camera sent them."""

import json
from pathlib import Path

import numpy as np

from rospider_client import Robot

folder = Path("recording")
folder.mkdir()  # an older recording is not written over
with Robot() as robot:
    taken: list[float] = []
    lens = {}
    for frame in robot.camera.frames("color", "depth"):
        name = folder / f"{len(taken):06}"
        frame.save(f"{name}.jpg")
        millimeters = np.rint(np.nan_to_num(frame.depth) * 1000).astype("<u2")  # 0: no value
        Path(f"{name}.depth").write_bytes(millimeters.tobytes())
        taken.append(frame.taken)
        lens = frame.lens["color"]._asdict()
        if len(taken) == 50:
            break
rate = (len(taken) - 1) / (taken[-1] - taken[0])
about = {"format": 1, "rate": min(rate, 60), "lens": lens}
(folder / "recording.json").write_text(json.dumps(about), encoding="utf-8")
