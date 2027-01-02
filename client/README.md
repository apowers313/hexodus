# hexodus

Drive a robot that runs [hexodus](https://github.com/apowers313/hexodus), or its simulator, from Python. It needs
no ROS, and runs on the robot or on any other Linux computer with Python 3.12 or newer.

```python
from hexodus import Robot

with Robot() as robot, robot.control("first walk") as c:
    c.arm()
    c.stand()
    c.walk(forward=0.10, seconds=5)         # meters a second
    robot.camera.frame().save("view.jpg")
    c.lie_down()
```

## Finding the robot

On the robot nothing is needed: `Robot()` speaks to the robot's own programs, whether its web server runs or not. Your account
must be in the groups `rospider-ros` and `rospider-sensors`; that of the robot's owner is. From another computer, and for the
assistant, the way leads through the web server, with an address and a key.

| | From the argument | else from | else |
|---|---|---|---|
| Address | `Robot("https://robot-7f3a.local")` | `HEXODUS_ADDRESS` | the robot of this computer, under `/run/rospider` or the folder in `HEXODUS_RUN` |
| Application key, made on the website under Settings, Security | `Robot(key="...")` | `HEXODUS_KEY` | the file `~/.config/rospider/key`, readable by you alone |
| The robot's certificate, for `https` | | `HEXODUS_CERTIFICATE`, a file name | `~/.config/rospider/certificate.pem` |

Pictures and videos that are kept on the robot, `meters()`, `computer()` and `display()` go through the web server on the robot
too. So these need the key, and raise `NotSignedIn` or `ConnectionLost` without it; all else goes on.

An address may also be the path of a socket that SSH forwards. Plain `http` is accepted for this computer only: for the
simulator and an SSH tunnel.

## Three ways to move it

1. **Wait.** `stand`, `lie_down`, `walk`, `pose`, `move_joints`, `follow` and `gripper` return when the movement is done.
   Ctrl-C ends a walk, and the program keeps control.
2. **Stream.** `drive` is one wish for the whole robot, valid for half a second. Call it 5 to 30 times a second.
3. **Inside.** For all joints, legs too, write a gait: a class `Body` for `rospider_os.motion`.

When a program dies or falls silent, the robot settles by itself. After `ControlLost` or `ConnectionLost` the package never
takes control again on its own. `robot.stop()` works without control and from every thread. It asks a program to act, so it
is **not an emergency stop**. A stop is cleared by a person: on the page.

`walk` takes one end: `seconds`, `meters`, `radians` or `steps`; in one step every leg moves once. `estimated` in its answer is
calculated from the movement of the legs, so feet that slip are not noticed. An error that ends a walk early says how far it came,
in its text and as `moved`. A walk may take 10 minutes at most at the speed asked for.

A walk that is too fast is slowed down: `robot.description.max_speed` says to what, and `walk()` returns the speed it had.
`walk(..., gait="tripod")` chooses the gait, one of `robot.description.gaits`; without it the robot does, by the speed. Through the
web server a key can have 4 sensor connections at a time, one for each stream; a fifth is refused with the code `busy`. On the
robot 12 programs can be connected at a time: close each `Robot` that is no longer used.

Meters, radians and seconds; x forward, y left, z up. Every time named `taken` is on the robot's own clock, `robot.now()`.

## With an event loop

`hexodus.aio` has the same names and arguments for programs that use `asyncio`. What waits above is awaited here:

```python
import asyncio

from hexodus.aio import Robot


async def main() -> None:
    async with Robot() as robot, await robot.control("first walk") as c:
        await c.arm()
        await c.stand()
        await c.walk(forward=0.10, seconds=5)
        await c.lie_down()


asyncio.run(main())
```

Canceling a call ends its movement first, for up to 2 s, and control stays. Nothing may block the loop for half a second: the
robot stops then, as with every program that falls silent.

The folder `examples/` holds complete programs, from the first ten lines to an own gait.
