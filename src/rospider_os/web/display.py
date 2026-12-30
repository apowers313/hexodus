"""The second line of the robot's display: name and address in turn, or what is wrong with the setup file (13.3)."""

import re

from rospider_os.messages.update import SetupResult

WIDTH = 18
PORT = 8443


def lines(name: str, addresses: list[str], setup: SetupResult | None) -> list[str]:
    """Shown one after the other."""
    shown: list[str] = []
    if setup and not setup.ok:
        line = re.search(r"\bline (\d+)", setup.message)
        shown.append(f"setup.toml line {line[1]}" if line else "setup.toml: error")
    shown.append(name)
    page = setup is not None and setup.page
    for address in addresses:
        both = f"{address}:{PORT}"
        if not page:
            shown.append(address)  # for SSH
        else:
            shown += [both] if len(both) <= WIDTH else [address, f"port {PORT}"]
    if not page:
        shown.append("Web page: off")
    return [re.sub(r"[^ -~]", "?", text)[:WIDTH] for text in shown]
