"""The second line of the robot's display: how to reach the robot, or what is wrong (sections 13.3 and 13.4)."""

import re

from hexodus_robot.messages.network import NetworkTold
from hexodus_robot.messages.update import SetupResult
from hexodus_robot.web.address import PORT
from hexodus_robot.web.first_setup import OWN_ADDRESS

WIDTH = 18
WHY = {
    "wrong_password": "wrong password?",
    "not_found": "network not found",
    "no_address": "no address given",
    "failed": "could not join",
}


def lines(
    name: str,
    addresses: list[str],
    setup: SetupResult | None,
    told: NetworkTold | None = None,
    *,
    locked: bool = False,
    wifi: bool = True,
    short: bool = False,
    renamed: str = "",
) -> list[str]:
    """Shown one after the other. `locked`: the robot has a page and no password. `wifi`: its computer has a card.
    `short`: the page needs no port. `renamed`: the network calls this robot so."""
    told = told or NetworkTold(format=1)
    shown: list[str] = []
    if setup and not setup.ok:
        line = re.search(r"\bline (\d+)", setup.message)
        shown.append(f"Setup file line {line[1]}" if line else "Setup file: error")
        if setup.short:
            shown.append(setup.short)
    if told.failed and told.own_wifi != "joining":
        shown += ["Wi-Fi failed:", WHY[told.failed]]

    if told.own_wifi == "joining":
        shown.append("Joining Wi-Fi...")
    elif locked and told.own_wifi == "joined":
        shown += ["Open in a browser:", OWN_ADDRESS]
    elif locked and told.own_wifi == "open":
        shown += ["Join the Wi-Fi", name, "Wi-Fi password:", told.wifi_code, told.wifi_code]
    elif not addresses and not wifi:
        shown += ["No network.", "Plug in a cable"]
    elif locked and told.code and addresses:
        shown += ["Open in a browser:", *_address(f"{renamed or name}.local", short)]
        for address in addresses:
            shown += _address(f"or {address}", short)
        shown.append(f"code {told.code}")
    elif locked and told.closed:
        shown += ["Setup closed.", "Switch off and on"]
    else:
        page = setup is not None and setup.page
        if renamed:
            shown += ["name used twice", f"now {renamed}"]
        whole = f"{name}.local"
        shown.append(whole if page and short and len(whole) <= WIDTH else name)
        for address in addresses:
            shown += _address(address, short or not page)  # without a page it is for SSH
        if not page:
            shown.append("Web page: off")
    return [re.sub(r"[^ -~]", "?", text)[:WIDTH] for text in shown]


def _address(host: str, short: bool) -> list[str]:
    if short:
        return [host]
    both = f"{host}:{PORT}"
    return [both] if len(both) <= WIDTH else [host, f"port {PORT}"]
