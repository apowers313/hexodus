# NVIDIA Jetson Nano

**Status: in work.** Developer Kit with 4 GB, revision B01. The project owns one. What ran on it so far, on 2026-12-29 and 30, was a trial system made with the forerunners of the scripts in this folder; ARCHITECTURE.md, section 20.3, has the measurements.

| Part | State |
|---|---|
| Kernel 7.3.11 with GPU, camera, Wi-Fi, watchdog, power limits | Ran on the robot, from the same sources and settings. The packages made by `kernel/` differ in build date and host name and have not been started there. Built twice, they were the same to the byte |
| Starter on the first partition, second system partition, way back | Ran on the robot. `starter/init` was laid out anew since then, with the same steps |
| CUDA 12.9 and the driver libraries | Ran on the robot. `gpu/get-parts` gives the same files |
| Whole system from `card/build-system` | Its forerunner was built twice on the robot. This version, with setup service, firewall and update service, has not been built yet |
| Whole new card from `card/make-image` | The same four partitions were made in a file on an x86 computer, with a tiny file tree and smaller sizes for the two systems. The sizes of today were only added up (28.5 of 29 GB). No card was made |
| `tests/board/check.py` | Not run yet |

Kernel series: 7.3, supported to October 2028. Host services beyond the common ones: `nano-power` (slows processor and GPU down when the input voltage falls), `wake-gpu` (first use of the GPU), `starter-watchdog-off` and `mark-good` (tell the starter that this system works).

## Make the system

On any Linux computer; about 40 minutes on 8 cores and 8 GB in `build/jetson-nano/`:

```sh
boards/jetson-nano/kernel/build-kernel      # Debian package linux-nano
boards/jetson-nano/kernel/build-gpu-driver  # Debian package nvgpu-nano
boards/jetson-nano/gpu/get-parts            # libraries and CUDA, from NVIDIA to you. You accept NVIDIA's license terms
```

Then on an arm64 computer with Ubuntu 26.04 and mkosi 26 (the robot will do), with this repository and its `build/jetson-nano/`:

```sh
deploy/build-release --board jetson-nano     # the programs of the robot; about 10 minutes and 8 GB
sudo boards/jetson-nano/card/build-system --power lipo-3s --release build/release/rospider-os-jetson-nano.list
```

Without `--release` the system starts, but has no page and no programs, and nothing can be installed from a page. [docs/how-to/own-release.md](../../docs/how-to/own-release.md) adds a release later, over SSH.

`versions.env`, `gpu/parts.txt` and the date in `card/mkosi.sandbox/` name everything that comes from outside, with checksums. The same files give the same packages.

**Do not pass the result on.** NVIDIA's files in it are for whoever downloaded them.

## A new card from nothing

```sh
sudo boards/jetson-nano/card/make-image      # build/jetson-nano/card.img, 29 GB
```

Write the file to a card with Raspberry Pi Imager or a similar program. Open the partition `ROBOT-SETUP` on any computer, fill in `setup.toml` with your network and SSH key, put the card into the robot and switch it on. The built-in memory of the Nano is not changed: another card starts the other system. It must hold the boot loader of NVIDIA's JetPack 4.

| Partition | Content |
|---|---|
| 1 `rescue` | The starter: a small program that the built-in memory starts. It loads the kernel of the chosen system |
| 2 `ROBOT-SETUP` | The setup file |
| 3 `system-a`, 4 `system-b` | One system that runs, and room for the next |

## A newer system, on the running robot

Lay the robot down and turn off its motors.

```sh
sudo boards/jetson-nano/card/put-on-spare
sudo systemctl reboot
```

It works only while the running system is the good one, because it erases the other. A minute after a healthy start that is so; `journalctl -u mark-good` tells it. It writes to the partition that is not running, and copies network, keys, settings, releases and calibration. Recordings stay on the old partition. The new system is tried once. If it is healthy for a minute, it becomes the good one. Otherwise the next start uses the old one; switch the robot off and on if it hangs longer than two minutes.

To choose by hand: `sudo mount /mnt/rescue`, then write `system-a` or `system-b` into `/mnt/rescue/good`.

## The GPU part of our own programs

NVIDIA's compiler is on the card, not in the release. Once after the first start, and again when `compute/` changes:

```sh
sudo boards/jetson-nano/gpu/build-compute
```

## A newer kernel

See [kernel/patches/README.md](kernel/patches/README.md). Raise `KERNEL_REVISION` when anything but the version changes.

## Licenses

The kernel, its patches and NVIDIA's kernel driver are under the GPL, version 2 ([kernel/COPYING](kernel/COPYING)). The voltage watcher `power-limit` is from another project under the MIT license; its text lies beside it.
