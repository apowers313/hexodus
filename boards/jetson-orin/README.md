# Jetson Orin Nano

**Status: untested.** Nobody has run rospider-os on this board. The project does not own one. The numbers in `board.toml` come from NVIDIA's documents and from judgment.

The host is NVIDIA's own Ubuntu (JetPack 6). To try it:

1. Install JetPack 6 and put your SSH key on the board.
2. In a copy of this repository on the board: `host/install --board jetson-orin --robot rospider --power lipo-3s --owner YOUR-ACCOUNT`, as administrator. It names packages that are missing.
3. `NVCC=nvcc ARCH=87 compute/cuda/build /opt/rospider/compute` for the GPU part. Without it everything is computed on the processor.
4. `deploy/build-release --board jetson-orin`, then add and start the release as in [docs/how-to/own-release.md](../../docs/how-to/own-release.md).
5. `python3 tests/board/check.py`, and tell the project what it printed. With that the board becomes "reported".

A new system has no automatic way back on this board. Keep a second card.
