# First start

At the end the robot stands on its own feet. Nothing has to be calibrated. Read [SAFETY.md](../../SAFETY.md) first.

**Nobody has done this with a real robot yet.** The page and all its steps were tried with the simulated robot. Be ready for surprises, keep a hand near the power
switch, and [tell us](../../CONTRIBUTING.md#report-a-fault).

## 1. Set it up in a browser

You need the robot with a [written card](jetson-nano.md#3-write-the-card), a computer with a browser, and your Wi-Fi's name and password. Nothing moves during setup.

1. Switch the robot on. After a minute or two its display shows what to do next.
2. **Without a cable:** the display says "Join the Wi-Fi", then the robot's name, such as `robot-7f3a`, and a password of 12 signs. Join that Wi-Fi on your computer. It has no internet; stay
   in it all the same. Then open `http://192.168.7.1`.
   **With a network cable** between robot and router: the display shows an address and a code. Open that address, for example `robot-7f3a.local`. Your browser warns, because the robot made its certificate itself.
   For a device in your own home that is expected. The page before the warning says what to press in your browser. In Chrome and Edge choose "Advanced", then "Proceed"; in Firefox "Advanced", then "Accept the Risk and Continue"; in Safari "Show Details", then
   "visit this website".
3. Follow the page. You choose a password for the robot, and your Wi-Fi or the code. Write the password down: the robot has no reset button.
4. Without a cable, now watch the display. When it shows the robot's address, your computer goes back to your own Wi-Fi; open that address, pass the warning as in step 2, and sign in. When it shows "Wi-Fi
   failed", join the robot's Wi-Fi again. The page then says why, and your password for the robot is kept.
   **The address never opens?** Some Wi-Fis, above all those for guests, keep their devices apart. Switch the robot off and on: as long as nobody has signed in, it is new again and opens its own Wi-Fi. Choose another one there. If you have signed in over a cable, connect it to another Wi-Fi on the page.
5. With a cable, Home offers "Finish setup". Connect the robot to your Wi-Fi there, pull the cable, and open the page once more: the robot keeps the Wi-Fi when you reach it there.

| What you see | What to do |
|---|---|
| The address does not open | Type the number that the display shows. Put the computer into the same Wi-Fi as the robot. On a Mac: System Settings, "Privacy & Security", "Local Network", switch your browser on |
| "Setup closed. Switch off and on" | Nobody chose a password within an hour. Do what it says; the codes are then new ones |
| "needs a user name: not supported" | The robot cannot join such a Wi-Fi, as many schools have it. Use a small router of your own |
| "No network. Plug in a cable" | This computer has no Wi-Fi |

Several robots, or no browser at hand: [the setup file](setup-file.md).

**Not tried yet:** the robot's own Wi-Fi on a real robot.

## 2. Put it on a stand

This is advice. The software does not ask for it, and stands up on the floor too. But only on a stand can a wrongly mounted leg or a mistake of ours do no harm.

The body lies on something firm, such as a box, and all feet hang free. Nothing is within reach of legs and arm. The robot must not be able to tip from the stand.

## 3. Look before anything moves

Switch the robot on, type its name and `.local` into the browser, and sign in. [If the page does not open](setup-file.md#open-the-page). Nothing moves at a start. Then look:

- **Settings**, **Maintenance**, **System check**: every line should be good.
- **Robot**: every servo shows an angle and a temperature. Turn a joint gently by hand, and its number changes. If a servo is missing, check its cable.
- **Settings**, **Safety**: what the robot does by itself.

## 4. Let single motors move, once per robot type

The project does not know yet how the real servos behave in all points. A script finds that out. It moves only the empty gripper, by 6 degrees at most, and asks before every step.

```sh
sudo systemctl stop rospider-guard
sudo python3 tests/robot/first_contact.py
```

Run both lines on the robot over SSH ([a key](setup-file.md#the-first-time) lets you in), in a copy of this repository (`git clone https://github.com/apowers313/hexodus`), inside `tmux`. Any key stops it, and so does button K1. It writes a file with everything that was sent and received. **Please send us this
file**: with it the simulator can be compared with a real robot. Afterward start the robot's programs again: `sudo systemctl start rospider.target`.

### Check all joints, before every new version

This check moves every joint of the legs and the arm through the angles that standing up needs. It tests the servos and these angles, with the robot's own programs stopped. Do it on the stand before a new version goes on the floor, and after a repair. It takes
about 6 minutes. The gripper must be empty.

```sh
sudo systemctl stop rospider-guard
sudo python3 tests/robot/joint_check.py
```

It has four parts and asks before each. With `--all` it asks only at the end, before the arm goes limp. Any key stops it: the legs go limp, the arm keeps holding. It also stops when a joint is
held back, the body tilts, a servo reaches 60 C or the battery is low. A joint that lies outside its limits is brought inside, and the check says so. At the end it prints a table and "All good",
or what was not. Then start the robot's programs again: `sudo systemctl start rospider.target`. If motors still hold, the robot plays a few notes and lies down by itself after a minute.

### Is it fast enough?

With the robot's programs running and the robot still on the stand, two scripts measure the times that its computer must keep. The first only listens; the second makes it walk in the air:

```sh
sudo python3 tests/board/check.py
python3 tests/robot/key_to_servo.py
```

## 5. Stand up, still on the stand

1. Press **Stand up**, the first sign in the row at the bottom. The legs move as if to stand. All six must look alike. If one stands at another angle, its servo sits wrongly on its axis: do not put the robot on the floor, and see [repairs](repair.md#replace-a-servo).
2. Press **STOP**, then **Clear stop**. Do not go on before that works. You may try button K1 on the control board too, while the robot stands still: a short press stops, and **Clear stop** on the website
   clears it. Nobody has tried a long press. **Never hold button K2**: the board then moves the legs by itself.
3. Walk with the feet in the air, at the speed **Slow**.
4. Lie down.

## 6. On the floor

On a floor with some grip, such as a thin carpet, with two meters of room to each side, and no edges or stairs. The robot lies on its belly.

- Stand beside the robot, not in front of it, with one hand near its main power switch. Somebody else works the page, or you have the computer beside you.
- **STOP** on the website is the normal stop. The power switch is for the case that STOP does not work: the robot then drops, and a computer on its battery loses power too.
- Keep the page open and in front. When you leave it, it gives up control, and a minute later the robot plays a few notes and lies down (**Settings**, **Robot** changes the time).

1. Stand up. The body rises evenly and stays level. Wait half a minute and look at the temperatures of the servos.
2. Press **STOP**, clear the stop, and lie down.
3. Stand up again and walk, slowly and only a few steps. Then turn, and walk backward.

## 7. Switch it off

Let the robot lie down, then turn the power switch. You do not have to shut anything down first. Without lying down it drops about 8 cm and the arm falls: keep your hands away.

What a power cut can cost, at any moment:

| | |
|---|---|
| Recordings, and a video that is being recorded | about the last 2 seconds |
| A picture, or a video that has ended | nothing, once the page shows it |
| The log that **Download logs** gives you | about the last 10 seconds |
| Password, keys, settings and calibration | nothing, once the page says that they are stored |
| An update that is still being tried | the update: the robot starts what it had before, and you install it again |
| A file that you have just changed over SSH | the change, unless you ran `sync` after it |

Only the memory card itself can do worse: some cards damage their own data when the power fails while they write. The robot looks for that at every start and repairs what it can. A second card with the
same system is the best protection, and a [copy of your own files](repair.md#start-again-on-a-new-card).

**Shut down...**, the last entry of **Menu** and under **Settings**, **System**, shuts the computer down in order. One that stands lies down first. Then wait until the robot's display says "Safe to switch off", and turn the switch; until then
the robot still writes. A stop, a servo that does not answer, a lost connection or somebody else in control ends it, and nothing is shut down. Only somebody at the robot can turn it on again, with the switch. You never have to: it only saves the last seconds of a recording and of the log.

**Turn the switch off afterward, also when the robot stays at a charger or supply.** Until then the control board and the servos still have power and no safety program runs, so [nothing holds the legs against button K2](../../SAFETY.md#what-stays-unsafe-whatever-the-software-does).
