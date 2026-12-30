# First start and calibration

At the end the robot knows how its joints are mounted, and may stand on its own feet. Plan one hour. Read [SAFETY.md](../../SAFETY.md) first.

**Nobody has done this with a real robot yet.** The page and all its steps were tried with the simulated robot. Be ready for surprises, keep a hand near the power
switch, and [tell us](../../CONTRIBUTING.md#report-a-fault).

## 1. Put it on a stand

The body lies on something firm, such as a box, and all feet hang free. Nothing is within reach of legs and limb. The robot must not be able to tip from the stand.

## 2. Look before anything moves

Switch the robot on, open the page and sign in ([how](setup-file.md#open-the-page)). Nothing moves at a start. Then look:

- **Settings**, **System check**: every line should be good. Missing calibration is still named here.
- **Legs**: every servo shows an angle and a temperature. Turn a joint gently by hand, and its number changes. If a servo is missing, check its cable.
- **Settings**, **Safety rules**: what the robot does by itself.

## 3. Let single motors move, once per robot type

The project does not know yet how the real servos behave in all points. A script finds that out. It moves only the empty gripper, by 6 degrees at most, and asks before every step.

```sh
sudo systemctl stop rospider-guard
sudo python3 tests/robot/first_contact.py
```

Run both lines on the robot over SSH, in a copy of this repository (`git clone https://github.com/apowers313/rospider-os`), inside `tmux`. Any key stops it, and so does button K1. It writes a file with everything that was sent and received. **Please send us this
file**: with it the simulator can be compared with a real robot. Afterward start the robot's programs again: `sudo systemctl start rospider.target`.

### Check all joints, before every new version

This check moves every joint of the legs and the arm through the angles that standing up needs. Do it on the stand before a new version goes on the floor, and after a repair. It takes
about 6 minutes. The gripper must be empty.

```sh
sudo systemctl stop rospider-guard
sudo python3 tests/robot/joint_check.py
```

It has four parts and asks before each. With `--all` it asks only at the end, before the arm goes limp. Any key stops it: the legs go limp, the arm keeps holding. It also stops when a joint is
held back, the body tilts, a servo reaches 60 C or the battery is low. A joint that lies outside its limits is brought inside, and the check says so. At the end it prints a table and "All good",
or what was not. Then start the robot's programs again: `sudo systemctl start rospider.target`. If motors still hold, the robot beeps and lies down by itself after 10 seconds.

## 4. Calibrate

Servos sit on their axes with a small error, and every robot differs a little. On the page: **Settings**, **System check**, and there the line **Calibration**. The motors are off the whole time; you turn the joints.

| Step | You do |
|---|---|
| Put the robot on a stand | as above |
| Measure the joints | turn each joint slowly by hand to both of its ends. The page ticks off what it has seen |
| Set the zero pose | turn legs and limb until they look like the drawing. The page says which joint is too far off |
| Set level | take the robot off the stand and lay it on level ground |

Then press **Restart programs**. The measurement lies in `/var/lib/rospider/web/calibration.toml`. Keep a copy.

## 5. Stand up, still on the stand

1. Hold **Hold to stand up**. The legs move as if to stand.
2. Press **STOP**, then **Clear stop**. Do not go on before that works. You may try button K1 on the control board too, while the robot stands still: a short press stops, and **Clear stop** on the page
   clears it. Nobody has tried a long press. **Never hold button K2**: the board then moves the legs by itself.
3. Walk with the feet in the air, at the speed **Slow**.
4. Lie down.

## 6. On the floor

On a soft floor with two meters of room to each side, and no edges or stairs. Stand up, stop, lie down. Only then walk, slowly.
