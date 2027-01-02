# Start your own program with the robot

Your program then runs on the robot itself, without your laptop. Write and try it with the [simulator](../tutorials/python.md) first.

A program that ends is not started again. That is on purpose: a program that crashes and comes back would walk again by itself.

**What was tried:** the unit files below are checked by a test with systemd's own tool. Nobody has run them on a robot yet.

## A Python program

On the robot, as administrator. The example has the name `my-program`.

1. A folder with its own Python and the package of the robot. `tools/wheels` makes that package on your computer; copy it over.

   ```console
   $ sudo apt install python3-venv
   $ sudo python3 -m venv /srv/my-program/venv
   $ sudo /srv/my-program/venv/bin/pip install hexodus-*.whl
   $ sudo cp program.py /srv/my-program/
   ```

2. An application key for this program, from the page under **Settings**, **Security**, in a file that only the administrator reads:

   ```console
   $ sudo install -m 600 /dev/null /srv/my-program/key
   $ sudo nano /srv/my-program/key
   ```

3. The file `/etc/systemd/system/my-program.service`:

```ini my-program.service
[Unit]
Description=My robot program
After=rospider-guard.service

[Service]
ExecStart=/bin/sh -c 'HEXODUS_KEY=$$(cat %d/key) exec /srv/my-program/venv/bin/python /srv/my-program/program.py'
LoadCredential=key:/srv/my-program/key
DynamicUser=yes
SupplementaryGroups=rospider-ros rospider-sensors
Restart=no
MemoryMax=300M

[Install]
WantedBy=multi-user.target
```

4. Try it: `sudo systemctl start my-program`. What it prints: `journalctl -u my-program`. To start it with the robot from now on:
   `sudo systemctl enable my-program`, then `sync`: files written in the last half minute may be empty after a power cut.

In the program, `Robot()` without an address finds the robot. The two groups in the unit let it move the robot and see pictures and
scans, whether the web server runs or not. An application key is only for what the web server keeps: the pictures and videos on the robot,
`meters()`, `computer()` and `display()`. A program that uses none of these can do without step 2 and the line `LoadCredential`, with
`ExecStart=/srv/my-program/venv/bin/python /srv/my-program/program.py`. A replaced or deleted key does not shut out a program on the robot.

Right after a start the robot may not be ready; catch `ConnectionLost` and try again.

## A ROS program

Put your program into `/etc/rospider/ros/`, for example as `follow`. A Python program needs `#!/usr/bin/env python3` as its first line. Then:

```console
$ sudo chmod 755 /etc/rospider/ros/follow
$ sudo systemctl start rospider-ros@follow
```

It runs inside the release with ROS 2, beside the bridge, on a network that no other computer can reach. It may use 300 MB.

To start it with the robot, give it a unit that starts this one, `/etc/systemd/system/my-follow.service`, and enable that with
`sudo systemctl enable my-follow`:

```ini my-follow.service
[Unit]
Description=Starts the ROS program follow
After=rospider-setup.service rospider-ros-bridge.service

[Service]
Type=oneshot
ExecStart=/usr/bin/systemctl start --no-block rospider-ros@follow.service

[Install]
WantedBy=multi-user.target
```

Two hints:

- Positions of the arm in `/tf` can be 0.4 s late while the robot walks. Wait up to 0.5 s for them.
- When the robot learns the time of day after a start, its clock jumps. Restart ROS programs that keep old positions.

## A changed file of ours

To try a change in one of the robot's own Python programs without building a release, lay your folder over the one in the release. For the
walking program, with a copy of this repository in `/srv/hexodus`, `sudo systemctl edit rospider-motion` and write:

```ini override.conf
[Service]
BindReadOnlyPaths=/srv/hexodus/src/rospider_os/motion:/opt/rospider/venv/lib/python3.14/site-packages/rospider_os/motion
```

Then press **Restart programs** on the website, under **Settings**, **System**. Your copy must be of the same version as the release. `sudo systemctl revert rospider-motion`
takes it away again.

For the web program, use `rospider-web` and `web` in place of `motion`, and add the line `Environment=HEXODUS_OWN_BUILD=1`. Page and log
then say "own build".

Do not do this with the safety program; build a [release](own-release.md). For a changed gait there is
[an easier way](../tutorials/own-gait.md#on-a-real-robot).
