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
4. Let the robot check its servos, see below.
5. If you want exact angles, or if the page says that a joint has another servo, calibrate.

## Check the servos

The robot tries its servos by itself; you hold and turn nothing. On the page: **Settings**, **Check servos**. It is never needed. It helps after a repair, or when the robot walks badly.

Put the robot on a flat, firm floor with 40 cm free around and above it, the gripper empty. It takes about three and a half minutes (measured in the simulator):

| Part | Seconds | What moves |
|---|---|---|
| Arm, while the robot lies | 50 | the arm rises, turns each joint by 20 degrees to both sides, opens and closes the gripper partly, and folds |
| Standing up | 6 | everything |
| Six legs, one after the other | 24 each | the foot is lifted by 3 cm, each joint turns by 7 to 10 degrees, and the foot feels for the floor twice |
| Lying down | 6 | everything; then the motors are off |

Stop works all the time. The check also ends when the robot is lifted or tilts, when a servo gets hot or does not answer, and when you close the page. A joint that is held back is not turned further; the check goes on with the others.

| It says | Do |
|---|---|
| did not follow its order | motors off; look whether something is in the way, then cable and screw of the horn |
| does not answer | the plugs of its cable, and of the servo before it |
| horn one tooth off | take the horn off, mount it one tooth farther as the text says, check again. Where it does not say which way, compare the leg with the others |
| rests short of its order | tighten the screw of the horn; the gears may be worn |
| warmed much more than the others | look whether the joint moves freely |
| the feet do not agree about the floor | try a flatter floor |

**Look yourself at what the robot cannot feel:** the middle legs point straight out to the sides, and the folded arm points straight ahead. If not, a hip or a joint of the arm is mounted askew. The robot corrects nothing by itself ([why](../decisions/0023-the-robot-checks-its-servos-and-corrects-nothing.md)).

**Never tried on a real robot.** Its thresholds come from the simulator and a few readings of one robot. What to try first stands in [What is left for later](../later.md).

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
account of the web program: `sudo chown rospider-web: /var/lib/rospider/web/calibration.toml`. Then start the robot again.

Password, program key and certificate are not among them. The new card makes new ones.

## The robot does not start

- **The page is gone, SSH works:** `systemctl --failed` and `journalctl -b -u 'rospider*'` say what is wrong. Go back to the release
  before: [which release starts](own-release.md).
- **SSH does not answer:** the display of the robot shows its name, or the line of `setup.toml` that is wrong. Put the card into a computer
  and read `result.txt` beside [the setup file](setup-file.md).
- **Nothing answers:** switch it off and on once more. A Nano then takes the system before, if it has one. Otherwise use a second card.
