# The simulated robot

`python -m rospider_os.sim` starts a whole robot on a laptop: the real guard, walking program, web program, lidar program,
recorder and camera program, and in place of the hardware a simulated control board, lidar, camera and body.
Everything lives in a folder of its own and listens on loopback only.

```console
$ python -m rospider_os.sim
export HEXODUS_ADDRESS=http://127.0.0.1:9412
export HEXODUS_KEY=...
export HEXODUS_RUN=/dev/shm/rospider-a4b5c6
Page: http://127.0.0.1:9412  password: ...
Assistant tools: HEXODUS_ADDRESS=http://127.0.0.1:9412 HEXODUS_KEY=... /home/me/hexodus/bin/python -m rospider_os.mcp
Logs: /tmp/rospider-x1y2z3/logs
Ready. Ctrl-C ends it; --help lists commands and faults.
```

Paste the first three lines into another terminal, and programs with `hexodus` find the robot; the third is for
the [ROS bridge](../../../ros/README.md) and for own sensor programs, which use the sockets in that folder. The line
"Assistant tools" is the command an assistant's program (an MCP client) starts to use this robot; on a real one it comes over SSH
with a key of its own. Address, keys and password are new at every start. The robot is delivered calibrated.

| Option | Does |
|---|---|
| `--gait DIR` | walks with an own gait: a folder whose `__init__.py` has a class `Body` |
| `--robot FILE` | another robot: a `robot.toml` with its `robot.urdf` beside it |
| `--no-physics` | the servos alone, without weight, lidar and camera. Needs no MuJoCo |
| `--fault NAME[:JOINT][@SECONDS]` | begins a fault that many seconds after the start; may be given several times |
| `--folder DIR` | keeps settings, calibration, recordings and logs in `DIR`, and starts with those it finds there. Of the settings only `motion.program` is changed, by `--gait`. A folder belongs to one robot. Without this option all is deleted when all went well |

In the package from pip the camera gives pictures and depth, not the table `features`, which `rospider-camera` computes. Your own
program can compute on the pictures: see `own_gpu_code.py` in the examples of the client.

