# Put a release on the robot over SSH

For a release that you built yourself, or when the page does not work any more. You need the SSH key that opens the robot.

1. Build it, on the robot or on another computer with the same type of processor: `deploy/build-release --board jetson-nano`. It takes 8 GB and about 10 minutes, on the Nano itself 22, and names tools that are missing. To try change after change, add `--quick`: it keeps the packages of Ubuntu, ROS and Python, 3 GB, and the next build makes only our own programs. On a PC that took 1 minute instead of 3. The result is the same file.
2. Lay the robot down and turn off its motors.
3. On your computer:

   ```sh
   deploy/side-load --unsigned build/release/hexodus-robot-jetson-nano.list ubuntu@robot-7f3a.local
   ```

`--unsigned` says that you know: nobody has signed this build. The robot refuses it without that word. It runs like any other, under a name with the beginning of its checksum, such as `1.3.0-own.3f2a91c0`. **Settings**, **System** shows "Not signed", and who put it there. The version in `pyproject.toml` can stay as it is.

For a release from the project's page, leave `--unsigned` out and put the three files `.list`, `.list.sigstore.json` and `.squashfs` into one folder. The robot then checks the signature, as the page does.

The first release on a robot is started at once. Every later one is tried: it must work within five minutes, or the robot goes back to the one before. It also goes back when you switch it off meanwhile. Until that is decided, no other release can be tried. When the connection breaks, run the command again. If it says that a release is on trial, or is the good one already, everything was done.

To return to signed software, install a version on the website. **Go back** leads to the one release before, signed or not.

## See what runs and who built it

On the robot:

```sh
sudo PYTHONPATH=/usr/lib/hexodus-host python3 -m hexodus_host status
```

Trust this rather than the page: a release brings a page of its own, which could claim anything.

## On the robot itself

With the files in one folder there:

```sh
sudo PYTHONPATH=/usr/lib/hexodus-host python3 -m hexodus_host add --unsigned hexodus-robot-jetson-nano.list
sudo PYTHONPATH=/usr/lib/hexodus-host python3 -m hexodus_host use VERSION
```

`add` prints the name for `use`. Use an added release before you switch the robot off, or add it again: the next start deletes what is not in use. If the SSH connection breaks during `use`, restart the computer: the good release starts. `journalctl -u hexodus-trial` says why a release was not kept.

**Which release starts** stands in `/var/lib/hexodus-host/release`, one line each for `good` and `previous`. Only the administrator can change this file. To start another release that lies in `/var/lib/hexodus-host/releases/`, name it in the line `good`, run `sync` and restart the computer. If the file is lost, the newest release in that folder starts. The line `highest` keeps the page from installing an older signed release than the robot had already.

## A release that needs a newer host

The programs outside the release, such as the setup service, are then too old. In a newer copy of this repository on the robot, with
the names of your computer board, robot and power:

```sh
host/get-gh
sudo host/install --board jetson-nano --robot rospider --power lipo-3s
```

Then start the computer again. Settings and keys stay. `status` no longer names a builder of the system, because the one who built it did not build this part. On a Jetson Nano a
[newer system](../../boards/jetson-nano/README.md#a-newer-system-on-the-running-robot) brings the newer host with it.

A system that was set up before the project was called Hexodus has other names for its folders and accounts. `host/install` refuses it and changes nothing: only a whole new system replaces that one, and on a Jetson Nano the newer system takes your files along.

**A robot from before 2027** looks for updates at an old address, and `host/install` leaves that file alone, because it is yours. Put this line into `/etc/hexodus-host/release-page`:

```text
https://github.com/apowers313/hexodus/releases
```

## Releases of your own project

A fork on GitHub signs its releases with the same workflow, and robots of this project refuse them. For your own robots, change two files in your fork before you run `host/install` on them: the number of your repository in `host/files/usr/lib/hexodus-host/trusted-build.json`, and the address in `host/files/etc/hexodus-host/release-page`. `gh api repos/OWNER/NAME --jq .id` prints the number.
