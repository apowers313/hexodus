"""Draws what a camera of the simulated world sees, in a process of its own.

Without a graphics card a picture takes tens of milliseconds, and in the simulator's own process the control board and
the servos would stand still meanwhile. `python -m hexodus_robot.sim.eye FD` is that process. It ends when its other
side goes.
"""

import contextlib
import os
import signal
import socket
import subprocess
import sys
from contextlib import AbstractContextManager
from multiprocessing.connection import Connection
from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray

from hexodus.wire import clock
from hexodus_robot.sim.engine import mujoco
from hexodus_robot.sim.world import HEIGHT, WIDTH, World

NEAREST, FARTHEST = 0.15, 4.0  # meters; the ROSpider's camera gives nothing outside of these
STATE = mujoco.mjtState.mjSTATE_INTEGRATION


class View(NamedTuple):
    color: NDArray[np.uint8]  # height x width x 3
    depth: NDArray[np.uint16]  # height x width, millimeters


class Eye:
    """The simulator's side: asks for one picture after the other."""

    def __init__(self, world: World, camera: str, lock: AbstractContextManager[object]) -> None:
        self._world, self._lock = world, lock
        self._state = np.zeros(mujoco.mj_stateSize(world.model, STATE))
        ours, theirs = socket.socketpair()
        with theirs:
            command = [sys.executable, "-m", __name__, str(theirs.fileno())]
            self._process = subprocess.Popen(command, pass_fds=[theirs.fileno()])
        self._line = Connection(ours.detach())
        try:
            self._line.send((world.model, camera))
            self._answer()
        except BaseException:
            self.close()
            raise

    def look(self) -> tuple[float, View]:
        with self._lock:
            taken = clock.now()
            mujoco.mj_getState(self._world.model, self._world.data, self._state, STATE)
        self._line.send(self._state)
        view = self._answer()
        assert isinstance(view, View)
        return taken, view

    def close(self) -> None:
        self._line.close()
        self._process.wait()

    def _answer(self) -> object:
        try:
            answer = self._line.recv()
        except EOFError:
            raise RuntimeError("the program that draws has ended") from None
        if isinstance(answer, str):
            raise RuntimeError(answer)
        return answer


def draw(line: Connection) -> None:
    model, camera = line.recv()
    data, renderer = mujoco.MjData(model), mujoco.Renderer(model, HEIGHT, WIDTH)
    line.send(None)
    while True:
        mujoco.mj_setState(model, data, line.recv(), STATE)
        mujoco.mj_forward(model, data)
        renderer.update_scene(data, camera)
        color = renderer.render().copy()
        renderer.enable_depth_rendering()
        meters = renderer.render()
        renderer.disable_depth_rendering()
        known = (meters >= NEAREST) & (meters <= FARTHEST)
        line.send(View(color, (np.where(known, meters, 0) * 1000).astype("<u2")))


def main() -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl-C is for the simulator, which then closes the line
    os.nice(10)
    with Connection(int(sys.argv[1])) as line, contextlib.suppress(EOFError, BrokenPipeError, ConnectionResetError):
        try:
            draw(line)
        except (EOFError, OSError):
            raise
        except Exception as problem:  # no EGL on this computer, for example
            line.send(str(problem))


if __name__ == "__main__":
    # Under its own name, so that both sides mean the same View.
    from hexodus_robot.sim import eye

    eye.main()
