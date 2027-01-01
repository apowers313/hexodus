# First walk in the simulator

In this tutorial a robot stands up on your screen, walks, is stopped, and gets into trouble that you cause. It takes 15 minutes.

The simulator runs the same programs as a real robot. Only the hardware is made up: control board, servos, floor, camera and lidar.

## 1. Start it

Install it as the [README](../../README.md#start-in-five-minutes-without-a-robot) says, then:

```console
$ ~/hexodus/bin/python -m rospider_os.sim
export HEXODUS_ADDRESS=http://127.0.0.1:9412
export HEXODUS_KEY=...
export HEXODUS_RUN=/dev/shm/rospider-a4b5c6
Page: http://127.0.0.1:9412  password: ...
Assistant tools: ...
Logs: /tmp/rospider-x1y2z3/logs
Ready. Ctrl-C ends it; --help lists commands and faults.
```

Keep this terminal open. Address, key and password are new at every start. The `export` lines are for the next tutorial.

## 2. Stand up and walk

1. Open the address behind `Page:` in a browser on this computer, and type the password.
2. The page shows what **STOP** does and where the robot has a button of its own. Press **Continue**.
3. Slide the switch from **Lying** to **Standing**, all the way. The robot stands up. Its motors were off before, and it lay on its belly.
4. Choose **Drive** at the side. Hold the key W: the robot walks for as long as you hold it. A and D go sideways, Q and E turn, S goes back.
   Or drag a joystick, farther for faster. Choose **Keyboard** to see every key on its button: R and F raise and lower the body, the arrow keys tilt it. Click **Reach forward** and the arm goes
   there; Y, H, I and K move its hand, N and M open and close the gripper. **Esc** and the space bar are **STOP**.

Let go, and the robot puts its feet down and stands. It stands as long as this page is in front of you. Close the page, or look at another tab, and
nobody is in control any more: after a minute the robot lies down. If you come back before that, **Keep standing** prevents it.

## 3. Stop it

While it walks, press **STOP** at the top right, or the Esc key. The robot stops and holds itself with stiff legs. Now it refuses to walk. That is
what a stop means here: it stays until a person clears it. Press **Clear stop**. Nothing moves until you ask for it.

A real robot also has a small stop button of its own, K1, inside the body. Nobody reaches it on a robot that moves; here you can. Walk again, and meanwhile type this into the terminal of the simulator:

```text
k1
```

The page says "Stopped at the robot". Look at the robot, then press **Clear stop**, as before.

## 4. Cause trouble

Walk again, and type:

```text
fault servo-silent lf_hip
```

The servo of the left front hip no longer answers, as if its cable had come off. The robot stops within a moment, and the page names the joint. **Faults** at the
side tells what to look at. Repair it:

```text
clear servo-silent lf_hip
```

Then go back to **Drive** and press **Clear stop**. The robot stands there as if nothing had happened.

Now empty the battery:

```text
fault battery-low
```

After about ten seconds the robot lies down by itself and says that it wants to be charged. `clear battery-low` charges it. `--help` lists all faults, and
[SAFETY.md](../../SAFETY.md) says what the robot does about each kind.

## 5. End

Press Ctrl-C in the terminal. The robot lies down first. Then everything is gone; nothing was installed outside the folder `~/hexodus`.

Next: [first program in Python](python.md).
