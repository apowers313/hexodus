# What is left for later

One line for each piece of work that was put off. Who finishes one deletes its line; who puts something off adds one.

## Before the robot walks on the floor

- Make calibration optional: built-in ranges, the corrections stored in the servos, and level only for a better tilt reading. The page keeps it for repairs.
- A check that the robot does by itself on the floor, one leg at a time while five carry it, in place of turning joints by hand on a stand.
- Find out why the servo that turns the limb at its base warms up while it only holds, and end that.
- Stand up and walk on the stand on battery under full load, and log the input voltage of the computer (trial 13 in [ARCHITECTURE.md](../ARCHITECTURE.md)).
- Try what the servos do just after power-on, and how firmly the gripper has to press (trial 3).

## One source instead of two

- **The Python library in the middle.** It talks to the safety program itself; ROS, the assistant's tools and the web server use it instead of each having its own connection. To be done before the first public release, because programs of others will depend on the library.
- Whether a walking plan is allowed: the walking program could ask the safety program instead of keeping its own copy of the rule. Measure first how long the question takes. The safety program goes on checking every plan itself.
- Which warnings are serious: one table for page and ROS. Written, not tested, on the branch `one-source-later`.
- Sentences for refusals: the page replaces some of those in `src/rospider_os/errors.py`. Put the better wording there.
- Which lidar points are the robot's own body: work it out once, on the robot.
- The three imitation robots in the tests of page, client and ROS: use the real safety program with the simulated board where possible.
- Times after which a connection counts as lost, how much free space is enough, the clock of the robot on another computer, the name of who is in control, what programs may not do: each stands in more than one place.

## To decide: keep or drop

- Python programs that run on another computer.
- Updating the robot from the page.
- The second way for ROS to use the network.
- The comparison of two releases.

## Ideas

- A stop to hold in the hand that needs no network: every button of the wireless gamepad stops, none drives. Try first, on a stand, whether the control board itself reacts to the gamepad.
- Build a release for the Jetson on another computer or at GitHub, so that the robot need not run for it.
- Build only our own programs anew for a quick trial, without the packages of Ubuntu.
