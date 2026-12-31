"""The simulated camera on a computer that cannot draw."""

import socket
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from rospider_os.sim import camera


def test_without_graphics_a_reader_is_sent_away(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_graphics(*_: Any) -> None:
        raise ImportError("no EGL library")

    monkeypatch.setattr(camera, "Eye", no_graphics)
    # The camera never looks at the world here.
    seen = camera.Camera(None, "camera", tmp_path, 10, threading.Lock())  # type: ignore[arg-type]
    seen.start()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as reader:
        reader.settimeout(5)
        while reader.connect_ex(str(tmp_path / camera.SOCKET)):  # the file is there a moment before anybody listens
            time.sleep(0.01)
        assert reader.recv(1) == b""
    seen.close()
    assert "no EGL library" in seen.error
