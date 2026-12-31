"""The simulated camera: pictures of the world for `rospider-camera --source simulated` (format: README.md)."""

import contextlib
import json
import logging
import select
import socket
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from rospider_os import clock
from rospider_os.sim.engine import mujoco
from rospider_os.sim.world import FOCAL, HEIGHT, WIDTH, World

log = logging.getLogger("simulator")

SOCKET = "camera-sim.sock"
NEAREST, FARTHEST = 0.15, 4.0  # meters; the ROSpider's camera gives nothing outside of these
LENS = {"fx": FOCAL, "fy": FOCAL, "cx": (WIDTH - 1) / 2, "cy": (HEIGHT - 1) / 2, "distortion": [0.0] * 5}

Bytes = NDArray[np.uint8]


class View(NamedTuple):
    color: Bytes  # height x width x 3
    depth: NDArray[np.uint16]  # height x width, millimeters


class Eye:
    """Draws what one camera of the world sees. Belongs to the thread that made it."""

    def __init__(self, world: World, camera: str, lock: AbstractContextManager[object]) -> None:
        self._world, self._camera, self._lock = world, camera, lock
        self._data = mujoco.MjData(world.model)
        self._renderer = mujoco.Renderer(world.model, HEIGHT, WIDTH)

    def look(self) -> tuple[float, View]:
        with self._lock:
            taken = clock.now()
            mujoco.mj_copyData(self._data, self._world.model, self._world.data)
        renderer = self._renderer
        renderer.update_scene(self._data, self._camera)
        color = renderer.render().copy()
        renderer.enable_depth_rendering()
        meters = renderer.render()
        renderer.disable_depth_rendering()
        known = (meters >= NEAREST) & (meters <= FARTHEST)
        return taken, View(color, (np.where(known, meters, 0) * 1000).astype("<u2"))

    def close(self) -> None:
        self._renderer.close()


def nv12(color: Bytes) -> bytes:
    """Brightness of every pixel, then Cb and Cr of every four, full range: as the camera delivers it."""
    y, cb, cr = Image.fromarray(color).convert("YCbCr").split()
    return y.tobytes() + np.stack((np.asarray(cb.reduce(2)), np.asarray(cr.reduce(2))), axis=-1).tobytes()


class Camera:
    """Serves one reader at a time while it is connected."""

    def __init__(
        self, world: World, camera: str, folder: Path, rate: float, lock: AbstractContextManager[object]
    ) -> None:
        self._make: Callable[[], Eye] = lambda: Eye(world, camera, lock)
        self._path, self._every = folder / SOCKET, 1 / rate
        self._end = threading.Event()
        self._works = threading.Event()
        self._works.set()
        self.error = ""  # why there are no pictures on this computer
        self._thread = threading.Thread(target=self._run, name="camera", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def work(self, on: bool) -> None:
        """False: the plug is pulled."""
        if on:
            self._works.set()
        else:
            self._works.clear()

    def close(self) -> None:
        self._end.set()
        self._thread.join()

    def _run(self) -> None:
        eye: Eye | None = None
        try:
            while not self._end.wait(0.05):
                if self._works.is_set():
                    eye = self._listen(eye)
        except Exception as problem:  # no EGL on this computer, for example. The robot does without a camera.
            self.error = (
                f"The simulated camera cannot draw on this computer: {problem}. "
                "Set MUJOCO_GL=osmesa to draw without a graphics card (needs the library OSMesa)."
            )
            log.error(self.error)
        finally:
            self._path.unlink(missing_ok=True)
            if eye:
                eye.close()

    def _listen(self, eye: Eye | None) -> Eye | None:
        """Until the camera is unplugged or the simulator ends."""
        self._path.unlink(missing_ok=True)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(self._path))
            listener.listen(1)
            while self._on():
                if not select.select([listener], [], [], 0.1)[0]:
                    continue
                reader, _ = listener.accept()
                with reader:
                    eye = eye or self._make()
                    with contextlib.suppress(OSError):  # the reader has gone
                        self._serve(reader, eye)
        self._path.unlink(missing_ok=True)
        return eye

    def _on(self) -> bool:
        return self._works.is_set() and not self._end.is_set()

    def _serve(self, reader: socket.socket, eye: Eye) -> None:
        reader.settimeout(5.0)
        due = clock.now()
        while self._on():
            taken, view = eye.look()
            color, depth = nv12(view.color), view.depth.tobytes()
            about = {"taken": round(taken, 6), "width": WIDTH, "height": HEIGHT}
            line = json.dumps(about | {"color": len(color), "depth": len(depth), "lens": LENS})
            reader.sendall(line.encode() + b"\n" + color + depth)
            due = max(due + self._every, clock.now())
            if select.select([reader], [], [], max(0.0, due - clock.now()))[0]:
                return  # a reader never sends: it has closed
