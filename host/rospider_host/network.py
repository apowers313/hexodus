"""The network service: first setup without a file, the robot's own Wi-Fi for it, joining a Wi-Fi (section 13.4).

It runs from every start of the computer until nothing is left to do, and again when the web program asks something
over network.sock. `web` has no rights: this is the narrow door through which it hands over what somebody typed. Only
what the setup file could hold goes through, checked by the same code (setupfile.understand). What the web program needs
to know stands in /run/rospider/network.json, which only its account can read, because the codes are in it.

A Wi-Fi is tried from memory: a file in /run/netplan takes the place of the one in /etc/netplan. There it stays until
`web` says that a signed-in page came through it: a robot can be in a network and still out of its owner's reach. Until
then a start brings back the earlier one, and a robot in its first setup is new again (setup.settle_first).
"""

import contextlib
import json
import os
import re
import secrets
import select
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Generator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

from rospider_host import setup, setupfile, trial
from rospider_host.files import Place, ToolFailed, read_json, remove, run, write
from rospider_host.releases import Failed
from rospider_host.setupfile import Refused, Wifi

SIGNS = "acdefhjkmnprtvwxy23456789"  # without look-alikes: no b, g, i, l, o, q, s, u, z, 0, 1
OPEN_FOR = 3600.0  # seconds that the codes hold
WAIT_FOR_NETWORK = 30.0  # before the robot opens its own Wi-Fi
AGAIN = 10.0  # after its own Wi-Fi could not be opened, or died
JOIN_WITHIN, ADDRESS_WITHIN = 45.0, 20.0
LINGER = 2.0  # the answer to the browser goes out before the robot's own Wi-Fi closes
IDLE = 10.0
STEP = 1.0
LONGEST_REQUEST = 65536
MOST_NETWORKS = 40

OWN_ADDRESS = "192.168.7.1"
OWN_PORT = 8081  # where `web` listens for the robot's own Wi-Fi; what comes to port 80 there is sent to it
OWN_NETWORK = f"""# The robot's own Wi-Fi for its first setup. It hands out addresses and nothing else.
[Match]
Name=%s
[Network]
Address={OWN_ADDRESS}/24
DHCPServer=yes
LinkLocalAddressing=no
IPv6AcceptRA=no
[DHCPServer]
EmitDNS=no
EmitNTP=no
EmitRouter=no
EmitTimezone=no
PersistLeases=no
"""
OWN_WIFI = """ctrl_interface=DIR=%s
network={
 disabled=1
 ssid="%s"
 mode=2
 frequency=2437
 key_mgmt=WPA-PSK
 proto=RSN
 pairwise=CCMP
 group=CCMP
 psk="%s"
}
"""
# On that Wi-Fi only addresses are handed out and only one plain page answers. No SSH, no other page, no name.
OWN_RULES = """flush chain inet rospider own_wifi
add rule inet rospider own_wifi iifname "%s" udp dport 67 accept
add rule inet rospider own_wifi iifname "%s" tcp dport 8081 ct original proto-dst 80 accept
add rule inet rospider own_wifi iifname "%s" drop
add chain inet rospider own_wifi_port { type nat hook prerouting priority dstnat - 1; }
flush chain inet rospider own_wifi_port
add rule inet rospider own_wifi_port iifname "%s" tcp dport 80 redirect to :8081
"""
NO_OWN_RULES = """flush chain inet rospider own_wifi
add chain inet rospider own_wifi_port { type nat hook prerouting priority dstnat - 1; }
delete chain inet rospider own_wifi_port
"""
WHY = {
    "wrong_password": "the password seems to be wrong",
    "not_found": "the network was not found",
    "no_address": "the network gave the robot no address",
    "failed": "the robot could not join it",
}
REQUESTS: dict[str, set[str]] = {
    "networks": {"t"},
    "set_up": {"t", "password"},
    "set_up_with_wifi": {"t", "password", "network", "wifi_password"},
    "join": {"t", "network", "wifi_password"},  # by a release that does not know `try`: stored at once
    "try": {"t", "network", "wifi_password"},
    "keep": {"t"},
    "forget": {"t", "network", "confirmed"},
}


# ---------------------------------------------------------------- what `web` is told