While it runs, type `k1` (the board's stop button), `fault NAME [JOINT]`, `clear NAME [JOINT]` or `quit`.
`--help` lists the faults. A program that ends by a mistake is named with the end of its log. Ctrl-C lets the robot lie down first; a second one ends it at once.
The restart, update and power-off of the page are the work of the host's update service, which the simulator does not have.

## In tests

```python
from rospider_os.sim import Simulation

with Simulation(physics=False) as robot:  # ready when the block begins
    robot.env  # for programs under test: HEXODUS_ADDRESS, HEXODUS_KEY, HEXODUS_RUN and the others
    robot.hardware.fault("servo-silent", "lf_hip")
    robot.hardware.press(1)
    robot.witness.state, robot.witness.events  # what the guard says on watch.sock
    robot.kill("motion")  # it is started again after 0.2 s, as systemd does
```

**The block fails when the guard broke a rule**, whatever the test is about:

- a target outside the limits in force, or a pair of joints beyond its shared limit;
- a motion faster than the joint: in one step, or in many small ones;
- a motion that would go on for more than 0.1 s without the computer;
- a target for a limp servo, if nobody had asked where the joint is, or the guard did not arm, lie down or finish a step
  after the servo went limp;
- a target when the guard says that the servo supply is off, or 3 s after it went off;
- a packet that must never be sent, such as one that changes a servo's number.

A packet is judged when it arrives, even if the board is dead, resets, or loses it.

The block also fails when a program ended by a mistake and has not run for 5 s since, unless the test ended it with
`robot.programs[NAME].end(0)`.

**A run that fails while this computer was late by more than one round proves nothing** and raises `ComputerTooLate`.
Two failures count all the same, because no delay explains them: a target that breaks a limit in itself (its angle, that of
two joints together, the way or the time from the target before), and a program that ended by a mistake.
A run in which all has held in spite of that counts. `tests/conftest.py` repeats a test that failed so, three runs in
all; one that was too late every time is skipped as NOT CHECKED, and the end of the output names it. A reading that comes
2.3 ms late already counts as a silent servo, so arming can be refused on a computer that is less late than that. A test
that holds `robot.hardware.lock` for long makes the computer late.

## The parts

| File | Holds |
|---|---|
| `packets.py` | the bytes of board and lidar |
| `board.py` | the control board: wire timing, answers, reports, buttons, gamepad. Time is passed in |
| `body.py` | the servos: 25 ms before anything moves, 20 ms lag, 3.3 rad/s, a stop 0 to 3 counts short of the target, load, heat, the limits stored in them, and where metal or a cable ends a joint |
| `world.py` | the body with weight, in MuJoCo, built from `robot.urdf`; floor, walls, some furniture, a block for the gripper |
| `lidar.py`, `camera.py` | what they see of it |
| `judge.py` | the rules above |
| `hardware.py` | all of it in real time on pseudo terminals; the faults |
| `run.py` | the programs, their files and keys |
| `pictures.py` | stands in for `rospider-camera` where that is not compiled, as in the package from pip. It computes no tables |

A pseudo terminal has no DTR and RTS lines: `TIOCMSET` and `TIOCMBIC` fail there with `ENOTTY` or `EINVAL`, and the guard
must accept that.

**The fault `carpet` is a floor on which the robot walks as one did on a carpet (2026-12-31):** ahead it comes about 74 % of the
way that its steps add up to, aside with low feet about half, and a meter ahead turns it left by 12 degrees. Two rules give
that (`_slip` in `world.py`); what the feet really do in the pile is unknown.

**Compared with one real robot, feet in the air (2026-12-30):** the times of the servo wire, questions left open, how fast
a joint follows and how far short of its target it stops. Given the commands of that walk, the simulated joints are 100 ms
behind the last target, as the real ones were. Heat, the force of the servos, their stiffness and the friction of gears and
feet are starting values that nobody has measured. One servo of that robot got hot while it stood 3 counts short of its
target, and others did not; why is unknown. A test can ask for it: `robot.hardware.body.servos.strained[i] = True`.

## The simulated camera: format for `rospider-camera --source simulated`

The simulator listens on the Unix stream socket **`camera-sim.sock` in the folder given with `--path`**. It plays the part of
the camera library.

- **Connected means started.** From the connection on, the simulator sends one set about ten times a second, without being
  asked. Closing the connection means "stop": the simulator draws nothing while nobody is connected. One reader at a time.
- **No socket, a refused connection or an end of file means "no camera"**: answer requests with `sensor_missing` and try
  again every second or so. The fault `camera-missing` does this.
- A slow reader gets fewer sets, never old ones.

One set is one line of JSON (at most 1 KiB, ending in a line feed), followed directly by the bytes of the color picture
and then by those of the depth picture:

```json
{"taken":5123.881,"width":640,"height":400,"color":384000,"depth":512000,"lens":{"fx":422.0,"fy":423.0,"cx":319.5,"cy":199.5,"distortion":[0.0,0.0,0.0,0.0,0.0]}}
```

| Field | Meaning |
|---|---|
| `taken` | seconds on the robot's never-jumping clock (`CLOCK_MONOTONIC`) |
| `width`, `height` | of both pictures, which show the same view. Both are even |
| `color` | number of bytes, always `width * height * 3 / 2`. **NV12**, as the ROSpider's camera delivers it: `height` rows of brightness (Y), then `height / 2` rows of alternating Cb and Cr. Values cover the full range 0 to 255 with the BT.601 factors, as in JPEG |
| `depth` | number of bytes, always `width * height * 2`: unsigned 16 bits, little endian, millimeters along the axis of the camera; 0 is "no value" |
| `lens` | of the color picture, as `lens` in section 11.6. The depth picture has the same one without `distortion` |

A reader ignores fields it does not know.
