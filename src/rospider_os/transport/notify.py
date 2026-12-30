"""Messages to systemd: READY=1, WATCHDOG=1, STATUS=... (sd_notify without a library)."""

import os
import socket


def notify(message: str) -> bool:
    """False when no systemd is listening, as on a laptop."""
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return False
    if address.startswith("@"):  # a name without a file
        address = "\0" + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_CLOEXEC) as sender:
        sender.sendto(message.encode(), address)
    return True