@dataclass(frozen=True)
class Told:
    """network.json. Without codes nobody can set the robot up."""

    code: str = field(default="", repr=False)  # typed in the browser, on a network
    wifi_code: str = field(default="", repr=False)  # password of the robot's own Wi-Fi
    until: float = 0.0  # clock since the start of the computer
    closed: bool = False  # the hour is over
    own_wifi: str = "off"  # off, open, joined: a computer has joined it, joining: the robot tries the home Wi-Fi
    interface: str = ""  # of the robot's own Wi-Fi
    networks: list[dict[str, Any]] = field(
        default_factory=list[dict[str, Any]]
    )  # seen before the robot's own Wi-Fi opened
    failed: str = ""  # one of WHY: the robot is not in its Wi-Fi
    network: str = ""  # which one that is
    password_kept: bool = False  # typed before the failure. In memory only
    to_keep: str = ""  # the interface of a Wi-Fi in memory, which is stored when a signed-in page came through it


def file(place: Place) -> Path:
    return place.run / "network.json"


def tell(place: Place, told: Told) -> None:
    content = {name: value for name, value in vars(told).items() if value and value != "off"}
    if content:
        write(file(place), json.dumps({"format": 1} | content) + "\n", 0o600, "rospider-web")
    else:
        remove(file(place))


def read_told(place: Place) -> Told:
    found = read_json(file(place))
    return Told(**{name: value for name, value in found.items() if name in Told.__dataclass_fields__})


def codes(place: Place) -> list[str]:
    told = read_told(place)
    return [code for code in (told.code, told.wifi_code) if code]


def new_code(groups: int) -> str:
    return "-".join("".join(secrets.choice(SIGNS) for _ in range(4)) for _ in range(groups))


def trial_file(place: Place) -> Path:
    return place.root / "run/netplan" / setup.netplan_file(place).name


def begin(place: Place) -> bool:
    """At every start. New codes, but only for a robot that has a page and no password. True when the robot tries the
    Wi-Fi of its first setup again."""
    told = Told()
    if first := setup.settle_first(place):
        try:
            write(trial_file(place), setup.wifi_content(place, first, alone=True), 0o600)
            run("netplan", "generate")
            told = Told(to_keep=setup.wifi_interface(place))
        except (OSError, ToolFailed) as error:
            print(f"The Wi-Fi could not be tried: {error}", file=sys.stderr)
    if read_json(place.host_var / "setup.json").get("page") and not setup.has_password(place):
        told = Told(new_code(2), new_code(3), time.monotonic() + OPEN_FOR)
    tell(place, told)
    return bool(told.to_keep)


# ---------------------------------------------------------------- the Wi-Fi card


class Supplicant:
    """The control socket of a running wpa_supplicant. Raises OSError when it has gone."""

    def __init__(self, place: Place, path: Path) -> None:
        self._own = place.host_run / f"wifi-{secrets.token_hex(4)}"
        self._events: list[str] = []
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        try:
            self.sock.bind(str(self._own))
            self.sock.settimeout(2)
            self.sock.connect(str(path))
            if self.ask("ATTACH") != "OK":
                raise ConnectionError("it tells no events")
        except OSError:
            self.close()
            raise

    def close(self) -> None:
        self.sock.close()
        self._own.unlink(missing_ok=True)

    def ask(self, command: str) -> str:
        self.sock.settimeout(2)
        self.sock.send(command.encode())
        while (said := self.sock.recv(65536).decode("latin-1")).startswith("<"):
            self._events.append(said)
        return said.strip()

    def order(self, command: str) -> None:
        if self.ask(command) != "OK":
            raise ConnectionError(f"it refused {command.split()[0]}")

    def events(self, seconds: float = 0) -> list[str]:
        """Those that have come, or the first within the time."""
        self.sock.settimeout(seconds)
        with contextlib.suppress(TimeoutError, BlockingIOError):
            while not self._events or not seconds:
                self._events.append(self.sock.recv(65536).decode("latin-1"))
        found, self._events = self._events, []
        return found

    def wait_for(self, seconds: float, *events: str) -> str:
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            for event in self.events(left):
                if any(name in event for name in events):
                    return event
        raise TimeoutError(f"no {events[0]}")

    def networks(self) -> list[dict[str, Any]]:
        self.ask("SCAN")  # refused while it scans already; the result comes all the same
        with contextlib.suppress(TimeoutError):
            self.wait_for(15, "CTRL-EVENT-SCAN-RESULTS")
        return understand_scan(self.ask("SCAN_RESULTS"))


