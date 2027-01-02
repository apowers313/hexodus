# NVIDIA Jetson Nano

To put the software on your robot, read [Put it on a Jetson Nano](../../docs/how-to/jetson-nano.md). This page is the reference behind it.

**Status: works.** Developer Kit with 4 GB, revision B01. The project owns one, in a ROSpider. The system of this folder has run on it since 2026-12-30, and the robot walked on the floor with it on 2026-12-31.

| Part | State |
|---|---|
| Kernel 7.3.11, GPU driver, starter, two systems, way back | Run on the robot |
| Release, from `deploy/build-release` | Built on the robot in 22 minutes, 189 MB |
| Whole system, from `card/build-system` and `card/put-on-spare` | Built on the robot in 6 minutes, written in 1.5. All programs run 25 s after the start. `tests/board/check.py`: all good |
| System for the release page: `gpu/get-parts --to-publish`, `card/pack-system`, `card/put-on-spare FILE.list` | GitHub built, packed and signed it three times as a trial on 2027-01-02. An earlier one was looked through and started in an emulated arm64 computer, and written and started in the tests with power cuts. Never started on a Nano |
| Whole new card from `card/make-image` | The partitions were made in a file on an x86 computer, with smaller sizes, and an emulated computer starts from them, also when `robot-data` is unreadable. No card was made |
| New starter, `starter/init`, which repairs a system that it cannot open, and takes the other when that does not help | Tried in tests and in an emulated computer. An earlier version, without both, is in use. `put-on-spare` does not replace it |
| Check of the file system at every start, SSH keys after a first start that was cut off | Tried with this kernel in an emulated computer. Not on the robot |

Measured with four busy processes beside all readers, 60 s:

