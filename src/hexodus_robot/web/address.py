"""Where people find the page: https://NAME.local where the host sends the ports of the web here, else with :8443.

An older host system does not know the short address (section 14)."""

import re

from hexodus_robot import paths

PORT = 8443  # where `web` listens. It has no right to a number under 1024
PLAIN_PORT = 8080  # what comes for port 80 arrives here and is sent on


def is_short() -> bool:
    """The host tells that its firewall sends 443 and 80 to us."""
    return (paths.run_dir() / "short-address").exists()


def of(name: str, short: bool) -> str:
    return f"https://{name}.local" if short else f"https://{name}.local:{PORT}"


def to_open(name: str, short: bool) -> str:
    """What a person is told to open. Without https: Apple's browsers hang at https and a name whose certificate they do
    not know (first_setup.hangs_at_a_name), and the page that answers here leads everybody on."""
    return f"http://{name}.local" if short else of(name, short)


def renamed(name: str) -> str:
    """The name that the network gave this robot because another computer had its own first; else empty."""
    try:
        text = (paths.run_dir() / "name-in-network").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    found = re.fullmatch(r's "([\w-]{1,63})"\s*', text, re.ASCII)
    return found[1] if found and found[1].lower() != name.lower() else ""