def plain_name(text: str) -> str:
    """The name of a network as wpa_supplicant writes it. Empty: netplan could not name it either."""

    def plain(part: re.Match[bytes]) -> bytes:
        sign = part[1]
        known = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"e": b"\x1b"}
        return bytes([int(sign[1:], 16)]) if len(sign) == 3 else known.get(sign, sign)

    with contextlib.suppress(UnicodeDecodeError):
        return re.sub(rb"\\(x[0-9a-fA-F]{2}|.)", plain, text.encode("latin-1")).decode()
    return ""


def understand_scan(text: str) -> list[dict[str, Any]]:
    """The strongest first, each name once. `kind`: password, open, user_name or other."""
    found: dict[str, dict[str, Any]] = {}
    for line in text.splitlines():
        words = line.split("\t")
        if len(words) != 5 or not re.fullmatch(r"-?\d+", words[2]):
            continue
        name = plain_name(words[4])
        flags, signal, channel = words[3], int(words[2]), int(words[1])
        if not name or not name.isprintable() or (name in found and found[name]["signal"] >= signal):
            continue
        secured = "WPA" in flags or "RSN" in flags
        kind = "password" if "PSK" in flags or "SAE" in flags else "user_name" if "EAP" in flags else "other"
        if not secured and "WEP" not in flags and "OWE" not in flags:
            kind = "open"
        found[name] = {"name": name, "signal": signal, "kind": kind, "frequency": channel}
    return sorted(found.values(), key=lambda one: -one["signal"])[:MOST_NETWORKS]


def quiet_channel(networks: list[dict[str, Any]]) -> int:
    """One of the three that are allowed everywhere and do not overlap: that with the fewest networks near it."""
    return min((2437, 2412, 2462), key=lambda own: sum(abs(one["frequency"] - own) < 25 for one in networks))


def addresses() -> dict[str, str]:
    """Interface -> its address, without loopback, the robot's own Wi-Fi and addresses that a computer gave itself."""
    # ponytail: IPv4 only, as in rospider_os/web/computer.py.
    found: dict[str, str] = {}
    for link in cast(list[dict[str, Any]], json.loads(run("ip", "-j", "-4", "address", "show", "scope", "global"))):
        for one in link.get("addr_info", []):
            if one.get("local") != OWN_ADDRESS:
                found[link["ifname"]] = one["local"]
    return found


class HomeWifi:
    """Watches whether the robot gets into its home Wi-Fi, and if not, why."""

    def __init__(self, place: Place, interface: str) -> None:
        self.place, self.interface = place, interface
        self._supplicant: Supplicant | None = None
        self.wrong_passwords = self.not_found = 0
        self.connected = False

    def close(self) -> None:
        if self._supplicant:
            self._supplicant.close()
            self._supplicant = None

    def look(self) -> bool:
        """True when the robot is in it and has an address."""
        try:
            self._supplicant = self._supplicant or Supplicant(self.place, control(self.place) / self.interface)
            for event in self._supplicant.events():
                self.wrong_passwords += "reason=WRONG_KEY" in event or "reason=AUTH_FAILED" in event
                self.not_found += "CTRL-EVENT-NETWORK-NOT-FOUND" in event
            self.connected = "wpa_state=COMPLETED" in self._supplicant.ask("STATUS").splitlines()
        except OSError:  # it has not started yet, or has ended: systemd starts it
            self.close()
            self.connected = False
        return self.connected and self.interface in addresses()

    @property
    def why(self) -> str:
        if self.connected:
            return "no_address"
        return "wrong_password" if self.wrong_passwords else "not_found" if self.not_found else "failed"


def control(place: Place) -> Path:
    """Where the wpa_supplicant of netplan listens."""
    return place.root / "run/wpa_supplicant"


# ---------------------------------------------------------------- the service


