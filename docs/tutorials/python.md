# First program in Python

You will write a program that lets the robot stand up, walk, take a picture and lie down; then one that reacts to what the lidar sees.
You need the simulator from the [first tutorial](simulator.md), running in a terminal.

## 1. Tell your programs where the robot is

Open a second terminal and paste the three lines that begin with `export`. They hold the address and a key for programs. On a real
robot the key comes from the page, under **Settings**, **Security**.

## 2. Walk

Save this as `walk.py`:

```python walk.py
from hexodus import Robot

with Robot() as robot, robot.control("my first program") as c:
    c.arm()
    c.stand()
    moved = c.walk(forward=0.10, seconds=5)
    print(f"walked {moved.estimated[0]:.2f} m")
    robot.camera.frame().save("view.jpg")
    c.lie_down()
```

and run it:

```console
$ ~/hexodus/bin/python walk.py
walked 0.49 m
```

What happened:

- `robot.control(...)` takes control. Only one program or page can have it, and the page shows the name you gave.
- `arm()` allows motion. Nothing moves yet.
- `stand()` and `walk()` return when the movement is done. The speed is in meters a second.
- `walk()` can also end after a way, an angle or a number of steps: `c.walk(forward=0.10, meters=0.5)`, `c.walk(turn=0.5, radians=1.57)`, `c.walk(forward=0.10, steps=3)`. In one step every leg moves once.
- The robot chooses its gait by the speed. `c.walk(forward=0.02, seconds=5, gait="wave")` chooses another: `wave` has one foot in the air at a time, `ripple` two, `tripod` three. `robot.description.gaits` says how fast each one is; a faster walk is slowed down. `drive()` takes `gait` too.
- `estimated` is where the robot went. After `meters` or `radians`, `moved.by` is `"lidar"` when that was measured, and the robot walked until it was that far; how it turned the motion sensor says. `"steps"` means calculated: a real robot slips, on a carpet by a quarter of its way or more.
- `moved.held_up` is how often the robot braked on the way and began again, because its walking program was late, as on a computer with too much to do. A walk of some seconds then comes out shorter. Mostly it is 0.
- At the end of the block control is given back.

Start it again and press **STOP** on the website while it walks. The program ends with `hexodus.errors.Stopped`. It cannot clear the stop: only a person can. Press **Clear stop** before you go on.

## 3. React

Now the robot walks toward whatever is ahead and stops half a meter before it. Save this as `approach.py`:

```python approach.py
from hexodus import Robot

with Robot() as robot, robot.control("approach") as c:
    c.arm()
    c.stand()
    for scan in robot.lidar.scans(timeout=1):
        free = scan.nearest(-0.4, 0.4)  # meters to the nearest thing ahead, 0.4 radians to each side
        print("free ahead:", free)
        if free is None or free < 0.5:
            break
        c.drive(forward=0.10)
    c.walk(seconds=0)  # until it is at rest
    c.lie_down()
```

`drive()` is a wish that holds for half a second. The loop repeats it with every turn of the lidar, about ten times a second. If your program crashes or hangs, the
wishes end, and the robot stands still by itself.

`nearest()` says `None` when it is not known what is ahead, for example because the arm is in front of the lidar, or because the body leans and the lidar meets the floor there. Then this program does not walk.
Standing up ends with the arm folded, out of the way. Keep that in mind when your program moves the arm.

The lidar sees one flat slice of the room. It does not see stairs, table edges or low things.

The robot now lies in front of a wall, and `walk.py` does not look where it goes. End the simulator with Ctrl-C and start it anew before you run
another program that walks. The three `export` lines are then new, too.

## Go on

- [client/README.md](../../client/README.md): the three ways to move the robot, and how a program finds a real one.
- [client/examples](../../client/examples): complete programs, from streaming the arm to recording pictures.
- [Every call](../interfaces/hexodus/__init__.pyi) with its arguments.
- [Start your own program with the robot](../how-to/own-program.md).
