"""The network service: codes, the robot's own Wi-Fi, joining, its door for `web`, and power cuts."""

import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from tests.host.conftest import Computer
from tests.host.test_setup import PowerCut, cut_before_step, everything

from patience import HANG
from rospider_host import network, setup
from rospider_host.network import Network, Told, understand_scan
from rospider_os.paths import TREE

PASSWORD, WIFI = "correct horse battery", "wifi # secret"
HOME = {"home": {"password": WIFI, "address": "192.0.2.7"}}
# What systemd and the network programs do, as far as this service can see it.
IP = """#!/bin/sh
echo "ip $*" >> "$CALLS"
printf '[{"ifname":"lo-like","addr_info":[]}'
[ ! -e "$AIR/joined" ] || printf ',{"ifname":"wlan0","addr_info":[{"local":"%s"}]}' "$(cat "$AIR/joined")"
[ ! -e "$AIR/cable" ] || printf ',{"ifname":"eth0","addr_info":[{"local":"192.0.2.9"}]}'
echo ]
"""
SYSTEMCTL = """#!/bin/sh
echo "systemctl $*" >> "$CALLS"
case "$*" in *netplan-wpa-wlan0.service) ;; *) exit 0;; esac
[ ! -e "$AIR/home.pid" ] || kill "$(cat "$AIR/home.pid")" 2>/dev/null
rm -f "$AIR/home.pid" "$AIR/joined" "$ROOT/run/wpa_supplicant/wlan0"
[ "$1" = stop ] && exit 0
POINTS=$("$PYTHON" - <<'X'
import json, os, pathlib
root = pathlib.Path(os.environ["ROOT"])
files = [root / at / "60-rospider-wifi.yaml" for at in ("run/netplan", "etc/netplan")]
found = next((f for f in files if f.exists()), None)
print(json.dumps(json.loads(found.read_text())["network"]["wifis"]["wlan0"]["access-points"] if found else {}))
X
)
export POINTS
"$PYTHON" "$AIR_PY" -iwlan0 -C"$ROOT/run/wpa_supplicant" >/dev/null 2>&1 &
echo $! > "$AIR/home.pid"
"""


def until(true: Callable[[], Any]) -> Any:
    end = time.monotonic() + HANG
    while not (found := true()):
        assert time.monotonic() < end, "it does not happen"
        time.sleep(0.02)
    return found


class Robot:
    def __init__(self, computer: Computer) -> None:
        self.computer, self.place, self.air = computer, computer.place, computer.root / "air"
        self.door = self.place.run / "network.sock"
        self._ended = threading.Event()
        self._thread: threading.Thread | None = None
        self.service: Network | None = None

    def networks(self, found: dict[str, Any]) -> None:
        (self.air / "air.new").write_text(json.dumps(found))
        (self.air / "air.new").replace(self.air / "air.json")

    def on(self) -> None:
        """A start of the computer: only what is in memory is gone."""
        shutil.rmtree(self.computer.root / "run/netplan", ignore_errors=True)
        setup.finish_saving(self.place)
        tried = network.begin(self.place)
        joins = tried or setup.networks(self.place)
        setup.run("systemctl", "restart" if joins else "stop", "netplan-wpa-wlan0.service")
        self.run()

    def run(self) -> None:
        self.door.unlink(missing_ok=True)
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(self.door))
        listener.listen(4)
        self._ended.clear()
        service = self.service = Network(self.place, listener)
        inner = service.round
        service.round = lambda: inner() and not self._ended.is_set()  # type: ignore[method-assign]
        self._thread = threading.Thread(target=service.run, daemon=True)
        self._thread.start()

    def off(self) -> None:
        self._ended.set()
        if self._thread:
            self._thread.join(HANG)
            assert not self._thread.is_alive()
        self._thread = None
        if self.service and self.service.listener:
            self.service.listener.close()

    @property
    def settled(self) -> bool:
        return self._thread is not None and not self._thread.is_alive()

    @property
    def told(self) -> Told:
        return network.read_told(self.place)

    def ask(self, **request: Any) -> dict[str, Any]:
        return self.ask_line(json.dumps(request).encode() + b"\n")

    def ask_line(self, line: bytes) -> dict[str, Any]:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(HANG)
            sock.connect(str(self.door))
            sock.sendall(line)
            return json.loads(sock.makefile("rb").readline())

    @property
    def address(self) -> str:
        file = self.air / "joined"
        return file.read_text() if file.exists() else ""

    def password(self) -> str:
        file = self.place.secrets / "web/password"
        return file.read_text() if file.exists() else ""


