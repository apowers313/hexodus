# Use another computer board

Everything about a computer board is in one folder, `boards/<name>/`. If you must change something elsewhere, that is a fault of ours:
[tell us](../../CONTRIBUTING.md#report-a-fault).

The board needs 64-bit ARM, or x86-64, and a Linux with systemd 252, Python 3.11 and netplan, or newer. Ubuntu 24.04 will do.

**Not tried:** only the Jetson Nano has run in a robot. The folders for [Jetson Orin Nano](../../boards/jetson-orin/README.md) and
[Raspberry Pi 5](../../boards/raspberry-pi/README.md) were written from documents. If you have one of these, begin with step 3.

## 1. Describe it

Copy `boards/raspberry-pi/` to a folder with the name of your board, and correct `board.toml`:

| Entry | |
|---|---|
| `name` | the same as the folder |
| `ports.header-serial` | the serial port on the pins, where the lidar is connected |
| `run.control_core` | a processor core for the programs that move the robot |
| `run.other_cores` | the cores for everything else |
| `run.memory_mib` | how much memory each program may use |
| `compute.backend` | `cpu`, or `cuda` with an NVIDIA graphics processor. Then also `host_libraries`: a file that names the folder of its driver |
| `watchdog` | whether the board restarts itself after a hang, and after how many seconds |

## 2. Say what is known

In the `README.md` beside it: `**Status: untested.**`, what the board is, and how to install its system.

## 3. Install

On the board, in a copy of this repository, as its administrator. Your SSH key must already be on it, because signing in with a password ends here.

```sh
host/get-gh
sudo host/install --board my-board --robot rospider --power lipo-3s --owner YOUR-ACCOUNT
deploy/build-release --board my-board
```

The second line names what is missing, before it changes anything. Then [add the release](own-release.md), put your SSH key into [the setup file](setup-file.md), and start the
computer again.

## 4. Prove it

```sh
sudo python3 tests/board/check.py
```

It asks for everything a board folder promises: ports, accounts, priority, the release, the watchdog, the graphics processor, open network ports.
It also listens to the guard for a minute and measures whether the computer keeps the times that a robot needs. Walk with the page meanwhile, on the stand. `--minutes 30` listens longer; `--kill` measures how
soon the programs of the sensors and of the page come back.
When every line is good, change the status to "reported", with date and revision, and send us the folder and what the check printed.

More about the parts: [section 11.8 of the architecture](../../ARCHITECTURE.md#118-board-support).
