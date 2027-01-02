# Your own gait

A gait decides where every foot goes, thirty times a second. In this tutorial you change the one that comes with the project, so that the robot
leans into its curves, let it be checked, and see it in the simulator. You need the simulator from the
[first tutorial](simulator.md), and some Python.

## How a gait is asked

A gait is a class named `Body`. In every round, the walking program calls `plan(now, wish, end_by)`:

- `now` is what the robot measured: joints and motion sensor.
- `wish` is what somebody wants: a speed, a pose of the body, targets for the joints of the arm.
- The answer is a `Plan`: targets for this round and the next, **and an ending**, a list of way points that brings the robot to a safe rest from here.

The ending is what makes this safe to play with. A separate program, the guard, checks every plan before any servo sees it. When your code
crashes, hangs or sends nonsense, the guard plays the last ending it accepted.

## 1. Write it

The gait that comes with the project is named `legged`. You can build on it. Make a folder `lean`, and in it the file `__init__.py`:

```python lean/__init__.py
"""Walks like `legged`, and leans into curves."""

import math
from dataclasses import replace

from hexodus_robot.motion import Observation, Plan, Wish, legged


class Body(legged.Body):
    def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan:
        height, roll, pitch = wish.pose
        turn = wish.velocity[2]  # rad/s, to the left
        if turn:
            roll = (0.0 if math.isnan(roll) else roll) - 0.3 * turn  # the left side goes down in a turn to the left
        return super().plan(now, replace(wish, pose=(height, roll, pitch)), end_by)
```

`wish.pose` holds height, roll and pitch of the body; "not a number" stands for "nobody asked for one".

## 2. Check it

```console
$ ~/hexodus/bin/python -m hexodus_robot.motion.check lean --robot rospider
This gait may move a robot.
On this computer 99 of 100 plans take less than 1.9 ms. Half a round is the time there is, 16 ms at 30 rounds a second.
```

This takes about ten seconds. The check asks the gait for thousands of plans, with wishes chosen at random, and tests each one: joints within their limits and
speeds, feet that do not slip, a robot that does not fall over, an ending that ends at rest, and whether the robot really walks where it was asked to.

## 3. Walk with it

```console
$ ~/hexodus/bin/python -m hexodus_robot.sim --gait lean
```

Open the page, let the robot stand up, and hold W and Q together on **Home**. **Tilt** on the website is no longer 0 in the curve.

## 4. See the check refuse one

Copy the whole gait, to change how it steps:

```sh
cp "$(~/hexodus/bin/python -c 'import hexodus_robot.motion.legged as gait; print(gait.__file__)')" steps.py
mkdir hasty
mv steps.py hasty/__init__.py
```

In `hasty/__init__.py` find the line that begins with `SHARES`, and replace it with:

```python shares
SHARES = (0.15, 0.15)
```

These are the shares of a step in which a foot is in the air, and with this the robot steps too little to keep up:

```console
$ ~/hexodus/bin/python -m hexodus_robot.motion.check hasty --robot rospider
Asked to walk with (0.15, 0.0, 0.0), the robot does not walk that way: ...
```

## On a real robot

On a real robot only the built-in gait has walked so far, never an own one. Put the robot on a stand first, with the feet in the air.

1. Copy the folder to `/etc/hexodus/gaits/lean/` on the robot. Only the administrator can write there.
2. In `/etc/hexodus/robot.toml` write:

   ```toml
   [motion]
   program = "lean"
   ```

3. Run `sync`, or the new files may be empty when the robot is switched off soon.
4. Lay the robot down, and press **Restart programs** on the website under **Settings**, **System**. The button works only while the robot lies with its motors off.

The gait runs there with the Python packages of the release, numpy among them, and no others. If it cannot be loaded, the page says that the walking program
is missing. The robot then still stands up and lies down.

## Go on

- [own_gait.py](../../client/examples/own_gait.py) is the empty frame for a gait from nothing.
- [Every type a gait sees](../interfaces/hexodus_motion/__init__.pyi).
- [Section 11.5 of the architecture](../../ARCHITECTURE.md#115-motion) tells what the guard checks.