@pytest.fixture
def robot(computer: Computer, monkeypatch: pytest.MonkeyPatch) -> Iterator[Robot]:
    robot = Robot(computer)
    robot.air.mkdir()
    robot.networks(HOME)
    (computer.root / "sys/class/net/wlan0").mkdir(parents=True)
    (computer.root / "dev").mkdir()
    (computer.root / "dev/console").touch()
    air = Path(__file__).with_name("air.py")
    tools = computer.root / "tools"
    for name, text in {
        "ip": IP,
        "systemctl": SYSTEMCTL,
        "networkctl": (tools / "netplan").read_text(),
        "wpa_supplicant": f'#!/bin/sh\necho "wpa_supplicant $*" >> "$CALLS"\nexec {sys.executable} {air} "$@"\n',
    }.items():
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)
    for name, value in {"AIR": robot.air, "ROOT": computer.root, "PYTHON": sys.executable, "AIR_PY": air}.items():
        monkeypatch.setenv(name, str(value))
    for name in ("LINGER", "WAIT_FOR_NETWORK", "AGAIN", "IDLE", "ADDRESS_WITHIN"):
        monkeypatch.setattr(network, name, 0.0)
    monkeypatch.setattr(network, "STEP", 0.02)
    monkeypatch.setattr(network, "JOIN_WITHIN", HANG)
    setup.write_json(robot.place.host_var / "setup.json", {"name": "robot-7f3a", "page": True})
    yield robot
    robot.off()
    setup.run("systemctl", "stop", "netplan-wpa-wlan0.service")


# ---------------------------------------------------------------- the codes


def test_codes_only_without_a_password_and_new_at_every_start(robot: Robot) -> None:
    network.begin(robot.place)
    first = robot.told
    assert re.fullmatch(f"[{network.SIGNS}]{{4}}-[{network.SIGNS}]{{4}}", first.code)
    assert re.fullmatch(f"([{network.SIGNS}]{{4}}-){{2}}[{network.SIGNS}]{{4}}", first.wifi_code)
    assert not set("bgiloqsuz01") & set(network.SIGNS) and len(set(network.SIGNS)) == 25
    assert stat.S_IMODE(network.file(robot.place).stat().st_mode) == 0o600
    network.begin(robot.place)
    assert robot.told.code != first.code and robot.told.wifi_code != first.wifi_code
    setup.store_password(robot.place, "x")
    network.begin(robot.place)
    assert not network.file(robot.place).exists()


def test_no_codes_for_a_robot_without_a_page(robot: Robot) -> None:
    setup.write_json(robot.place.host_var / "setup.json", {"name": "robot-7f3a", "page": False})
    network.begin(robot.place)
    assert not network.file(robot.place).exists()


