"""The second line of the robot's display: name and address in turn, or what is wrong with the setup file (13.3)."""

import re

from rospider_os.messages.update import SetupResult
from rospider_os.web.address import PORT

WIDTH = 18


def lines(
    name: str, addresses: list[str], setup: SetupResult | None, *, short: bool = False, renamed: str = ""
) -> list[str]:
    """Shown one after the other. `short`: the page needs no port. `renamed`: the network calls this robot so."""
    shown: list[str] = []
    if setup and not setup.ok:
        line = re.search(r"\bline (\d+)", setup.message)
        shown.append(f"setup.toml line {line[1]}" if line else "setup.toml: error")
    page = setup is not None and setup.page
    if renamed:
        shown += ["name used twice", f"now {renamed}"]
    whole = f"{name}.local"
    shown.append(whole if page and short and len(whole) <= WIDTH else name)
    for address in addresses:
        both = f"{address}:{PORT}"
        if not page or short:
            shown.append(address)  # for SSH, or with nothing to add
        else:
            shown += [both] if len(both) <= WIDTH else [address, f"port {PORT}"]
    if not page:
        shown.append("Web page: off")
    return [re.sub(r"[^ -~]", "?", text)[:WIDTH] for text in shown]
