# Put a release on the robot by hand

For a release that you built yourself, or when the page does not work any more. You need SSH and the administrator's rights.

1. Build it, on the robot or on another computer with the same type of processor: `deploy/build-release --board jetson-nano`. It takes about 10 minutes and 8 GB, and names tools that are missing.
2. Copy `rospider-os-VERSION-BOARD.squashfs` and `rospider-os-BOARD.list` from `build/release/` into one folder on the robot.
3. Lay the robot down and turn off its motors.
4. On the robot:

   ```sh
   sudo PYTHONPATH=/usr/lib/rospider-host python3 -m rospider_host add rospider-os-jetson-nano.list
   sudo PYTHONPATH=/usr/lib/rospider-host python3 -m rospider_host use VERSION
   ```

The first release on a robot is started at once. Every later one is tried: it must work within five minutes, or the robot goes back to the one before. Until that is decided, no other release can be tried. `journalctl -u rospider-trial` says why. If the SSH connection breaks during `use`, restart the computer: the good release starts.

**Which release starts** stands in `/var/lib/rospider-host/release`, one line each for `good` and `previous`. Only the administrator can change this file. To start another release that lies in `/var/lib/rospider-host/releases/`, name it in the line `good` and restart the computer.

A release without the signature of the project is accepted here, because you are the administrator, and never from the page.

# Start a ROS program of your own on the robot

Put an executable file into `/etc/rospider/ros/`, for example `follow`, and start it with `sudo systemctl start rospider-ros@follow`. It runs inside the release with ROS 2, beside the bridge, on a network that no other computer can reach. It may use 300 MB, and is not started again when it ends.
