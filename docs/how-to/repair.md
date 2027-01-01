# Replace a servo, or start again on a new card

**Nobody has done this on a real robot** with this software. Unplug the battery before you open anything.

## Replace a servo

This software never writes anything into a servo ([why](../decisions/0016-no-servo-settings-written.md)). A new servo has a number from the
factory, and must first get the number of the old one.

1. Look up the number: on the website under **Servos**, or in [robot.toml](../../robots/rospider/robot.toml).
2. Set it with a tool for these servos, **with only this one servo connected**. If others are connected, all of them may get the same
   number, and to repair that you must take the robot apart. If you use such a tool on the robot itself, its programs must not run:
   `sudo systemctl stop rospider.target`.
3. Mount it, connect it, and start the robot on a stand. Stand up there. If the leg looks different from the others, the servo sits wrongly on its axis: mount it again.
4. Let the robot check its servos, see below.

A new servo stands on its axis with an error of up to one degree. The robot walks with that, and nothing has to be set by hand.

### Check the servos

The robot turns every servo through its whole range by itself; you hold and turn nothing. On the website: **Settings**, **Maintenance**, **Check servos**. It is never needed. It helps after a repair, or when the robot walks badly.

Put the robot on a flat, firm floor with 40 cm free around and above it, the gripper empty. Legs and arm may lie as they are: the robot first raises and folds the arm and draws in the legs, and one that stands lies down before. It takes about fourteen minutes (measured in the simulator):

| Part | Seconds | What moves |
|---|---|---|
| Arm, while the robot lies | 140 | the arm rises, turns each joint to both limits of its range, closes and opens the gripper, and folds |
| Standing up | 7 | everything |
| Six legs, one after the other | 100 each | the foot is lifted and feels for the floor twice; then knee, upper leg and hip turn to both sides, high above the floor. A knee, and a front or rear hip, goes slowly on until its own metal ends it, three times |
| After every two legs | 40 | the robot lies down, rests for 30 seconds without force so that the servos cool, and stands up again |
| Lying down | 8 | everything; then the motors are off |

Stop works all the time. The check also ends when the robot is lifted or tilts, when a servo gets hot or does not answer, and when no page has shown this screen for a minute: closed, hidden, or on another screen. Before that it only pauses, and goes on when you are back. A joint that is held back is not turned further; the check goes on with the others.

| It says | Do |
|---|---|
| did not follow its order | motors off; look whether something is in the way, then cable and screw of the horn |
| does not answer | the plugs of its cable, and of the servo before it |
| its horn sits one tooth off (a knee) | nothing at once: the robot reckons with it. To have the whole range back, mount the horn anew and check again |
| horn seems one tooth off | take the horn off, mount it one tooth farther as the text says, check again. Where it does not say which way, compare the leg with the others |
| rests short of its order | look whether a cable or the horn stops it there; tighten the screw of the horn; the gears may be worn |
| was held at ... degrees, inside its range | look whether a cable is too short there, or a thing stood beside the robot; check again. Held at the same place twice, the robot turns that leg joint no farther from then on |
| was held at ... degrees, before its end at ... | a knee stopped past the range it needs, but before its own metal does it: look for a cable or a thing beside the robot; check again. Nothing was changed |
| It was exchanged since then | the servo is another one, so what was measured of the old one is deleted; check again |
| ends ... degrees early or late | compare the cable and the horn with those of the other legs. Nothing was changed |
| met no end | the horn may sit on the wrong tooth; compare the leg with the others |
| three touches found its end at different places | the horn may be loose, or something moved; check again |
| is hot | let it cool down for 15 minutes, then check again |
| the feet do not agree about the floor | try a flatter floor |

**Look yourself at what the robot cannot feel:** the middle legs point straight out to the sides, and the folded arm points straight ahead. If not, a hip or a joint of the arm is mounted askew, and only you can set that right.

**What it sets right by itself:** a knee whose two ends both show that its horn sits up to one tooth off, and the range of a leg joint that is held at the same place in two checks ([why only these](../decisions/0028-the-robot-measures-its-joints-and-stores-what-two-ends-prove.md)). The website then says, for example, "Set by itself: left middle knee, 7 degrees", and the programs restart. **Undo** on the same screen takes all of it back; the motors must be off.

