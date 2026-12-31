# rospider-client

Drive a robot that runs [rospider-os](https://github.com/apowers313/rospider-os), or its simulator, from Python. It needs
no ROS, and runs on the robot or on any other Linux computer with Python 3.12 or newer.

```python
from rospider_client import Robot

with Robot() as robot, robot.control("first walk") as c:
    c.arm()
    c.stand()
    c.walk(forward=0.10, seconds=5)         # meters a second
    robot.camera.frame().save("view.jpg")
    c.lie_down()
```

## Finding the robot

| | From the argument | else from | else |
|---|---|---|---|
| Address | `Robot("https://robot-7f3a.local")` | `ROSPIDER_ADDRESS` | the socket `/run/rospider/web/api.sock` on the robot |
| Program key, made on the page under Settings | `Robot(key="...")` | `ROSPIDER_KEY` | the file `~/.config/rospider/key`, readable by you alone |
| The robot's certificate, for `https` | | `ROSPIDER_CERTIFICATE`, a file name | `~/.config/rospider/certificate.pem` |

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
`walk(..., gait="tripod")` chooses the gait, one of `robot.description.gaits`; without it the robot does, by the speed. A key
can have 4 sensor connections at a time, one for each stream; a fifth is refused with the code `busy`.

Meters, radians and seconds; x forward, y left, z up. Every time named `taken` is on the robot's own clock, `robot.now()`.

The folder `examples/` holds complete programs, from the first ten lines to an own gait.
