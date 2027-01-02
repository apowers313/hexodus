#!/usr/bin/env python3
"""A stand-in for wpa_supplicant: its command line, its control socket and its events, but no radio.

$AIR is a folder. air.json: the networks in reach, {"home": {"password": ..., "address": ..., "flags": ...}}.
What it writes: joined (the interface has this address), own.json (the robot's own Wi-Fi is on air).
A test sends an event to every client of the control socket with a line in the file events.
"""

import contextlib
import json
import os
import re
import socket
import sys
from pathlib import Path

AIR = Path(os.environ["AIR"])


def option(letter: str) -> str:
    return next((word[2:] for word in sys.argv[1:] if word.startswith(f"-{letter}")), "")


def write(name: str, text: str) -> None:
    """In one go: the test may look at any moment."""
    (AIR / f"{name}.new").write_text(text)
    (AIR / f"{name}.new").replace(AIR / name)


def seen() -> dict[str, dict[str, str]]:
    return json.loads((AIR / "air.json").read_text())


def join(points: dict[str, dict[str, str]]) -> str:
    """The event of one try to join."""
    known = [(name, network) for name, network in seen().items() if name in points]
    if not known:
        return "<3>CTRL-EVENT-NETWORK-NOT-FOUND "
    name, network = known[0]
    if points[name].get("password") != network["password"]:
        return f'<3>CTRL-EVENT-SSID-TEMP-DISABLED id=0 ssid="{name}" auth_failures=1 duration=10 reason=WRONG_KEY'
    if network.get("address"):
        write("joined", network["address"])
    return "<3>CTRL-EVENT-CONNECTED - Connection to 02:00:00:00:00:01 completed"


def main() -> None:
    interface, config = option("i"), option("c")
    text = Path(config).read_text() if config else ""
    points = json.loads(os.environ.get("POINTS", "null"))
    folder = Path(option("C") or (re.search(r"ctrl_interface=DIR=(.*)", text) or ["", ""])[1])
    folder.mkdir(exist_ok=True)
    path = folder / interface
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    sock.bind(str(path))
    sock.settimeout(0.05)
    clients: set[str] = set()
    state, given, told, joined = "SCANNING", {}, 0, ""

    def tell(event: str) -> None:
        for client in clients:
            with contextlib.suppress(OSError):
                sock.sendto(event.encode(), client)

    while True:
        events = (AIR / "events").read_text().splitlines() if (AIR / "events").exists() else []
        for event in events[told:]:
            tell(event)
        told = len(events)
        if points is not None and state != "COMPLETED" and clients:
            event = join(points)
            if "CONNECTED" in event:
                state, joined = "COMPLETED", next(name for name in seen() if name in points)
            tell(event)
        try:
            data, client = sock.recvfrom(4096)
        except TimeoutError:
            continue
        except ConnectionError:
            continue
        command = data.decode()
        answer = "OK\n"
        if command == "ATTACH":
            clients.add(client)
        elif command == "PING":
            answer = "PONG\n"
        elif command == "STATUS":
            answer = f"wpa_state={state}\naddress=02:00:00:00:00:02\n"
            if state == "COMPLETED":
                answer += f"ssid={joined}\n"
        elif command == "LIST_NETWORKS":
            rows = [f"{number}\t{name}\tany\t\n" for number, name in enumerate(points or {})]
            answer = "network id / ssid / bssid / flags\n" + "".join(rows)
        elif command.startswith("REMOVE_NETWORK "):
            assert points is not None
            del points[list(points)[int(command.split()[1])]]
            write("knows.json", json.dumps(list(points)))
        elif command == "SCAN_RESULTS":
            answer = "bssid / frequency / signal level / flags / ssid\n" + "".join(
                f"02:00:00:00:00:0{i}\t{n.get('frequency', 2412)}\t{n.get('signal', -50 - i)}"
                f"\t{n.get('flags', '[WPA2-PSK-CCMP][ESS]')}\t{name.encode().decode('latin-1')}\n"
                for i, (name, n) in enumerate(seen().items())
            )
        elif command.startswith("SET_NETWORK 0 "):
            name, value = command.split(maxsplit=3)[2:]
            given[name] = value
        sock.sendto(answer.encode("latin-1"), client)
        if command == "SCAN":
            sock.sendto(b"<3>CTRL-EVENT-SCAN-RESULTS ", client)
        if command == "SELECT_NETWORK 0":
            for name in ("ssid", "psk", "mode", "key_mgmt", "proto"):
                given[name] = (re.search(rf'^ {name}="?(.*?)"?$', text, re.MULTILINE) or ["", ""])[1]
            write("own.json", json.dumps(given))
            tell("<3>AP-ENABLED ")


if __name__ == "__main__":
    main()
