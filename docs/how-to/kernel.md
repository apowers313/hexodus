# Update the kernel of the Nano

The system for the Jetson Nano has its own build of the Linux kernel, with patches. On other boards the kernel comes from the maker of the
board, and this page is not for you.

**What was tried:** building version 7.3.11 with these scripts, on a PC and with 8 cores in a quarter of an hour, and running it on the robot. The project
has moved once from one series to the next, from 7.2 to 7.3.

## 1. Choose the version

The Nano follows the long-term series 7.3. Find its newest version on [kernel.org](https://www.kernel.org). In
`boards/jetson-nano/versions.env` change:

| | |
|---|---|
| `KERNEL` | the version |
| `KERNEL_SHA256` | the checksum of the `.tar.xz` file, from `sha256sums.asc` in its folder on kernel.org |
| `KERNEL_DATE` | today |
| `KERNEL_REVISION` | 1 |

If only a patch or a setting changes, raise `KERNEL_REVISION` and leave the rest.

## 2. Build it

```sh
boards/jetson-nano/kernel/build-kernel
boards/jetson-nano/kernel/build-gpu-driver
```

The first one stops with a clear message in two cases:

- **"Does not fit"**: a patch no longer applies. If the new kernel already has its content, delete it. Otherwise repair it.
  [What each patch is for](../../boards/jetson-nano/kernel/patches/README.md).
- **"Settings that Linux ... does not take over"**: a setting has a new name or is gone. Correct `boards/jetson-nano/kernel/config`.

The second one builds NVIDIA's driver for this kernel. A new series can break it. Warnings of the compiler are normal.

The results are two packages in `build/jetson-nano/packages/`.

## 3. Try it on the robot

Lay the robot down and turn its motors off. Build the whole system and write it to the partition that is not in use, as
[boards/jetson-nano](../../boards/jetson-nano/README.md#make-the-system) says. The new system is tried once. If it is not healthy for a
minute, the next start uses the old one.

After the start, `uname -r` tells the version. Then:

```sh
sudo python3 tests/board/check.py
```

Look also at camera, lidar and Wi-Fi on the website.

## 4. Write it down

In `boards/jetson-nano/README.md`: the version, the date, what you tried. In `CHANGELOG.md`: one line.