class Network:
    def __init__(self, place: Place, listener: socket.socket | None = None) -> None:
        self.place, self.listener = place, listener
        self.interface = setup.wifi_interface(place)
        self.told = read_told(place)
        self.supplicant: Supplicant | None = None  # of the robot's own Wi-Fi
        self.program: subprocess.Popen[bytes] | None = None
        self.hashed = ""  # of a password whose Wi-Fi could not be joined
        self.home: HomeWifi | None = None
        self.stations = 0
        self.begun = self.connected = self.asked = time.monotonic()
        self.open_after = 0.0

    # ---- the round

    def run(self) -> int:
        with contextlib.suppress(ToolFailed, OSError):
            self.close_own()  # what a killed one has left
        try:
            while self.round():
                self.listen(STEP)
        finally:
            self.close_own()
            if self.home:
                self.home.close()
        return 0

    def round(self) -> bool:
        """False when nothing is left to do."""
        now, found = time.monotonic(), addresses()
        if self.told.code and (setup.has_password(self.place) or now > self.told.until):
            self.forget(closed=not setup.has_password(self.place))
        if found:
            self.connected = now
        if self.supplicant:
            if found:
                self.close_own()  # a cable has brought a network
            else:
                self.watch_own()
        elif self.told.code and not found and now >= self.may_open and self.has_card():
            self.tell_why()
            self.open_own()
        settled = self.supplicant is not None or self.look_home(now)
        self.console()
        return bool(self.told.code) or not settled or now < self.asked + IDLE

    @property
    def may_open(self) -> float:
        return max(self.connected + WAIT_FOR_NETWORK, self.open_after)

    def has_card(self) -> bool:
        return (self.place.root / "sys/class/net" / self.interface).exists()

    def set(self, **changes: Any) -> None:
        if (told := replace(self.told, **changes)) != self.told:
            self.told = told
            tell(self.place, told)

    def forget(self, *, closed: bool = False) -> None:
        """No codes any more: there is a password, or the hour is over."""
        self.close_own()
        self.hashed, self.told = "", Told(closed=closed, failed=self.told.failed, network=self.told.network)
        tell(self.place, self.told)

    def look_home(self, now: float) -> bool:
        """Tells when the robot does not get into its Wi-Fi. True: it is in, or there is none to join."""
        if self.told.to_keep or not setup.networks(self.place) or not self.has_card():
            return True
        self.home = self.home or HomeWifi(self.place, self.interface)
        if self.home.look():
            if self.told.failed:
                note(self.place, "")
            self.set(failed="", network="")
            return True
        if now > self.begun + JOIN_WITHIN:
            self.tell_why()
        return False

    def tell_why(self) -> None:
        """That the robot is not in its Wi-Fi: on the display, on the page and in result.txt."""
        if self.home and self.told.failed != self.home.why:
            network = next(reversed(setup.networks(self.place)), "")  # the one that was given last
            self.set(failed=self.home.why, network=network)
            note(self.place, f'Wi-Fi "{network}": {WHY[self.home.why]}. The robot keeps trying.')

    def console(self) -> None:
        """For a robot without a display: on the screen or serial line of its computer, never in the log."""
        told, name = self.told, socket.gethostname()
        if told.own_wifi in ("open", "joined"):
            text = f"Join the Wi-Fi {name}, password {told.wifi_code}, then open http://{OWN_ADDRESS}"
        elif told.code and (found := addresses()):
            port = "" if (self.place.run / "short-address").exists() else ":8443"
            web = "https" if port else "http"  # without s: Safari hangs at https and a name that it does not know
            text = f"Open {web}://{name}.local{port} or https://{next(iter(found.values()))}{port}, code {told.code}"
        else:
            text = ""
        if text and text != getattr(self, "_said", ""):
            with contextlib.suppress(OSError), (self.place.root / "dev/console").open("w") as screen:
                screen.write(f"\r\nSet up this robot: {text}\r\n")
        self._said = text

    # ---- the robot's own Wi-Fi

    def open_own(self) -> None:
        folder, settings = self.place.host_run / "wifi", self.place.host_run / "own-wifi.conf"
        try:
            self.stop_home()
            write(settings, OWN_WIFI % (folder, socket.gethostname(), self.told.wifi_code), 0o600)
            (folder / self.interface).unlink(missing_ok=True)
            self.program = subprocess.Popen(
                ["wpa_supplicant", "-q", "-Dnl80211,wext", f"-i{self.interface}", f"-c{settings}"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            )  # fmt: skip
            self.supplicant = self.reach(folder / self.interface)
            seen = self.supplicant.networks()  # not possible any more once the robot's own Wi-Fi is open
            self.supplicant.order(f"SET_NETWORK 0 frequency {quiet_channel(seen)}")
            self.supplicant.order("SELECT_NETWORK 0")
            self.supplicant.wait_for(20, "AP-ENABLED")
            write(self.network_file(), OWN_NETWORK % self.interface)
            run("networkctl", "reload")
            run("nft", "-f", "-", give=OWN_RULES % ((self.interface,) * 4))
        except (OSError, ToolFailed) as error:
            print(f"The robot's own Wi-Fi could not be opened: {error}", file=sys.stderr)
            self.close_own()
            self.open_after = time.monotonic() + AGAIN
            return
        self.stations = 0
        networks = [{k: v for k, v in one.items() if k != "frequency"} for one in seen]
        self.set(own_wifi="open", interface=self.interface, networks=networks)
        print("The robot's own Wi-Fi is open.")

    def reach(self, path: Path) -> Supplicant:
        end = time.monotonic() + 10
        while True:
            try:
                return Supplicant(self.place, path)
            except OSError:
                if time.monotonic() > end or not self.program or self.program.poll() is not None:
                    raise
            time.sleep(0.1)

    def watch_own(self) -> None:
        assert self.supplicant and self.program
        try:
            for event in self.supplicant.events():
                self.stations += ("AP-STA-CONNECTED" in event) - ("AP-STA-DISCONNECTED" in event)
            self.supplicant.ask("PING")
            if self.program.poll() is not None:
                raise ConnectionError("wpa_supplicant ended")
        except OSError as error:
            print(f"The robot's own Wi-Fi has gone: {error}", file=sys.stderr)
            self.close_own()
            self.open_after = time.monotonic() + AGAIN
            return
        self.set(own_wifi="joined" if self.stations > 0 else "open")

    def close_own(self) -> None:
        """Takes back everything that open_own did, also half of it."""
        was_open = self.supplicant or self.program or self.network_file().exists()
        if self.supplicant:
            self.supplicant.close()
            self.supplicant = None
        if self.program:
            self.program.terminate()
            try:
                self.program.wait(5)
            except subprocess.TimeoutExpired:
                self.program.kill()
                self.program.wait()
            self.program = None
        remove(self.place.host_run / "own-wifi.conf")
        self.set(own_wifi="off", interface="", networks=[])
        if not was_open:
            return
        for command, given in ((("nft", "-f", "-"), NO_OWN_RULES), (("networkctl", "reload"), None)):
            if command[0] == "networkctl":
                remove(self.network_file())
            with contextlib.suppress(ToolFailed):
                run(*command, give=given)
        if setup.networks(self.place):
            self.start_home()

    def network_file(self) -> Path:
        return self.place.root / "run/systemd/network/05-rospider-own-wifi.network"  # before that of netplan

    # ---- the home Wi-Fi

    def home_unit(self) -> str:
        return f"netplan-wpa-{self.interface}.service"

    def stop_home(self) -> None:
        if self.home:
            self.home.close()
            self.home = None
        with contextlib.suppress(ToolFailed):  # there is none before a Wi-Fi was given
            run("systemctl", "stop", self.home_unit())

    def start_home(self) -> None:
        self.begun = time.monotonic()
        with contextlib.suppress(ToolFailed):
            run("systemctl", "restart", self.home_unit())

    def store(self, wifi: Wifi, hashed: str = "") -> None:
        """The Wi-Fi that was tried, and the password if there is a new one."""
        setup.save(self.place, hashed, wifi)
        remove(trial_file(self.place))
        with contextlib.suppress(ToolFailed):
            run("netplan", "generate")  # now from the card. The robot stays in the Wi-Fi as it is

    def join(self, wifi: Wifi) -> str:
        """Tries a Wi-Fi, without a trace on the card. Empty when the robot is in it, else one of WHY."""
        content = setup.wifi_content(self.place, wifi, alone=bool(wifi.password))
        why, home = "failed", HomeWifi(self.place, self.interface)
        try:
            self.stop_home()
            write(trial_file(self.place), content, 0o600)
            run("netplan", "generate")
            run("networkctl", "reload")
            run("systemctl", "restart", self.home_unit())
            why = self.wait_until_in(home)
        except (OSError, ToolFailed) as error:
            print(f"The Wi-Fi could not be tried: {error}", file=sys.stderr)
        finally:
            home.close()
            if why:
                self.stop_home()
                remove(trial_file(self.place))
                with contextlib.suppress(ToolFailed):
                    run("netplan", "generate")
                    run("networkctl", "reload")
                if setup.networks(self.place):
                    self.start_home()
        print(f"The Wi-Fi was tried: {WHY[why] if why else 'joined'}.")
        return why

    @staticmethod
    def wait_until_in(home: HomeWifi) -> str:
        begun = time.monotonic()
        connected = None
        while not home.look():
            now = time.monotonic()
            connected = (connected or now) if home.connected else None
            end = connected + ADDRESS_WITHIN if connected else begun + JOIN_WITHIN
            if home.wrong_passwords > 1 or home.not_found > 3 or now > end:
                return home.why
            time.sleep(0.5)
        return ""

    # ---- requests of the web program

    def listen(self, seconds: float) -> None:
        if not self.listener:
            time.sleep(seconds)
            return
        if select.select([self.listener], [], [], seconds)[0]:
            with contextlib.suppress(OSError):
                sock, _ = self.listener.accept()
                with sock:
                    self.asked = time.monotonic()
                    self.answer(sock)
                self.asked = time.monotonic()

    def answer(self, sock: socket.socket) -> None:
        """One request, one answer, then the connection is closed."""

        def say(message: dict[str, Any]) -> None:
            with contextlib.suppress(OSError):  # whoever asked has gone; what was accepted is done all the same
                sock.sendall(json.dumps(message).encode() + b"\n")
                sock.shutdown(socket.SHUT_WR)

        try:
            request = understand(read_line(sock))
            match request["t"]:
                case "networks":
                    in_use = self.in_use()
                    known = [{"name": name, "in_use": name == in_use} for name in setup.networks(self.place)]
                    found = {"card": self.has_card(), "networks": self.around(), "kept_when_opened": True}
                    found["known"] = known
                    say({"t": "networks", "ok": True} | found)
                case "join" | "try":
                    self.join_later(request)
                    say({"t": "result", "ok": True})
                case "forget":
                    self.forget_wifi(request, lambda: say({"t": "result", "ok": True}))
                case "keep":
                    self.keep()
                    say({"t": "result", "ok": True})
                case _ if "network" in request:
                    hashed, wifi = self.check(request)
                    say({"t": "result", "ok": True})
                    self.set_up_with_wifi(hashed, wifi)
                case _:
                    self.set_up(request)
                    say({"t": "result", "ok": True})
        except Refused as refused:
            say({"t": "result", "ok": False, "error": "bad_message", "message": in_words(refused)})
        except Failed as failed:
            more = {"message": failed.message} if failed.message else {}
            say({"t": "result", "ok": False, "error": failed.code} | more)
        except (ToolFailed, OSError) as error:
            print(repr(error), file=sys.stderr)
            say({"t": "result", "ok": False, "error": "internal"})

    def turn_away(self) -> None:
        """Whoever asked during a long work: what he asked for belongs to a state that is over."""
        while self.listener and select.select([self.listener], [], [], 0)[0]:
            with contextlib.suppress(OSError):
                sock, _ = self.listener.accept()
                with sock:
                    sock.sendall(b'{"t":"result","ok":false,"error":"busy"}\n')

    def without_password(self) -> None:
        if setup.has_password(self.place):
            raise Failed("not_allowed", "This robot has a password now. Sign in with it.")
        if not self.told.code or time.monotonic() > self.told.until:
            raise Failed("not_allowed", "Setup is closed. Switch the robot off and on.")

    def check(self, request: dict[str, str]) -> tuple[str, Wifi | None]:
        """The hash of the password, and the Wi-Fi. Raises Refused as for a setup file."""
        self.without_password()
        if ("network" in request) != (self.supplicant is not None):
            raise Failed("not_allowed", "The robot is on another network now. Look at its display.")
        kept = self.hashed if not request["password"] else ""
        if not kept and not request["password"]:
            raise Failed("bad_message", "Choose a password for the robot.")
        given = typed(self.place, request)
        return kept or setup.hash_password(given.sign_in_password), given.wifi

    def set_up(self, request: dict[str, str]) -> None:
        """The password alone: the robot is on a network."""
        hashed, _ = self.check(request)
        setup.save(self.place, hashed)
        self.forget()

    def set_up_with_wifi(self, hashed: str, wifi: Wifi | None) -> None:
        """The robot leaves its own Wi-Fi. When it cannot join the other one, its own returns with the same code."""
        assert wifi
        time.sleep(LINGER)
        self.close_own()
        self.set(own_wifi="joining", failed="", network=wifi.network)
        why = self.join(wifi)
        if not why:
            if wifi.password:
                setup.save_first(self.place, hashed, wifi)
            else:
                self.store(wifi, hashed)  # the robot knew it already: nothing to wait for
            self.told = replace(self.told, failed="", network="")
            self.forget()
            self.set(to_keep=self.interface if wifi.password else "")
            self.turn_away()
        else:
            self.turn_away()  # before anybody can see the robot's own Wi-Fi again
            self.hashed = hashed
            self.set(own_wifi="off", failed=why, network=wifi.network, password_kept=True)
            self.open_own()

    def join_later(self, request: dict[str, str]) -> None:
        """For a robot that has a password. `web` lets only a signed-in page ask."""
        if not setup.has_password(self.place):
            raise Failed("not_allowed")
        if not self.has_card():
            raise Failed("not_supported", "This robot's computer has no Wi-Fi.")
        wifi = typed(self.place, request).wifi
        assert wifi
        lock = trial.lock(self.place)  # nobody makes the robot stand up while its network changes
        try:
            self.set(to_keep="")
            why = self.join(wifi)
            if why:
                raise Failed(f"wifi_{why}")
            if request["t"] == "try" and wifi.password:  # without one it is on the card already
                if first := read_json(setup.first_wifi(self.place)):  # this one is tried in its place from now on
                    first |= {"network": wifi.network, "wifi_password": wifi.password}
                    setup.write_json(setup.first_wifi(self.place), first, 0o600)
                self.set(failed="", network="", to_keep=self.interface)
            else:
                self.store(wifi)
                self.set(failed="", network="")
            note(self.place, "")
        finally:
            lock.close()
            self.turn_away()

    def keep(self) -> None:
        """A signed-in page came through the Wi-Fi that is only in memory."""
        if self.told.to_keep:
            points = read_json(trial_file(self.place))["network"]["wifis"][self.interface]["access-points"]
            ((name, point),) = points.items()
            self.store(Wifi(name, point["password"], ""))
            remove(setup.first_wifi(self.place))
            self.set(to_keep="")

    def in_use(self) -> str:
        """The name of the Wi-Fi the robot is in."""
        with contextlib.suppress(OSError), contextlib.closing(self.home_supplicant()) as supplicant:
            lines = (line.partition("=") for line in supplicant.ask("STATUS").splitlines())
            said = {name: value for name, _, value in lines}
            if said.get("wpa_state") == "COMPLETED":
                return plain_name(said.get("ssid", ""))
        return ""

    def forget_wifi(self, request: dict[str, str], done: Callable[[], None]) -> None:
        """Takes a known Wi-Fi away. One whose loss can cut the robot off only when that was `confirmed`."""
        name, known = request["network"], setup.networks(self.place).keys()
        if not setup.has_password(self.place):
            raise Failed("not_allowed")
        if name not in known:
            raise Failed("not_found", "The robot does not know that Wi-Fi.")
        in_use = name == self.in_use()
        follows = "wifi_last" if len(known) == 1 else "wifi_in_use" if in_use else ""
        if follows and request["confirmed"] != follows:
            raise Failed(follows)
        lock = trial.lock(self.place) if in_use else None  # as when it joins another
        try:
            setup.wifi(self.place, None, {name})
            done()
            if in_use:
                time.sleep(LINGER)  # the page that asked is in this Wi-Fi too
                self.stop_home()
                run("networkctl", "reload")
                if len(known) > 1:
                    self.start_home()
            else:
                self.drop(name)
        finally:
            if lock:
                lock.close()

    def drop(self, name: str) -> None:
        """Out of the memory of the running wpa_supplicant. The robot stays in its Wi-Fi."""
        with contextlib.suppress(OSError), contextlib.closing(self.home_supplicant()) as supplicant:
            for line in reversed(supplicant.ask("LIST_NETWORKS").splitlines()[1:]):
                number, ssid = line.split("\t")[:2]
                if plain_name(ssid) == name:
                    supplicant.order(f"REMOVE_NETWORK {number}")

    def home_supplicant(self) -> Supplicant:
        return Supplicant(self.place, control(self.place) / self.interface)

    def around(self) -> list[dict[str, Any]]:
        if self.supplicant or not self.has_card():
            return self.told.networks
        with contextlib.suppress(OSError), self.scanner() as supplicant:
            return [{k: v for k, v in one.items() if k != "frequency"} for one in supplicant.networks()]
        return []

    @contextlib.contextmanager
    def scanner(self) -> Generator[Supplicant]:
        """That of the home Wi-Fi, or one for a moment."""
        program = None
        try:
            try:
                supplicant = self.home_supplicant()
            except OSError:
                folder = self.place.host_run / "wifi"
                (folder / self.interface).unlink(missing_ok=True)
                command = ["wpa_supplicant", "-q", "-Dnl80211,wext", f"-i{self.interface}", f"-C{folder}"]
                program = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
                self.program = program
                supplicant = self.reach(folder / self.interface)
            try:
                yield supplicant
            finally:
                supplicant.close()
        finally:
            if program:
                program.terminate()
                program.wait()
                self.program = None


# ---------------------------------------------------------------- reading a request


def read_line(sock: socket.socket) -> bytes:
    end, data = time.monotonic() + 5, b""
    while b"\n" not in data:
        sock.settimeout(max(0.001, end - time.monotonic()))
        piece = sock.recv(LONGEST_REQUEST)
        if not piece or len(data) + len(piece) > LONGEST_REQUEST:
            raise Failed("bad_message")
        data += piece
    return data.partition(b"\n")[0]


def understand(line: bytes) -> dict[str, str]:
    """Raises Failed. Nothing of a wrong request is repeated: it may hold a password."""
    try:
        found = json.loads(line)
        kind = found["t"]
        kind = "set_up_with_wifi" if kind == "set_up" and "network" in found else kind
        right = kind == found["t"] or kind == "set_up_with_wifi"
        right = right and found.keys() == REQUESTS[kind] and all(type(value) is str for value in found.values())
        json.dumps(found, ensure_ascii=False).encode()  # half of a sign of two parts
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        right, found = False, {}
    if not right or found["t"] == "set_up_with_wifi":  # a name of this table only
        raise Failed("bad_message")
    return cast(dict[str, str], found)


def typed(place: Place, request: dict[str, str]) -> setupfile.Setup:
    """What somebody typed, checked as if it stood in the setup file."""
    data: dict[str, Any] = {"format": 1, "sign_in_password": request.get("password", "")}
    if "network" in request:
        data["wifi"] = {"network": request["network"], "password": request["wifi_password"]}
        if not request["network"]:
            raise Failed("bad_message", "Choose a Wi-Fi.")
    given = setupfile.understand(data)
    setup.check(place, given, "")
    return given


def in_words(refused: Refused) -> str:
    """For the page: the names of the file are not those of the form."""
    text = refused.mistakes[0].reason
    for name, words in (
        ("sign_in_password", "The robot's password"),
        ("wifi.password", "The password of the Wi-Fi"),
        ("wifi.network", "The name of the Wi-Fi"),
    ):
        text = text.replace(name, words)
    return text + "."


def note(place: Place, text: str) -> None:
    """A line about the Wi-Fi at the end of result.txt, or none. Written only when it changes."""
    mark = "Wi-Fi "
    with contextlib.suppress(OSError, ToolFailed), setup.setup_folder(place) as folder:
        result = folder / "result.txt"
        old = result.read_bytes().decode("utf-8", "replace").splitlines() if result.exists() else []
        lines = [line for line in old if not line.startswith(mark)] + ([text] if text else [])
        if lines != old:
            write(result, "\r\n".join(lines) + "\r\n")


def main(place: Place) -> int:

    def end(*_: object) -> None:
        sys.exit(0)

    signal.signal(signal.SIGTERM, end)  # takes the robot's own Wi-Fi back
    given = int(os.environ.get("LISTEN_FDS", "0")) and socket.socket(fileno=3)  # from rospider-network.socket
    return Network(place, given or None).run()
