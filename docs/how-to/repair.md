# Replace a servo, or start again on a new card

**Nobody has done this on a real robot** with this software. Unplug the battery before you open anything.

## Replace a servo

This software never writes anything into a servo ([why](../decisions/0016-no-servo-settings-written.md)). A new servo has a number from the
factory, and must first get the number of the old one.

1. Look up the number: on the page under **Legs**, or in [robot.toml](../../robots/rospider/robot.toml).
2. Set it with a tool for these servos, **with only this one servo connected**. If others are connected, all of them may get the same
   number, and to repair that you must take the robot apart. If you use such a tool on the robot itself, its programs must not run:
   `sudo systemctl stop rospider.target`.
3. Mount it, connect it, and start the robot on a stand. Stand up there. If the leg looks different from the others, the servo sits wrongly on its axis: mount it again.
4. If you want exact angles, or if the page says that a joint has another servo, calibrate.

## Calibrate

The robot works without this. Servos sit on their axes with a small error, and a calibration corrects it, up to one degree. It also narrows the range of each joint to what you
show, and makes the tilt reading more exact. On the page: **Settings**, **Calibration**. The motors are off the whole time; you turn the joints.

| Step | You do |
|---|---|
| Put the robot on a stand | all feet hang free |
| Measure the joints | turn each joint slowly by hand to both of its ends. The page ticks off what it has seen |
| Set the zero pose | turn legs and limb until they look like the drawing. The page says which joint is too far off |
| Set level | take the robot off the stand and lay it on level ground |

Then press **Restart programs**. The measurement lies in `/var/lib/rospider/web/calibration.toml`. Keep a copy.

## Start again on a new card

Your own things are in a few places on the robot. Copy them from time to time:

| | |
|---|---|
| `/etc/rospider/robot.toml` | settings |
| `/etc/rospider/gaits/`, `/etc/rospider/ros/` | own gaits and ROS programs |
| `/var/lib/rospider/web/calibration.toml` | the calibration, if you made one |
| `/srv/` | own programs, if you put them there |

On a new card ([Jetson Nano](jetson-nano.md)), copy them back after the first start, as administrator. A calibration must belong to the
account of the web program: `sudo chown rospider-web: /var/lib/rospider/web/calibration.toml`. Then run `sync`, or a power cut within the next half minute can
leave the copies empty, and start the robot again.

Password, program key and certificate are not among them. The new card makes new ones.

## The robot does not start

- **The page is gone, SSH works:** `systemctl --failed` and `journalctl -b -u 'rospider*'` say what is wrong. Go back to the release
  before: [which release starts](own-release.md).
- **SSH does not answer:** the display of the robot shows its name, or the line of `setup.toml` that is wrong. Put the card into a computer
  and read `result.txt` beside [the setup file](setup-file.md).
- **Nothing answers:** wait five minutes, because a start after a power cut may have to repair the card. Then switch it off and on once more. When a Nano cannot read its system, it takes the other one on the card by itself, if
  there is one, and it leaves a new system that never became healthy. If still nothing answers, use a second card.
- **The page says that the calibration is damaged:** the robot works without it. Calibrate again, or delete `/var/lib/rospider/web/calibration.toml`, and restart the programs.