def test_after_the_hour_setup_is_closed(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> None:
    robot.on()
    until(lambda: robot.told.own_wifi == "open")
    assert robot.service
    monkeypatch.setattr(robot.service, "told", network.replace(robot.told, until=time.monotonic()))
    until(lambda: robot.told == Told(closed=True))
    until(lambda: robot.settled)
    assert not (robot.place.host_run / "own-wifi.conf").exists()


# ---------------------------------------------------------------- on a network


def test_a_password_on_a_network(robot: Robot, capfd: pytest.CaptureFixture[str]) -> None:
    (robot.air / "cable").touch()
    robot.on()
    codes = network.codes(robot.place)
    until(lambda: codes[0] in (robot.computer.root / "dev/console").read_text())
    assert robot.told.own_wifi == "off" and codes[1] not in (robot.computer.root / "dev/console").read_text()
    assert robot.ask(t="set_up", password="too short") == {
        "t": "result", "ok": False, "error": "bad_message",
        "message": "The robot's password has fewer than 15 characters.",
    }  # fmt: skip
    for easy, why in (
        (codes[1].upper().replace("-", " - "), "its code, so others know it"),
        ("mapleriver-candlefox", "is printed"),
        ("xxxxxxxxxxxxxxxx", "is one character repeated"),
    ):
        assert why in robot.ask(t="set_up", password=easy)["message"]
    assert not robot.password()
    assert robot.ask(t="set_up", password=PASSWORD) == {"t": "result", "ok": True}
    assert robot.password().startswith("scrypt$")
    assert robot.told == Told()
    until(lambda: robot.settled)
    said = "".join(capfd.readouterr()) + robot.computer.calls_file.read_text()
    assert not any(secret in said for secret in (*codes, PASSWORD))


def test_the_door_is_shut_once_there_is_a_password(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(network, "IDLE", HANG)  # else it may end before it is asked, and systemd would start it again
    (robot.air / "cable").touch()
    robot.on()
    setup.store_password(robot.place, "theirs")  # as a second computer that was faster
    answer = robot.ask(t="set_up", password=PASSWORD)
    assert (answer["ok"], answer["error"]) == (False, "not_allowed")
    assert robot.password() == "theirs\n"


def test_a_password_file_that_is_damaged_still_shuts_the_door(robot: Robot) -> None:
    (robot.place.secrets / "web").mkdir(parents=True)
    (robot.place.secrets / "web/password").touch()
    network.begin(robot.place)
    assert not network.file(robot.place).exists()


@pytest.mark.parametrize(
    "line",
    [
        b"",
        b"x",
        b"[]",
        b"{}",
        b'{"t":"format"}',
        b'{"t":["set_up"]}',
        b'{"t":"set_up"}',
        b'{"t":"set_up","password":7}',
        b'{"t":"set_up","password":"a long password here","ssh_keys":"x"}',
        b'{"t":"set_up","password":"a long password here","network":"home"}',
        b'{"t":"set_up_with_wifi","password":"a long password here","network":"home","wifi_password":"12345678"}',
        b'{"t":"set_up","password":"\\ud800 a long password here"}',
        b'{"t":"networks","password":"x"}',
        b"[" * 5000,
        b"x" * 70000,
    ],
)
def test_only_what_the_door_knows_goes_through(robot: Robot, line: bytes) -> None:
    (robot.air / "cable").touch()
    robot.on()
    until(lambda: robot.service and robot.service.told.code)
    assert robot.ask_line(line + b"\n")["error"] == "bad_message"
    assert not robot.password()


# ---------------------------------------------------------------- the robot's own Wi-Fi


def test_the_own_wifi_opens_alone_and_closes_for_a_cable(robot: Robot) -> None:
    robot.networks({"a": {"password": "x"}, "b": {"password": "x", "frequency": 2437}} | HOME)
    robot.on()
    told = until(lambda: robot.told.own_wifi == "open" and robot.told)
    own = json.loads((robot.air / "own.json").read_text())
    assert (own["ssid"], own["psk"], own["mode"]) == (socket.gethostname(), told.wifi_code, "2")
    assert (own["proto"], own["key_mgmt"], own["frequency"]) == ("RSN", "WPA-PSK", "2462")
    assert told.interface == "wlan0" and {one["name"] for one in told.networks} == {"a", "b", "home"}
    assert stat.S_IMODE((robot.place.host_run / "own-wifi.conf").stat().st_mode) == 0o600
    assert "Address=192.168.7.1/24" in (robot.computer.root / "run/systemd/network").glob("*").__next__().read_text()
    assert not any(code in call for call in robot.computer.calls() for code in network.codes(robot.place))
    (robot.air / "events").write_text("<3>AP-STA-CONNECTED 02:00:00:00:00:09\n")
    until(lambda: robot.told.own_wifi == "joined")
    with (robot.air / "events").open("a") as events:
        events.write("<3>AP-STA-DISCONNECTED 02:00:00:00:00:09\n")
    until(lambda: robot.told.own_wifi == "open")
    (robot.air / "cable").touch()
    until(lambda: robot.told.own_wifi == "off")
    assert robot.told.code == told.code
    until(lambda: "networkctl reload" in " ".join(robot.computer.calls()).rpartition("own_wifi_port;")[2])
    assert not list((robot.computer.root / "run/systemd/network").glob("*"))
    last = [call for call in robot.computer.calls() if call.startswith("nft")][-1]
    assert last.endswith("delete chain inet rospider own_wifi_port;")


def test_the_own_wifi_gives_an_address_and_one_page_and_nothing_else() -> None:
    """With the real programs of Ubuntu 26.04 that hand out addresses and shut the ports."""
    if not (TREE / ".tools/sandbox/root/usr/lib/systemd/systemd-networkd").exists():
        pytest.skip("needs tools/setup --sandbox")
    command = [TREE / "tools/sandbox/enter", "python3", "/src/tests/host/own_wifi_in_sandbox.py"]
    done = subprocess.run(command, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert found["address"].startswith("192.168.7.")
    assert found["options"] == [1, 51, 53, 54], "a router or name server would send the computer's traffic to the robot"
    assert found["open"] == {"22": 0, "80": network.OWN_PORT, "443": 0, "8080": 0, "8081": 0, "8443": 0}
    assert found["closed"] == {"22": 22, "80": 0, "443": 0, "8080": 0, "8081": 0, "8443": 8443}


def test_a_wpa_supplicant_that_dies_is_started_again(robot: Robot) -> None:
    robot.on()
    until(lambda: robot.told.own_wifi == "open")
    assert robot.service
    first = robot.service.program
    assert first
    os.kill(first.pid, signal.SIGKILL)
    until(lambda: robot.service and robot.service.program not in (None, first) and robot.told.own_wifi == "open")


def test_set_up_over_the_own_wifi(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> None:
    robot.on()
    until(lambda: robot.told.own_wifi == "open")
    assert robot.ask(t="networks")["networks"][0]["name"] == "home"
    assert robot.ask(t="set_up", password=PASSWORD)["error"] == "not_allowed"  # only both together
    robot.ask(t="set_up", password=PASSWORD, network="home", wifi_password=WIFI)
    until(lambda: robot.settled)
    assert robot.password() and robot.told == Told(to_keep="wlan0") and robot.address == "192.0.2.7"
    assert not setup.networks(robot.place), "the owner may not reach the robot there"
    signed_in(robot)
    monkeypatch.setattr(network, "IDLE", HANG)
    robot.off()
    robot.run()
    assert robot.ask(t="keep")["ok"]
    assert setup.networks(robot.place) == {"home": {"password": WIFI, "hidden": True}}
    assert robot.told == Told()
    assert not (robot.computer.root / "run/netplan/60-rospider-wifi.yaml").exists()
    robot.off()
    robot.on()
    until(lambda: robot.address == "192.0.2.7")
    assert robot.password()


def signed_in(robot: Robot) -> None:
    """What `web` writes when somebody has signed in."""
    (robot.place.secrets / "web/sessions.json").write_text("{}")


def test_a_first_wifi_in_which_nobody_reached_the_robot_is_gone_after_a_start(robot: Robot) -> None:
    """Then it is a new robot again and opens its own Wi-Fi."""
    robot.on()
    until(lambda: robot.told.own_wifi == "open")
    first = robot.told
    robot.ask(t="set_up", password=PASSWORD, network="home", wifi_password=WIFI)
    until(lambda: robot.settled)
    robot.off()
    robot.on()
    assert not robot.password() and not setup.networks(robot.place)
    told = until(lambda: robot.told.own_wifi == "open" and robot.told)
    assert told.code and told.code != first.code
    assert not setup.first_wifi(robot.place).exists()


@pytest.fixture
def in_guests(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> Robot:
    """A new robot whose owner chose the Wi-Fi for guests, where he does not reach it. Then he signs in by cable."""
    robot.networks(HOME | GUESTS)
    guard(robot, {"ok": True})
    robot.on()
    until(lambda: robot.told.own_wifi == "open")
    robot.ask(t="set_up", password=PASSWORD, network="guests", wifi_password="guests only")
    until(lambda: robot.settled)
    monkeypatch.setattr(network, "IDLE", HANG)
    robot.off()
    signed_in(robot)
    robot.on()
    return robot


def test_a_first_wifi_is_not_stored_because_somebody_signed_in_by_cable(in_guests: Robot) -> None:
    """It is tried from memory at each start: a page may still come through it, or came when the power went."""
    robot = in_guests
    for _ in range(2):
        until(
            lambda: robot.ask(t="networks") and robot.address == GUESTS["guests"]["address"]
        )  # the fake joins when asked
        assert robot.password() and not setup.networks(robot.place) and robot.told == Told(to_keep="wlan0")
        robot.off()
        robot.on()
    assert robot.ask(t="keep")["ok"]
    assert setup.networks(robot.place).keys() == {"guests"}
    robot.off()
    robot.on()
    assert robot.told == Told() and robot.password() and not setup.first_wifi(robot.place).exists()


def test_another_wifi_takes_the_place_of_the_first_one(in_guests: Robot) -> None:
    """Joined on the page, which is still open over the cable when the robot is switched off."""
    robot = in_guests
    assert robot.ask(t="try", network="home", wifi_password=WIFI)["ok"]
    robot.off()
    robot.on()
    until(lambda: robot.ask(t="networks") and robot.address == "192.0.2.7")
    assert not setup.networks(robot.place)
    assert robot.ask(t="keep")["ok"] and setup.networks(robot.place).keys() == {"home"}


def test_a_wifi_from_the_setup_file_takes_the_place_of_the_first_one(in_guests: Robot) -> None:
    robot = in_guests
    robot.off()
    setup.store_password(robot.place, "another")
    setup.wifi(robot.place, setup.Wifi("home", WIFI, ""))
    robot.on()
    until(lambda: robot.address == "192.0.2.7")
    assert setup.networks(robot.place).keys() == {"home"} and robot.password() == "another\n"
    assert robot.told == Told() and not setup.first_wifi(robot.place).exists()


def test_the_first_setup_with_a_wifi_the_robot_knows_from_a_setup_file(
    robot: Robot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It knows two, and neither was in reach at the start. A known one needs no password."""
    robot.networks({})
    setup.wifi(robot.place, setup.Wifi("home", WIFI, ""))
    setup.wifi(robot.place, setup.Wifi("guests", "guests only", ""))
    robot.on()
    until(lambda: robot.told.own_wifi == "open")
    robot.networks(HOME)
    assert robot.ask(t="set_up", password=PASSWORD, network="home", wifi_password="")["ok"]
    until(lambda: robot.settled)
    monkeypatch.setattr(network, "IDLE", HANG)
    robot.off()
    robot.run()
    assert robot.ask(t="keep")["ok"] and robot.ask(t="networks")["ok"], "the service goes on"
    assert robot.password() and setup.networks(robot.place).keys() == {"home", "guests"}


@pytest.mark.parametrize("gone", ["the unit", "nothing"])
def test_a_start_that_takes_the_last_wifi_away_still_starts_the_network_service(
    robot: Robot, gone: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """netplan has removed its unit by then, and systemd refuses to stop one that it does not know."""
    setup.wifi(robot.place, setup.Wifi("home", WIFI, ""))
    folder = robot.place.host_etc / "setup"
    folder.mkdir()
    (folder / "setup.toml").write_text("format = 1\n[wifi]\nforget = ['home']\nonly_cable = true\n")
    if gone == "the unit":
        systemctl = robot.computer.root / "tools/systemctl"
        text = systemctl.read_text().replace("case ", '[ "$1" != stop ] || exit 5\ncase ', 1)
        systemctl.write_text(text)
    assert setup.main(robot.place) == 0
    assert robot.computer.calls()[-1] == "systemctl restart --no-block rospider-network.service"
    systemctl = robot.computer.root / "tools/systemctl"
    systemctl.write_text(SYSTEMCTL)  # the end of this test stops what it has started


def test_a_start_joins_a_wifi_that_is_only_in_memory(in_guests: Robot) -> None:
    """The setup service has to start the unit that netplan makes for it."""
    robot = in_guests
    robot.off()
    shutil.rmtree(robot.computer.root / "run/netplan")
    begun = len(robot.computer.calls())
    assert setup.main(robot.place) == 0
    calls = robot.computer.calls()[begun:]
    assert calls.index("netplan generate") < calls.index("systemctl daemon-reload")
    assert "systemctl start --no-block netplan-wpa-wlan0.service" in calls


@pytest.mark.parametrize(
    ("given", "why"),
    [
        (("home", "wrong secret"), "wrong_password"),
        (("elsewhere", WIFI), "not_found"),
        (("deaf", WIFI), "no_address"),
    ],
)
def test_a_failed_join_saves_nothing_and_opens_the_own_wifi_again(
    robot: Robot, given: tuple[str, str], why: str
) -> None:
    robot.networks(HOME | {"deaf": {"password": WIFI}})
    robot.on()
    until(lambda: robot.told.own_wifi == "open")
    codes = network.codes(robot.place)
    assert robot.ask(t="set_up", password=PASSWORD, network=given[0], wifi_password=given[1])["ok"]
    told = until(lambda: robot.told.failed and robot.told.own_wifi == "open" and robot.told)
    assert (told.failed, told.network, told.password_kept) == (why, given[0], True)
    assert network.codes(robot.place) == codes
    assert not robot.password() and not setup.networks(robot.place)
    assert PASSWORD.encode() not in everything(robot.computer.root)
    # The password was kept in memory; the second try needs only the Wi-Fi.
    assert robot.ask(t="set_up", password="", network="home", wifi_password=WIFI)["ok"]
    assert until(robot.password).startswith("scrypt$")


def test_a_wifi_from_the_file_that_fails_is_told_everywhere(robot: Robot) -> None:
    folder = robot.place.host_etc / "setup"
    folder.mkdir()
    (folder / "setup.toml").write_text(
        "format = 1\nsign_in_password = 'a long password here'\n[wifi]\nnetwork = 'home'\npassword = 'not the one'\n"
    )
    assert setup.apply(robot.place, folder)
    network.JOIN_WITHIN = 0.0
    robot.on()
    until(lambda: robot.told.failed == "wrong_password")
    until(lambda: 'Wi-Fi "home": the password seems to be wrong.' in (folder / "result.txt").read_text())
    assert robot.told.own_wifi == "off", "a robot with a password never opens a Wi-Fi"
    robot.networks({"home": {"password": "not the one", "address": "192.0.2.7"}})
    until(lambda: robot.settled)
    assert robot.told == Told() and 'Wi-Fi "home"' not in (folder / "result.txt").read_text()


# ---------------------------------------------------------------- a robot with a password


def guard(robot: Robot, answer: dict[str, Any]) -> list[str]:
    got: list[str] = []

    def said(message: dict[str, Any]) -> list[dict[str, Any]]:
        got.append(message["t"])
        return [{"t": "result", "id": 1} | answer] if message["t"] == "lock" else [{"t": "hello"}]

    robot.computer.serve(robot.place.run / "guard/service.sock", said)
    return got


def test_joining_later_only_with_all_motors_off(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(network, "IDLE", HANG)  # else it ends before it is asked, and systemd would start it again
    (robot.air / "cable").touch()
    setup.store_password(robot.place, "x")
    robot.run()
    assert robot.ask(t="join", network="home", wifi_password=WIFI)["error"] == "guard_silent"
    robot.off()
    guard(robot, {"ok": False, "error": "motors_on"})
    robot.run()
    assert robot.ask(t="join", network="home", wifi_password=WIFI)["error"] == "motors_on"
    assert not any("restart netplan" in call for call in robot.computer.calls())
    robot.off()
    assert guard(robot, {"ok": True}) == []
    robot.run()
    assert robot.ask(t="join", network="home", wifi_password="wrong one")["error"] == "wifi_wrong_password"
    assert not setup.networks(robot.place)
    robot.off()
    robot.run()
    assert robot.ask(t="join", network="home", wifi_password=WIFI)["ok"]
    assert setup.networks(robot.place)["home"]["password"] == WIFI and robot.password() == "x\n"


def test_without_a_password_nothing_joins_later(robot: Robot) -> None:
    (robot.air / "cable").touch()
    guard(robot, {"ok": True})
    robot.on()
    for kind in ("join", "try"):
        assert robot.ask(t=kind, network="home", wifi_password=WIFI)["error"] == "not_allowed"


GUESTS = {"guests": {"password": "guests only", "address": "198.51.100.5"}}


@pytest.fixture
def at_home(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> Robot:
    """A robot with a password, in its home Wi-Fi, that sees another one."""
    monkeypatch.setattr(network, "IDLE", HANG)
    robot.networks(HOME | GUESTS)
    setup.save(robot.place, "x", setup.Wifi("home", WIFI, ""))
    guard(robot, {"ok": True})
    robot.on()
    until(lambda: robot.address == "192.0.2.7")
    return robot


def test_a_wifi_that_is_tried_is_gone_after_a_start(at_home: Robot) -> None:
    """In a guest network the owner may not reach the robot. Switching it off and on brings back the earlier one."""
    robot = at_home
    assert robot.ask(t="networks")["kept_when_opened"] is True
    assert robot.ask(t="try", network="guests", wifi_password="guests only") == {"t": "result", "ok": True}
    assert robot.address == "198.51.100.5" and robot.told.to_keep == "wlan0"
    assert setup.networks(robot.place).keys() == {"home"}
    robot.off()
    robot.on()
    until(lambda: robot.address == "192.0.2.7")
    assert not robot.told.to_keep
    robot.ask(t="keep")
    assert setup.networks(robot.place).keys() == {"home"}


def test_a_wifi_that_is_tried_is_kept_once_a_page_came_through_it(at_home: Robot) -> None:
    robot = at_home
    assert robot.ask(t="try", network="guests", wifi_password="guests only")["ok"]
    robot.off()  # the service ends when nothing is asked, and is started again for the next request
    robot.run()
    assert robot.ask(t="keep") == {"t": "result", "ok": True}
    assert setup.networks(robot.place) == {
        "home": {"password": WIFI, "hidden": True},
        "guests": {"password": "guests only", "hidden": True},
    }
    assert robot.told == Told() and robot.address == "198.51.100.5"
    assert not (robot.computer.root / "run/netplan/60-rospider-wifi.yaml").exists()


def test_after_a_failed_try_nothing_of_the_one_before_is_kept(at_home: Robot) -> None:
    robot = at_home
    assert robot.ask(t="try", network="guests", wifi_password="guests only")["ok"]
    assert robot.ask(t="try", network="guests", wifi_password="wrong one")["error"] == "wifi_wrong_password"
    assert not robot.told.to_keep
    robot.ask(t="keep")
    assert setup.networks(robot.place).keys() == {"home"}
    until(lambda: robot.address == "192.0.2.7")


def test_an_older_release_joins_for_good(at_home: Robot) -> None:
    """It asks with `join` and never says that a page came."""
    assert at_home.ask(t="join", network="guests", wifi_password="guests only")["ok"]
    assert setup.networks(at_home.place).keys() == {"home", "guests"} and not at_home.told.to_keep


# ---------------------------------------------------------------- taking a known Wi-Fi away


@pytest.fixture
def at_two(at_home: Robot) -> Robot:
    """It knows two and is in `home`."""
    at_home.off()
    setup.save(at_home.place, "", setup.Wifi("guests", "guests only", ""))
    at_home.on()
    until(lambda: at_home.address == "192.0.2.7")
    return at_home


def forget(robot: Robot, name: str, confirmed: str = "") -> dict[str, Any]:
    return robot.ask(t="forget", network=name, confirmed=confirmed)


def test_a_known_wifi_that_is_not_in_use_is_taken_away(at_two: Robot) -> None:
    robot = at_two
    known = [{"name": "home", "in_use": True}, {"name": "guests", "in_use": False}]
    assert robot.ask(t="networks")["known"] == known
    assert forget(robot, "nowhere")["error"] == "not_found"
    begun = len(robot.computer.calls())
    assert forget(robot, "guests") == {"t": "result", "ok": True}
    assert setup.networks(robot.place).keys() == {"home"} and robot.address == "192.0.2.7"
    until((robot.air / "knows.json").exists)
    assert json.loads((robot.air / "knows.json").read_text()) == ["home"]
    assert not any("restart" in call for call in robot.computer.calls()[begun:])
    assert robot.ask(t="networks")["known"] == known[:1]


def test_the_wifi_in_use_goes_only_when_somebody_knows_what_follows(at_two: Robot) -> None:
    robot = at_two
    assert forget(robot, "home")["error"] == "wifi_in_use"
    assert forget(robot, "home", "wifi_last")["error"] == "wifi_in_use"
    assert setup.networks(robot.place).keys() == {"home", "guests"} and robot.address == "192.0.2.7"
    assert forget(robot, "home", "wifi_in_use")["ok"]
    until(lambda: robot.address == "198.51.100.5")
    assert setup.networks(robot.place).keys() == {"guests"}
    assert forget(robot, "guests", "wifi_in_use")["error"] == "wifi_last", "more follows than was confirmed"
    assert forget(robot, "guests", "wifi_last")["ok"]
    until(lambda: not robot.address)
    assert not setup.networks(robot.place) and not setup.netplan_file(robot.place).exists()
    robot.off()
    robot.on()
    assert not robot.address and robot.told == Told()


def test_the_wifi_in_use_stays_while_a_motor_is_on(at_two: Robot) -> None:
    guard(at_two, {"ok": False, "error": "motors_on"})
    assert forget(at_two, "home", "wifi_in_use")["error"] == "motors_on"
    assert setup.networks(at_two.place).keys() == {"home", "guests"}
    assert forget(at_two, "guests")["ok"]


def test_a_new_robot_takes_nothing_away_for_the_web_program(robot: Robot) -> None:
    (robot.air / "cable").touch()
    robot.on()
    assert forget(robot, "home")["error"] == "not_allowed"


# ---------------------------------------------------------------- power cuts


def test_a_power_cut_leaves_the_old_state_or_the_new_one(robot: Robot) -> None:
    """The switch is turned before every single thing that is written, from the first try to the last line."""
    wifi, number, ends = setup.Wifi("home", WIFI, ""), 0, set[bool]()
    while True:
        for part in ("etc/rospider", "etc/netplan"):
            if (robot.computer.root / part).exists():
                (robot.computer.root / part).rename(robot.computer.root / f"old-{number}-{part.replace('/', '-')}")
        cut = False
        with pytest.MonkeyPatch.context() as patch:
            cut_before_step(patch, number)
            try:
                setup.save(robot.place, "hashed", wifi)
            except PowerCut:
                cut = True
        setup.finish_saving(robot.place)  # the next start
        both = bool(robot.password()), "home" in setup.networks(robot.place)
        assert both[0] == both[1], f"step {number}"
        assert not (robot.place.host_var / "saving.json").exists()
        ends.add(both[0])
        if not cut:
            break
        number += 1
    assert ends == {True, False} and number > 4


@pytest.mark.parametrize("signs_in", [False, True])
@pytest.mark.parametrize("part", ["saving", "settling"])
def test_a_power_cut_in_the_first_setup_leaves_a_new_robot_or_one_that_is_set_up(
    robot: Robot, part: str, signs_in: bool
) -> None:
    """Before every single thing that is written when the first Wi-Fi was joined, and at the start after it."""
    wifi, place, number = setup.Wifi("home", WIFI, ""), robot.place, 0
    while True:
        for file in (place.secrets / "web/password", place.secrets / "web/sessions.json", setup.first_wifi(place)):
            file.unlink(missing_ok=True)
        cut = whole = False
        with pytest.MonkeyPatch.context() as patch:
            if part == "saving":
                cut_before_step(patch, number)
            try:
                setup.save_first(place, "hashed", wifi)
                whole = True
            except PowerCut:
                cut = True
        if whole and signs_in:
            signed_in(robot)
        if part == "settling":
            with pytest.MonkeyPatch.context() as patch:
                cut_before_step(patch, number)
                try:
                    setup.settle_first(place)
                except PowerCut:
                    cut = True
        again = setup.settle_first(place)  # the next start
        assert again == (wifi if whole and signs_in else None), f"step {number}"
        assert bool(robot.password()) == (whole and signs_in), f"step {number}"
        assert setup.first_wifi(place).exists() == (whole and signs_in)
        if not cut:
            break
        number += 1
    assert number >= (0 if part == "settling" and signs_in else 2)


# ---------------------------------------------------------------- reading a scan


def test_a_scan_is_understood() -> None:
    text = (
        "bssid / frequency / signal level / flags / ssid\n"
        "02:00:00:00:00:01\t5745\t-40\t[WPA2-PSK-CCMP][ESS]\tHome\n"
        "02:00:00:00:00:02\t2412\t-70\t[WPA2-PSK-CCMP][ESS]\tHome\n"
        "02:00:00:00:00:03\t2412\t-60\t[WPA2-EAP-CCMP][ESS]\tSchool\n"
        "02:00:00:00:00:04\t2412\t-61\t[ESS]\tGuests\n"
        "02:00:00:00:00:05\t2412\t-62\t[WPA2-SAE-CCMP][ESS]\tNew\n"
        '02:00:00:00:00:06\t2412\t-63\t[WPA2-PSK-CCMP][ESS]\tCaf\\xc3\\xa9 \\\\ \\"x\\"\n'
        "02:00:00:00:00:07\t2412\t-64\t[WPA2-PSK-CCMP][ESS]\t\\x00\\x00\n"
        "02:00:00:00:00:08\t2412\t-65\t[WPA2-PSK-CCMP][ESS]\t\\xff\n"
        "02:00:00:00:00:09\t2412\t-66\t[WEP][ESS]\tOld\n"
        "02:00:00:00:00:0a\t2412\t-67\t[WPA2-PSK-CCMP][ESS]\t\n"
        "damaged\n"
    )
    assert [(one["name"], one["kind"], one["signal"]) for one in understand_scan(text)] == [
        ("Home", "password", -40),
        ("School", "user_name", -60),
        ("Guests", "open", -61),
        ("New", "password", -62),
        ('Caf\u00e9 \\ "x"', "password", -63),
        ("Old", "other", -66),
    ]
