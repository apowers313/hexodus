"""The program as systemd and the simulator start it, HTTPS, the display, and small readers of the system."""

import asyncio
import json
import os
import signal
import socket
import ssl
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from tests.web.fakes import KEY, PASSWORD, Guard, hear, say, until
from websockets.asyncio.client import connect

from rospider_os import paths, settings
from rospider_os.messages.update import SetupResult
from rospider_os.web import check, computer, display
from rospider_os.web.__main__ import make_server, network_listener, read_setup
from rospider_os.web.app import Web


def _free_port() -> int:
    for port in range(9700, 10000):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise AssertionError("no free port")


@pytest.mark.parametrize("page", [None, True])
async def test_the_program_starts_and_ends_in_good_order(secrets: Path, page: bool | None) -> None:
    """page True without a certificate: the page stays closed, and everything local works."""
    if page:
        (paths.run_dir() / "setup.json").write_text('{"format":1,"page":true,"ok":true}')
    guard = Guard(list(settings.join_and_store().joint))
    await guard.start()
    port, told = _free_port(), paths.run_dir() / "notify"
    systemd = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    systemd.bind(str(told))
    systemd.setblocking(False)
    program = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "rospider_os.web", "--loopback", str(port),
        env=os.environ | {"NOTIFY_SOCKET": str(told)},
        stderr=subprocess.PIPE,
    )  # fmt: skip
    try:
        loop = asyncio.get_running_loop()
        async with asyncio.timeout(20):
            while await loop.sock_recv(systemd, 100) != b"READY=1":
                pass
        key = {"Authorization": f"Bearer {KEY}"}
        async with (
            httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}/api/v1/") as client,
            connect(f"ws://127.0.0.1:{port}/api/v1/live", additional_headers=key, close_timeout=0.2) as live,
        ):
            assert (await client.get("session")).json()["signed_in"] is False
            await say(live, "hello")
            await hear(live, "state")
            await until(lambda: guard.of("show"))
            program.send_signal(signal.SIGTERM)
            async with asyncio.timeout(10):
                assert await program.wait() == 0
        assert not (paths.run_dir() / "api.sock").exists()
        assert program.stderr
        said = (await program.stderr.read()).decode()
        assert "Traceback" not in said and ("cannot be opened to the network" in said) == bool(page), said
    finally:
        if program.returncode is None:
            program.kill()
        await guard.close()
        systemd.close()


def _certificate(folder: Path, days: int) -> Path:
    """As the setup service makes it: signed by a key that is thrown away."""
    path = folder / "certificate.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
         "-keyout", str(folder / "certificate-key.pem"), "-out", str(path), "-days", str(days),
         "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
        check=True, capture_output=True,
    )  # fmt: skip
    return path


async def test_https(secrets: Path) -> None:
    certificate = _certificate(secrets, 825)
    guard = Guard(list(settings.join_and_store().joint))
    await guard.start()
    setup = SetupResult(format=1, page=True, ok=True)
    web = Web(settings.load_joined(), setup)
    assert web.certificate == certificate
    server, port = make_server(web, certificate), _free_port()
    tasks = [
        asyncio.create_task(server.serve([network_listener("127.0.0.1", port)])),
        asyncio.create_task(web.shared.run()),
    ]
    await server.open.wait()
    trusted, origin = ssl.create_default_context(cafile=certificate), f"https://localhost:{port}"
    async with httpx.AsyncClient(base_url=f"{origin}/api/v1/", verify=trusted, headers={"Origin": origin}) as client:
        answer = await client.post("login", json={"password": PASSWORD, "name": "Desktop"})
        assert answer.status_code == 204 and "secure" in answer.headers["set-cookie"].lower()
        assert (await client.post("computer-name", json={"name": "x"})).status_code == 204
        cookie = "; ".join(f"{name}={value}" for name, value in client.cookies.items())
        headers = {"Origin": origin, "Cookie": cookie}
        address = f"wss://localhost:{port}/api/v1/live"
        async with connect(address, ssl=trusted, additional_headers=headers, close_timeout=0.2) as live:
            await say(live, "hello")
            await hear(live, "state")
    with pytest.raises(httpx.HTTPError):  # nothing readable on this port
        async with httpx.AsyncClient() as plain:
            await plain.get(f"http://localhost:{port}/api/v1/session")
    server.should_exit = True
    await tasks[0]
    tasks[1].cancel()
    await guard.close()


@pytest.mark.parametrize(("days", "ok"), [(825, True), (30, False)])
async def test_the_check_tells_the_end_of_the_certificate(
    folders: Path, monkeypatch: pytest.MonkeyPatch, days: int, ok: bool
) -> None:
    path = await asyncio.to_thread(_certificate, folders, days)
    wanted = datetime.now(UTC) + timedelta(days=days)
    assert abs(check.certificate_ends(path.read_text()) - wanted) < timedelta(minutes=5)
    monkeypatch.setattr(check, "clock_set", lambda: True)
    items = {item.name: item for item in check.computer_items(path)}
    assert items["certificate"].ok is ok


def test_a_certificate_that_is_none() -> None:
    with pytest.raises(ValueError, match="no certificate"):
        check.certificate_ends("text")


def test_display() -> None:
    applied = SetupResult(format=1, page=True, ok=True)
    assert display.lines("robot-7f3a", ["10.0.0.7"], applied) == ["robot-7f3a", "10.0.0.7:8443"]
    assert display.lines("robot-7f3a", ["192.168.100.123"], applied) == ["robot-7f3a", "192.168.100.123", "port 8443"]
    assert display.lines("robot-7f3a", ["10.0.0.7"], None) == ["robot-7f3a", "10.0.0.7", "Web page: off"]
    wrong = SetupResult(format=1, page=False, ok=False, message="setup.toml, line 4: the password is too short")
    assert display.lines("r" * 40, [], wrong) == ["setup.toml line 4", "r" * 18, "Web page: off"]


def test_a_setup_file_that_cannot_be_read_leaves_the_page_off(folders: Path) -> None:
    assert read_setup() is None
    file = paths.run_dir() / "setup.json"
    file.write_text(json.dumps({"format": 1, "page": True, "ok": True}))
    assert read_setup() == SetupResult(format=1, page=True, ok=True)
    file.write_text('{"format":1,"page":"yes"}')
    assert read_setup() is None


def test_computer(tmp_path: Path) -> None:
    here = computer.Computer("Test", tmp_path)
    first, second = here.info(), here.info()
    assert 0 <= first.load <= 1 and second.up >= first.up > 0 and first.storage[1] > first.storage[0] > 0
    assert not any(address.startswith("127.") for address in first.network.addresses) if first.network else True
