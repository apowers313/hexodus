# Check a new version on a real robot

For maintainers, and for those who changed `guard/` or `motion/`. An owner who updates on the website does not need this page. The order: the joints, then the times, both on a stand; then
[stand up, stop, clear, walk in the air and lie down](first-start.md#3-stand-up-still-on-the-stand); then the floor.

Everything here runs on the robot over SSH ([a key](jetson-nano.md#the-key-for-ssh) lets you in), in a copy of this repository (`git clone https://github.com/apowers313/hexodus`), inside `tmux`.

## Check all joints, before every new version

This check moves every joint of the legs and the arm through the angles that standing up needs. It tests the servos and these angles, with the robot's own programs stopped. Do it on the stand before a new version goes on the floor, and after a repair. It takes
about 6 minutes. The gripper must be empty.

```sh
sudo systemctl stop hexodus-guard
sudo python3 tests/robot/joint_check.py
```

It has four parts and asks before each. With `--all` it asks only at the end, before the arm goes limp. Any key stops it: the legs go limp, the arm keeps holding. It also stops when a joint is
held back, the body tilts, a servo reaches 60 C or the battery is low. A joint that lies outside its limits is brought inside, and the check says so. At the end it prints a table and "All good",
or what was not. Then start the robot's programs again: `sudo systemctl start hexodus.target`. If motors still hold, the robot plays a few notes and lies down by itself after a minute.

## Is it fast enough?

With the robot's programs running and the robot still on the stand, two scripts measure the times that its computer must keep. The first only listens; the second makes it walk in the air:

```sh
sudo python3 tests/board/check.py
python3 tests/robot/key_to_servo.py
```

## Let single motors move, once per robot type

For a robot with other servos, or another control board, than the ROSpider that we know. The script asks before every step, and moves only the empty gripper, by 6 degrees at most.

```sh
sudo systemctl stop hexodus-guard
sudo python3 tests/robot/first_contact.py
```

Any key stops it, and so does button K1. It writes a file with everything that was sent and received. Please send us this file: with it the simulator can be compared with a real robot. Afterward start the robot's programs again: `sudo systemctl start hexodus.target`.
