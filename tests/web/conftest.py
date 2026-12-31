"""The web program in this process, between real clients and small stand-ins."""

import asyncio
import hashlib
from collections.abc import AsyncIterator
from contextlib import suppress
from pathlib import Path

import pytest
from tests.web.fakes import ASSISTANT, KEY, OWNER_FILE, PASSWORD, Guard, Robot, UpdateService, until

from patience import HANG
from rospider_os import paths, settings
from rospider_os.messages.sensors import Form, Part
from rospider_os.transport import SensorServer
from rospider_os.web import sensors
from rospider_os.web.__main__ import make_server
from rospider_os.web.access import hash_password
from rospider_os.web.app import Web
from rospider_os.web.door import local_listener


@pytest.fixture
def folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("run", "etc/secrets/web", "var/web"):
        (tmp_path / name).mkdir(parents=True)
    for name in ("run", "etc", "var"):
        monkeypatch.setenv(f"ROSPIDER_{name.upper()}", str(tmp_path / name))
    (tmp_path / "etc/robot.toml").write_text(OWNER_FILE)
    return tmp_path


@pytest.fixture(scope="session")
def password_line() -> str:
    return hash_password(PASSWORD)


@pytest.fixture
def secrets(folders: Path, password_line: str) -> Path:
    folder = folders / "etc/secrets/web"
    (folder / "password").write_text(password_line + "\n")
    (folder / "program-key").write_text(hashlib.sha256(KEY.encode()).hexdigest() + "\n")
    (folder / "assistant-key").write_text(hashlib.sha256(ASSISTANT.encode()).hexdigest() + "\n")
    return folder


def _picture(item: bytes, kind: str, form: Form) -> tuple[Part, bytes]:
    data = item + f" {kind} {form}".encode()
    return Part.model_validate({"kind": kind, "as": form, "bytes": len(data), "width": 2, "height": 2}), data


@pytest.fixture
async def robot(secrets: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Robot]:
    monkeypatch.setattr(sensors, "FIRST_WAIT_MS", 200)
    joined = settings.join_and_store()
    guard, updates = Guard(list(joined.joint)), UpdateService()
    kinds: dict[str, tuple[Form, ...]] = {"color": ("raw", "jpeg"), "gray": ("raw",), "depth": ("raw", "png")}
    camera = SensorServer[bytes](paths.sensor_socket("camera.sock"), "camera_color", kinds, _picture)
    await guard.start()
    await updates.start()
    await camera.start()
    web = Web(joined)
    server = make_server(web)
    listener = local_listener(paths.web_socket(), web.door)
    tasks = [asyncio.create_task(web.shared.run()), asyncio.create_task(server.serve([listener]))]
    await asyncio.wait_for(server.open.wait(), HANG)
    robot = Robot(web, guard, updates, camera)
    await until(lambda: web.shared.round)
    yield robot
    await robot.close()
    server.should_exit = True
    await tasks[1]
    tasks[0].cancel()
    with suppress(asyncio.CancelledError):
        await tasks[0]
    for part in (guard, updates, camera):
        await part.close()
