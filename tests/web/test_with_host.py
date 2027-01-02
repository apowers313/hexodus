"""The web program's requests, answered by the host's real update service."""

import socket
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from hexodus_host.files import Place
from hexodus_host.update import Service
from hexodus_robot.web import updates
from hexodus_robot.web.refused import Refused
from patience import HANG

LOG = b"2026-01-01T00:00:00+0000 robot hexodus-guard: started\n" * 5000


@pytest.fixture
def service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """As systemd does it: every connection gets its own service."""
    place = Place(tmp_path / "host")
    for folder in (place.run, place.host_run, place.host_var, place.host_etc):
        folder.mkdir(parents=True)
    (place.host_run / "running").write_text("1.2.3\n")
    tools = tmp_path / "bin"
    tools.mkdir()
    (tmp_path / "log").write_bytes(LOG)
    (tools / "journalctl").write_text(f"#!/bin/sh\nexec /bin/cat {tmp_path / 'log'}\n")
    (tools / "journalctl").chmod(0o755)
    monkeypatch.setenv("PATH", str(tools), prepend=":")
    path = tmp_path / "update.sock"
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(path))
    listener.listen()

    def accept() -> None:
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            with connection:
                Service(place, connection).serve()

    thread = threading.Thread(target=accept)
    thread.start()
    yield path
    listener.shutdown(socket.SHUT_RDWR)
    listener.close()
    thread.join(HANG)


async def test_status_log_and_a_refusal(service: Path) -> None:
    assert (await updates.status(service)).running == "1.2.3"
    assert b"".join([piece async for piece in updates.log_text(service)]) == LOG
    with pytest.raises(Refused) as refused:
        await updates.act(service, "go_back")
    assert refused.value.code != "internal", refused.value.text