**Never tried on a real robot**, and no knee was ever pushed against its own metal. Its thresholds come from the simulator and a few readings of one robot. What to try first stands in [What is left for later](../later.md).

### Is a knee or a hip one tooth off?

A servo fits onto its axis in steps of 14.4 degrees. This script turns knees and hips to where metal meets metal and compares the six legs. **It has run only in the simulator.** The robot lies on its
belly, on the floor or on a box, with the arm folded and 25 cm free all round. Stand by with a hand on the power switch. Any key stops it, and so does button K1: the raised leg then goes limp and falls.

```sh
sudo systemctl stop rospider-guard
sudo python3 tests/robot/joint_ends.py --joint lf_knee
```

`--knees` and `--hips` take all six. With `--box 60`, for a box 60 mm high under the belly, a knee shows both of its ends. Upper legs are not measured: their ends lie outside what a servo can report.
Afterward: `sudo systemctl start rospider.target`.

## Calibrate the IMU

Only after the control board was replaced, or when **Home** shows a tilt although the robot lies on level ground:

1. Lay the robot on level ground. Press **STOP** and turn off its motors.
2. On the website: **Settings**, **Maintenance**, **Calibrate IMU**. It takes two seconds.
3. Press **Restart programs** under **Settings**, **System**.

The result lies in `/var/lib/rospider/web/calibration.toml`. Its parts `[joint.NAME]` come from **Check servos**, or from somebody who measured joints by hand on a terminal.
After such a servo was replaced, the robot deletes its part by itself once the motors are off, and asks for a new check.

## Start again on a new card

Your own things are in a few places on the robot. Copy them from time to time:

| | |
|---|---|
| `/etc/rospider/robot.toml` | settings |
| `/etc/rospider/gaits/`, `/etc/rospider/ros/` | own gaits and ROS programs |
| `/var/lib/rospider/web/calibration.toml` | what is level, if you set it, and what **Check servos** set by itself. `calibration-before.toml` beside it is for **Undo** |
| `/var/lib/rospider/web/page.toml` | below which charge the robot warns, and its chimes, if you set them on the website |
| `/var/lib/rospider/recordings/media/` | pictures and videos; **Media** on the website downloads them too |
| `/srv/`, `/home/ubuntu/` | own programs and files, if you put them there |
| the rest of `/var/lib/rospider/recordings/` | what the robot recorded, if you want to keep it |

`scp` brings them to your computer, for example `scp -r ROBOT:/srv ROBOT:/var/lib/rospider/recordings .` The card that you take out keeps them too.

On a new card ([Jetson Nano](jetson-nano.md)), copy them back after the first start, as administrator. `calibration.toml` and `page.toml` must belong to the
account of the web program: `sudo chown rospider-web: /var/lib/rospider/web/*.toml`, and pictures and videos to that of the recorder:
`sudo chown -R rospider-recorder: /var/lib/rospider/recordings`. Then run `sync`, or a power cut within the next half minute can
leave the copies empty, and start the robot again.

Password, application keys and certificate are not among them: a new card is [set up in a browser](first-start.md#1-set-it-up-in-a-browser) like a new robot.

## The robot does not start

- **The page is gone, SSH works:** `systemctl --failed` and `journalctl -b -u 'rospider*'` say what is wrong. Go back to the release
  before: [which release starts](own-release.md).
- **SSH does not answer:** the display of the robot shows its name, why the Wi-Fi failed, or the line of `setup.toml` that is wrong. Put the card into a computer
  and read `result.txt` beside [the setup file](setup-file.md).
- **Nothing answers:** wait five minutes, because a start after a power cut may have to repair the card. Then switch it off and on once more. When a Nano cannot read its system, it takes the other one on the card by itself, if
  there is one, and it leaves a new system that never became healthy. If still nothing answers, use a second card.
- **The page says that the calibration is damaged:** the robot works without it. [Calibrate the IMU](#calibrate-the-imu) again if you had done so, or delete `/var/lib/rospider/web/calibration.toml`, and restart the programs.
  If it names one line of that file, only this entry is not in use: correct it, or take it out.