| | |
|---|---|
| Camera, 640 by 400: JPEG; raw color with depth; features by the GPU | 14.6, 14.3 and 14.6 a second. Longest pause 0.18 s |
| Age of a color picture when a program on the robot has it, without the load | 11 ms (its exposure and transfer not counted) |
| Lidar | 9.9 scans a second |
| Rounds of the guard that were late | 0 |
| Free memory; processor | 2.8 GB; 52 C |
| Features, GPU against processor | the same bytes; 2.3 to 8.3 ms against 2.9 to 24.6 ms |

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
deploy/build-release --board jetson-nano     # the programs of the robot; 8 GB, on the robot 22 minutes
sudo boards/jetson-nano/card/build-system --power lipo-3s --release build/release/hexodus-robot-jetson-nano.list --unsigned
```

`deploy/build-release --quick` keeps what comes from outside, so that the next build makes only our own programs. Without `--release` the system starts, but has no page and no programs, and nothing can be installed from a page. [docs/how-to/own-release.md](../../docs/how-to/own-release.md) adds a release later, over SSH.

`versions.env`, `gpu/parts.txt` and the date in `card/mkosi.sandbox/` name everything that comes from outside, with checksums. The same files give the same packages.

**Do not pass the result on.** CUDA in it is for whoever downloaded it. With `gpu/get-parts --to-publish` it stays out: so GitHub builds the system for the release page. `sudo boards/jetson-nano/card/may-be-published build/jetson-nano/system` looks for what must not go to others, and for the [licenses](#licenses) of what may.

## A new card from nothing

```sh
sudo boards/jetson-nano/card/make-image      # build/jetson-nano/card.img, 29 GB
```

Write the file to a card with Raspberry Pi Imager or a similar program. Put the card into the robot, switch it on, and [set it up in a browser](../../docs/how-to/first-start.md#1-set-it-up-in-a-browser). For SSH, put your key into `setup.toml` on the drive `ROBOT-SETUP` first. The built-in memory of the Nano is not changed: another card starts the other system. It must hold the boot loader of NVIDIA's JetPack 4.

| Partition | Content |
|---|---|
| 1 `rescue` | The starter: a small program that the built-in memory starts. It loads the kernel of the chosen system |
| 2 `ROBOT-SETUP` | The setup file |
| 3 `system-a`, 4 `system-b` | One system that runs, and room for the next: 8 GB each |
| 5 `robot-data` | What is yours: the recordings with pictures and videos, `/home` and `/srv`. No newer system touches it. It takes the rest of the image: 12 GB, and more on a larger card with `make-image 58G` |

If the robot cannot open `robot-data`, it starts all the same, and then `/home`, `/srv` and **Media** seem empty. `findmnt /data` tells whether it is there. Such a robot takes no newer system: the one it runs stays the good one, and a new one is tried once and left again, because it does not count as healthy (`journalctl -u mark-good`). To mend the partition, over SSH:

```sh
sudo fsck.ext4 -f /dev/disk/by-partlabel/robot-data
sudo systemctl reboot
```

If that does not help, what is on it is lost to the robot: [start again on a new card](../../docs/how-to/repair.md#start-again-on-a-new-card).

Cards written before 2027-01-01 have no such partition, and go on working as before. To get one, make a new card and [copy your things over](../../docs/how-to/repair.md#start-again-on-a-new-card). It is not made on a card in use: for that the partition of the way back would have to go.

## A newer system, on the running robot

Lay the robot down and turn off its motors.

```sh
sudo boards/jetson-nano/card/put-on-spare hexodus-system-jetson-nano.list   # from the release page
sudo boards/jetson-nano/card/put-on-spare --unsigned                        # or your own, from build/jetson-nano/system
sudo systemctl reboot
```

For the first, download the three files of `hexodus-system` from the release page into one folder on the robot: `.list`, `.list.sigstore.json` and `.squashfs`. The running system checks that GitHub built them from this project, and refuses anything else. Later the website shows under **Settings**, **System** where the operating system is from; [over SSH](../../docs/how-to/own-release.md#see-what-runs-and-who-built-it) the robot tells it too. To bring your own from another computer, `sudo boards/jetson-nano/card/pack-system` makes the same files there, without a signature; name the list after `--unsigned`.

It works only while the running system is the good one, because it erases the other. A minute after a healthy start that is so, at most ten when the network is late; `journalctl -u mark-good` tells it. Before it writes anything it lists what will not be carried over: packages that you installed, files that you made or changed in `/etc`, `/usr/local`, `/opt` and `/root`, what you told cron to do, units that you switched on or off, and, on a card without the partition `robot-data`, the recordings and the home folders of other accounts than `ubuntu`. It does not look at the rest of `/var`, where programs keep their data. On a terminal it then asks whether to go on. They stay on the old partition until the next new system is written over it.

It writes to the partition that is not running, and copies network, keys, settings, releases and calibration. Without the partition `robot-data` it also copies `/home/ubuntu`, `/srv`, and the pictures and videos under **Media**; a picture that you take after this step stays behind. CUDA comes along too when the new system has none, and so do the files of NVIDIA's driver. When there is no room for all, it says so and changes nothing. The new system is tried once. If it is healthy after a minute, it becomes the good one. Otherwise the next start uses the old one, also when you switched the robot off before that minute was over. If it hangs longer than five minutes, switch the robot off and on.

After a cut of the power the starter may have to repair a system before it can start it. That takes minutes, and the robot's small display shows nothing new meanwhile: leave the robot switched on. A repair that is cut off begins again.

To choose by hand, in one go. **Never switch the robot off while `/mnt/rescue` is mounted**: the old kernel in the Nano's built-in memory may then refuse the card.

```sh
sudo sh -c 'mount /mnt/rescue; echo system-a > /mnt/rescue/good; umount /mnt/rescue'
```

## The GPU part of our own programs

NVIDIA's compiler is on the card, not in the release. Once after the first start, and again when `compute/` changes:

```sh
sudo boards/jetson-nano/gpu/build-compute
```

## The graphics processor, with a system from the release page

Such a system has NVIDIA's driver, but not CUDA, and so not our GPU part either. The camera works, and the ordinary processor computes the features, which takes longer. To use the GPU, fetch CUDA yourself, on the robot, in a copy of this repository. You accept NVIDIA's license terms:

```sh
boards/jetson-nano/gpu/get-parts
sudo cp -r --preserve=mode,links build/jetson-nano/gpu-root/opt build/jetson-nano/gpu-root/etc /
sudo ldconfig
```

Then compile our GPU part as above. A newer system that `put-on-spare` writes keeps both. Nobody has tried this on a robot.

## A newer kernel

See [kernel/patches/README.md](kernel/patches/README.md). Raise `KERNEL_REVISION` when anything but the version changes.

## Licenses

The kernel, its patches and NVIDIA's kernel driver are under the GPL, version 2 ([kernel/COPYING](kernel/COPYING)). The firmware for USB inside the kernel is under [NVIDIA's license for customers](https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/plain/LICENSES/LICENCE.nvidia?h=20261224). It may be passed on unchanged and with this text, which lies in `/usr/share/doc/linux-nano/copyright`. The voltage watcher `power-limit` is from another project under the MIT license; its text lies beside it.

What `gpu/get-parts` fetches from NVIDIA has other terms. Its texts lie in `/usr/share/doc/nvidia-l4t` and `/usr/share/doc/cuda`:

| Files | May they be on the release page? |
|---|---|
| Libraries and firmware of the driver, from the packages `nvidia-l4t-core`, `-cuda` and `-firmware` | Yes. The NVIDIA Driver License Agreement lets everybody "distribute the SOFTWARE provided for use with operating systems distributed under the terms of an OSI-approved open source license", unchanged, when each recipient gets the agreement. Parts of others in `libsensors*` and `libnvdla_runtime.so` are under the Apache License |
| `libnvidia-rmapi-tegra.so` of the same package | No. Its own license: "Any use, reproduction, disclosure or distribution of this material and related documentation without an express license agreement from NVIDIA CORPORATION or its affiliates is strictly prohibited." No other library names it, so no system has it |
| CUDA | No. Its license says of tools like the compiler: "Unless a developer tool is identified in this Agreement as distributable, it is delivered for your internal use only." |

Two more files come unchanged from <https://github.com/Kristianaaron/jetson-nano-omarchy>, commit `e85759ed3d3f35b04bbe0731fe849176ca3e5e4f`, under the MIT license ([its text](gpu/LICENSE.jetson-nano-omarchy)): `gpu/glibc-2.41-math-noexcept.patch`, which lets CUDA 12.6 compile with a new C library, and `kernel/gpu-patches/0001-nvgpu-gm20b-register-the-GPC-clock-without-a-device.patch`. What the second one becomes part of, NVIDIA's kernel driver, is under the GPL.
