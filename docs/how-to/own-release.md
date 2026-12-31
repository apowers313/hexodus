# Put a release on the robot by hand

For a release that you built yourself, or when the page does not work any more. You need SSH and the administrator's rights.

1. Give it a number of its own: `version` in `pyproject.toml`. The robot refuses another build under a number that is in use on it.
2. Build it, on the robot or on another computer with the same type of processor: `deploy/build-release --board jetson-nano`. It takes 8 GB and about 10 minutes, on the Nano itself 22, and names tools that are missing.
3. Copy `rospider-os-VERSION-BOARD.squashfs` and `rospider-os-BOARD.list` from `build/release/` into one folder on the robot.
4. Lay the robot down and turn off its motors.
5. On the robot:

   ```sh
   sudo PYTHONPATH=/usr/lib/rospider-host python3 -m rospider_host add rospider-os-jetson-nano.list
   sudo PYTHONPATH=/usr/lib/rospider-host python3 -m rospider_host use VERSION
   ```

Use an added release before you switch the robot off, or add it again: the next start deletes what is not in use.

The first release on a robot is started at once. Every later one is tried: it must work within five minutes, or the robot goes back to the one before. It also goes back when you switch it off meanwhile. Until that is decided, no other release can be tried. `journalctl -u rospider-trial` says why. If the SSH connection breaks during `use`, restart the computer: the good release starts.

**Which release starts** stands in `/var/lib/rospider-host/release`, one line each for `good` and `previous`. Only the administrator can change this file. To start another release that lies in `/var/lib/rospider-host/releases/`, name it in the line `good`, run `sync` and restart the computer. If the file is lost, the newest release in that folder starts.

## A release that needs a newer host

The programs outside the release, such as the setup service, are then too old. In a newer copy of this repository on the robot, with
the names of your computer board, robot and power:

```sh
sudo host/install --board jetson-nano --robot rospider --power lipo-3s
```

Then start the computer again. Settings and keys stay. On a Jetson Nano a
[newer system](../../boards/jetson-nano/README.md#a-newer-system-on-the-running-robot) brings the newer host with it.

## A release without a signature

A release without the signature of the project is accepted here, because you are the administrator, and never from the page.
