"""python -m hexodus_robot.sim.pictures: serves the simulated camera where hexodus-camera is not compiled.

A package from pip has no camera program. This one does the same for color, gray and depth, without computed tables.
"""

import asyncio
import contextlib
import io
import json
import logging
import signal
import sys
from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from hexodus.wire.messages.sensors import Form, Lens, Part
from hexodus_robot import paths, settings
from hexodus_robot.robotfile import load_robot
from hexodus_robot.sim.camera import SOCKET
from hexodus_robot.transport import SensorServer, notify

AGAIN = 1.0  # seconds until a missing camera is looked for again
QUALITY = 85

log = logging.getLogger("pictures")


class Set(NamedTuple):
    taken: float
    nv12: NDArray[np.uint8]  # height * 3 / 2 rows
    depth: NDArray[np.uint16]
    lens: Lens


def color_of(nv12: NDArray[np.uint8]) -> Image.Image:
    height, width = nv12.shape[0] * 2 // 3, nv12.shape[1]
    small = nv12[height:].reshape(height // 2, width // 2, 2)
    size = (width, height)
    both = [Image.fromarray(small[:, :, i]).resize(size, Image.Resampling.BILINEAR) for i in (0, 1)]
    return Image.merge("YCbCr", (Image.fromarray(nv12[:height]), *both)).convert("RGB")


def render(picture: Set, kind: str, form: Form) -> tuple[Part, bytes]:
    height, width = picture.depth.shape
    if kind == "gray":
        data = picture.nv12[:height].tobytes()
    elif kind == "color" and form == "raw":
        data = color_of(picture.nv12).tobytes()
    elif kind == "depth" and form == "raw":
        data = picture.depth.tobytes()
    else:
        file = io.BytesIO()
        if kind == "color":
            color_of(picture.nv12).save(file, "JPEG", quality=QUALITY)
        else:
            Image.fromarray(picture.depth).save(file, "PNG", compress_level=1)
        data = file.getvalue()
    fields = {"kind": kind, "as": form, "bytes": len(data), "width": width, "height": height, "lens": picture.lens}
    return Part.model_validate(fields), data


async def _read(server: SensorServer[Set]) -> None:
    """Until the camera has gone."""
    reader, writer = await asyncio.open_unix_connection(str(paths.run_dir() / SOCKET))
    try:
        while line := await reader.readline():
            about = json.loads(line)
            width, height = about["width"], about["height"]
            color = await reader.readexactly(about["color"])
            depth = await reader.readexactly(about["depth"])
            picture = Set(
                about["taken"],
                np.frombuffer(color, np.uint8).reshape(height * 3 // 2, width),
                np.frombuffer(depth, "<u2").reshape(height, width),
                Lens(**about["lens"]),
            )
            server.publish(picture, picture.taken)
    finally:
        writer.close()


async def run() -> None:
    joined = settings.load_joined()
    sensor = next(s for s in load_robot(joined.owner.robot).sensor if "color" in s.kinds)
    kinds: dict[str, tuple[Form, ...]] = {"color": ("raw", "jpeg"), "gray": ("raw",), "depth": ("raw", "png")}
    server = SensorServer(paths.sensor_socket(sensor.socket), sensor.frame, kinds, render)
    await server.start()
    notify("READY=1")
    try:
        while True:
            if joined.owner.camera.mode == "off":
                server.fail("switched_off")
            else:
                with contextlib.suppress(OSError, asyncio.IncompleteReadError):
                    await _read(server)
                server.fail("sensor_missing", "The simulated camera is unplugged")
            await asyncio.sleep(AGAIN)
    finally:
        await server.close()


async def _main() -> None:
    task = asyncio.ensure_future(run())
    for number in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(number, task.cancel)
    with contextlib.suppress(asyncio.CancelledError):
        await task


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s", stream=sys.stderr)
    asyncio.run(_main())
