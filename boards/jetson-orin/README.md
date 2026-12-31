# Jetson Orin Nano

**Status: untested.** Nobody has run rospider-os on this board. The project does not own one. The numbers in `board.toml` come from NVIDIA's documents and from judgment.

The host is NVIDIA's own Ubuntu. It must be JetPack 7.2 or later, which is Ubuntu 24.04. JetPack 6 is Ubuntu 22.04, whose Python 3.10 is too old for the host services; `host/install` says so. To try it:

1. Install JetPack 7.2 and put your SSH key on the board.
2. In a copy of this repository on the board: `host/get-gh`, then `host/install --board jetson-orin --robot rospider --power lipo-3s --owner YOUR-ACCOUNT`, as administrator. It names what is missing. With `--release FILE.list --unsigned` it also adds the release of step 4, if you build that first.
3. `NVCC=nvcc ARCH=87 compute/cuda/build /opt/rospider/compute` for the GPU part. Without it everything is computed on the processor.
4. `deploy/build-release --board jetson-orin`, then add and start the release as in [docs/how-to/own-release.md](../../docs/how-to/own-release.md).
5. `python3 tests/board/check.py`, and tell the project what it printed. With that the board becomes "reported".

Security updates of the system install themselves, except the kernel and NVIDIA's driver. A new system has no automatic way back on this board. Keep a second card.
