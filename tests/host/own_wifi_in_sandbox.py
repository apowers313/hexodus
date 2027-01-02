"""The robot's own Wi-Fi with the real systemd-networkd and nft of Ubuntu 26.04. Run by test_network.py.

Two network namespaces joined by a cable that is called wlan0 at the robot's end: only the radio is missing. The
computer asks for an address and tries every door. Prints one JSON object with what it got.
"""

import json
import os
import select
import socket
import struct
import subprocess
import sys
import threading
from pathlib import Path

sys.path.insert(0, "/src/host")
sys.path.insert(0, "/src/client/tests")
from patience import HANG
from rospider_host import network
from rospider_host.setup import PAGE_RULES


def sh(command: str, give: str = "", keep: tuple[int, ...] = ()) -> str:
    done = subprocess.run(["sh", "-c", command], input=give, pass_fds=keep, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"{command}: {done.stderr}")
    return done.stdout


def dhcp(sock: socket.socket, mac: bytes, kind: int, more: bytes = b"") -> tuple[str, dict[int, bytes]]:
    """Sends DISCOVER (1) or REQUEST (3) until something answers."""
    head = struct.pack("!BBBBIHH", 1, 1, 6, 0, 1234, 0, 0x8000) + bytes(16) + mac + bytes(202)
    options = bytes([99, 130, 83, 99, 53, 1, kind, 55, 5, 1, 3, 6, 42, 15]) + more + b"\xff"
    while True:  # as every computer does, once a second
        sock.sendto(head + options, ("255.255.255.255", 67))
        try:
            data = sock.recv(2000)
        except TimeoutError:
            continue
        rest, found = data[240:], dict[int, bytes]()
        while rest and rest[0] != 255:
            found[rest[0]], rest = rest[2 : 2 + rest[1]], rest[2 + rest[1] :]
        return socket.inet_ntoa(data[16:20]), found


def serve(port: int) -> None:
    listener = socket.create_server(("0.0.0.0", port))

    def answer() -> None:
        while True:
            sock, _ = listener.accept()
            sock.sendall(str(port).encode())
            sock.close()

    threading.Thread(target=answer, daemon=True).start()


def reached(port: int, open_: int) -> int:
    """Which port of the robot answered. 0: none. `open_`: one that answers, and by then the other would have, too."""
    with socket.socket() as sock, socket.socket() as later:
        sock.setblocking(False)
        sock.connect_ex(("192.168.7.1", port))
        later.settimeout(HANG)
        later.connect(("192.168.7.1", open_))
        if not select.select([], [sock], [], 0)[1] or sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR):
            return 0
        sock.settimeout(HANG)
        return int(sock.recv(10))


def main() -> None:
    os.umask(0o022)
    sh("mount -t tmpfs run /run && mkdir -p /run/systemd/network /run/systemd/netif /run/test")
    # Here is no account but root.
    sh("sed 's/^systemd-network:.*/systemd-network:x:0:0::\\/:\\/bin\\/sh/' /etc/passwd > /run/test/passwd")
    sh("mount --bind /run/test/passwd /etc/passwd")
    os.unshare(os.CLONE_NEWNET)  # type: ignore[attr-defined]
    computer = os.open("/proc/self/ns/net", os.O_RDONLY)
    os.unshare(os.CLONE_NEWNET)  # type: ignore[attr-defined]
    robot = os.open("/proc/self/ns/net", os.O_RDONLY)
    sh("mount -t sysfs -o ro sys /sys && ip link set lo up && ip link add wlan0 type veth peer name other")
    sh(f"ip link set other netns /proc/self/fd/{computer}", keep=(computer,))
    sh("nft -f /src/host/files/etc/rospider-host/firewall.nft && nft -f -", give=PAGE_RULES)
    sh("nft -f -", give=network.OWN_RULES % (("wlan0",) * 4))
    Path("/run/systemd/network/05-own.network").write_text(network.OWN_NETWORK % "wlan0")
    with Path("/run/test/log").open("w") as log:
        networkd = subprocess.Popen(["/usr/lib/systemd/systemd-networkd"], stderr=log)
    for port in (22, 80, 443, 8080, 8081, 8443):
        serve(port)

    os.setns(computer)  # type: ignore[attr-defined]
    sh("ip link set lo up && ip link set other up && ip address add 192.168.7.250/24 dev other")
    mac = bytes.fromhex(sh("ip -o link show other").split("link/ether ")[1].split()[0].replace(":", ""))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"other")
        sock.bind(("", 68))
        sock.settimeout(1)  # and then asks again
        address, offer = dhcp(sock, mac, 1)
        again = b"\x32\x04" + socket.inet_aton(address) + b"\x36\x04" + offer[54]
        lease, given = dhcp(sock, mac, 3, again)
    found: dict[str, object] = {"address": lease, "kind": given[53][0], "options": sorted(given)}
    found["open"] = {port: reached(port, 80) for port in (22, 80, 443, 8080, 8081, 8443)}

    os.setns(robot)  # type: ignore[attr-defined]
    sh("nft -f - ", give=network.NO_OWN_RULES)
    sh("nft -f - ", give=network.NO_OWN_RULES)  # also when there is nothing to take back
    os.setns(computer)  # type: ignore[attr-defined]
    found["closed"] = {port: reached(port, 22) for port in (22, 80, 443, 8080, 8081, 8443)}
    networkd.terminate()
    networkd.wait()
    print(json.dumps(found))


if __name__ == "__main__":
    main()
