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

A new servo stands on its axis with an error of up to one degree. The robot walks with that, and nothing has to be set by hand.

### Check the servos

The robot tries its servos by itself; you hold and turn nothing. On the page: **Settings**, **Check servos**. It is never needed. It helps after a repair, or when the robot walks badly.

Put the robot on a flat, firm floor with 40 cm free around and above it, the gripper empty. Legs and arm may lie as they are: the robot first raises and folds the arm and draws in the legs, and one that stands lies down before. It takes about three and a half minutes (measured in the simulator):

| Part | Seconds | What moves |
|---|---|---|
| Arm, while the robot lies | 50 | the arm rises, turns each joint by 20 degrees to both sides, opens and closes the gripper partly, and folds |
| Standing up | 6 | everything |
| Six legs, one after the other | 24 each | the foot is lifted by 3 cm, each joint turns by 7 to 10 degrees, and the foot feels for the floor twice |
| Lying down | 8 | everything; then the motors are off |

Stop works all the time. The check also ends when the robot is lifted or tilts, when a servo gets hot or does not answer, and when no page has shown this screen for a minute: closed, hidden, or on another screen. Before that it only pauses, and goes on when you are back. A joint that is held back is not turned further; the check goes on with the others.

| It says | Do |
|---|---|
| did not follow its order | motors off; look whether something is in the way, then cable and screw of the horn |
| does not answer | the plugs of its cable, and of the servo before it |
| horn one tooth off | take the horn off, mount it one tooth farther as the text says, check again. Where it does not say which way, compare the leg with the others |
| rests short of its order | tighten the screw of the horn; the gears may be worn |
| is hot | let it cool down for 15 minutes, then check again |
| the feet do not agree about the floor | try a flatter floor |

**Look yourself at what the robot cannot feel:** the middle legs point straight out to the sides, and the folded arm points straight ahead. If not, a hip or a joint of the arm is mounted askew. The robot corrects nothing by itself ([why](../decisions/0023-the-robot-checks-its-servos-and-corrects-nothing.md)).

**Never tried on a real robot.** Its thresholds come from the simulator and a few readings of one robot. What to try first stands in [What is left for later](../later.md).

### Is a knee or a hip one tooth off?

A servo fits onto its axis in steps of 14.4 degrees. This script turns knees and hips to where metal meets metal and compares the six legs. **It has run only in the simulator.** The robot lies on its
belly, on the floor or on a box, with the arm folded and 25 cm free all round. Stand by with a hand on the power switch. Any key stops it, and so does button K1: the raised leg then goes limp and falls.

```sh
sudo systemctl stop rospider-guard
sudo python3 tests/robot/joint_ends.py --joint lf_knee
```

`--knees` and `--hips` take all six. With `--box 60`, for a box 60 mm high under the belly, a knee shows both of its ends. Upper legs are not measured: their ends lie outside what a servo can report.
Afterward: `sudo systemctl start rospider.target`.

## Set level

Only after the control board was replaced, or when **Home** shows a tilt although the robot lies on level ground:

1. Lay the robot on level ground. Press **STOP** and turn off its motors.
2. On the page: **Settings**, **Tilt sensor**, **Set level**. It takes two seconds.
3. Press **Restart programs**.

The result lies in `/var/lib/rospider/web/calibration.toml`. If that file has parts `[joint.NAME]`, somebody measured joints by hand on a terminal.
They stay in force. After such a servo was replaced, the page says so; then take its part out of the file.

## Start again on a new card

Your own things are in a few places on the robot. Copy them from time to time:

| | |
|---|---|
| `/etc/rospider/robot.toml` | settings |
| `/etc/rospider/gaits/`, `/etc/rospider/ros/` | own gaits and ROS programs |
| `/var/lib/rospider/web/calibration.toml` | what is level, if you set it |
| `/var/lib/rospider/web/page.toml` | below which charge the robot warns, and its chimes, if you set them on the page |
| `/var/lib/rospider/recordings/media/` | pictures and videos; **Media** on the page downloads them too |
| `/srv/`, `/home/ubuntu/` | own programs and files, if you put them there |
| the rest of `/var/lib/rospider/recordings/` | what the robot recorded, if you want to keep it |

`scp` brings them to your computer, for example `scp -r ROBOT:/srv ROBOT:/var/lib/rospider/recordings .` The card that you take out keeps them too.

On a new card ([Jetson Nano](jetson-nano.md)), copy them back after the first start, as administrator. `calibration.toml` and `page.toml` must belong to the
account of the web program: `sudo chown rospider-web: /var/lib/rospider/web/*.toml`, and pictures and videos to that of the recorder:
`sudo chown -R rospider-recorder: /var/lib/rospider/recordings`. Then run `sync`, or a power cut within the next half minute can
leave the copies empty, and start the robot again.

Password, program key and certificate are not among them: a new card is [set up in a browser](first-start.md#1-set-it-up-in-a-browser) like a new robot.

## The robot does not start

- **The page is gone, SSH works:** `systemctl --failed` and `journalctl -b -u 'rospider*'` say what is wrong. Go back to the release
  before: [which release starts](own-release.md).
- **SSH does not answer:** the display of the robot shows its name, why the Wi-Fi failed, or the line of `setup.toml` that is wrong. Put the card into a computer
  and read `result.txt` beside [the setup file](setup-file.md).
- **Nothing answers:** wait five minutes, because a start after a power cut may have to repair the card. Then switch it off and on once more. When a Nano cannot read its system, it takes the other one on the card by itself, if
  there is one, and it leaves a new system that never became healthy. If still nothing answers, use a second card.
- **The page says that the calibration is damaged:** the robot works without it. [Set level](#set-level) again if you had done so, or delete `/var/lib/rospider/web/calibration.toml`, and restart the programs.
  If it names one line of that file, only this entry is not in use: correct it, or take it out.
