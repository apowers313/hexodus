# Raspberry Pi 5

**Status: untested.** Nobody has run rospider-os on this board. The project does not own one. The numbers in `board.toml` come from the maker's documents and from judgment.

The host is the maker's 64-bit system or Ubuntu for the Raspberry Pi, with systemd 252, Python 3.11 or later, and netplan. To try it:

1. Write the system to a card and put your SSH key on the board. Switch on the serial port of the pins (`dtparam=uart0=on` in `config.txt`) and take the login off it.
2. In a copy of this repository on the board: `host/get-gh`, then `host/install --board raspberry-pi --robot rospider --power lipo-3s --owner YOUR-ACCOUNT`, as administrator. It names packages that are missing.
3. `deploy/build-release --board raspberry-pi`, then add and start the release as in [docs/how-to/own-release.md](../../docs/how-to/own-release.md).
4. `python3 tests/board/check.py`, and tell the project what it printed. With that the board becomes "reported".

Everything is computed on the processor. Security updates of the system install themselves, except the kernel. A new system has no automatic way back on this board. Keep a second card.
