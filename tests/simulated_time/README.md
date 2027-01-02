# Simulated time for the tests

Every run of pytest here has a clock of its own. It stands still while anybody works: the safety program, the other programs of the
robot, the simulated hardware, the test. When all of them wait, it jumps to the next moment that one of them waits for. So
a deadline is missed only by a program that is wrong, never because this computer is slow or busy, and a test that waits
for an hour takes a moment.

`tests/conftest.py` and `client/tests/conftest.py` see to it; nothing is to be done. By hand, for another program:

```sh
build/dev/tests/simulated_time/simulated-time COMMAND...
```

With `SIMULATED_TIME_TELL=1` it says at the end how much time went by in there, and how much here. The seconds that pytest
tells are those of the real clock (`client/tests/session.py`). With `-n` each of the runs side by side has a clock of its own.

## What to know when you write a test

- **Write it as usual**: `time.sleep`, `until`, timeouts, threads, processes. All of them use the simulated clock, also `time.time()`.
- **Work takes no time.** Two things that used to come one after the other, because a program needs a while to start, now come at
  the same moment. Wait for what you need, as always.
- **A loop that never waits stops the time for everybody.** Put `time.sleep` into it. While a test is under way, every ten minutes the run then names who works. It goes on all the
  same, because a slow computer may need that long for an honest calculation.
- **A program started without `LD_PRELOAD` and `SIMULATED_TIME`** in its environment waits on the real clock, and the others do
  not wait for it. Hand both on when you give a program an environment of its own, as `tests/system/units.py` does.
- **It says nothing about the robot's computer.** Whether that one keeps its times is measured there: `tests/board/check.py`,
  `tests/robot/key_to_servo.py`.

The tests of the page on the whole simulated robot (`page/simulated`) have a browser outside, whose clock `page/simulated/time.ts` turns together with that of the robot. For them there is
`simulated-time --beside-real COMMAND...`: the time of the robot still waits for everybody who works, so no answer of the
simulated board comes too late, but it is never ahead of the real one.

Who starts `python -m hexodus_robot.sim` by hand gets real time, and so do those of the camera program with a sanitizer (`SIMULATED_TIME=no`). A browser moves the arm by its own clock; a robot
with another clock would seem too fast to it.

`tools/check ros` gives this clock to all that it tests in the sandbox: `CLOCK` of `tools/sandbox/enter`. `ros/simulated.py` runs the whole simulated robot out here and the ROS programs in their sandbox, all with one clock: it
links the shared memory into the folder that both see. In a sandbox with numbers of its own for processes, `/proc` must be
that of this computer, because the programs note the numbers by which the conductor knows them. What it finds in the list
and did not start itself it leaves alone, and says so.

## How it works

| File | Does |
|---|---|
| `library.cpp` | is loaded into every program before its own libraries. Answers what time it is. Turns each wait with an end into one without, and notes the end in shared memory |
| `conductor.cpp` | `simulated-time`, above all of them. Asks the kernel for each thread whether it sleeps; when all do, it moves the clock and wakes the one thread whose moment has come |
| `shared.hpp` | the shared memory |

**When do all sleep?** A thread is looked at twice. If the kernel says both times that it sleeps, and it had no turn on a processor in between, it
slept all the time. (While a thread goes to sleep or starts a program the kernel already says "sleeps"; so the conductor also asks
in which call it waits, and the kernel answers only when it has left the processor.) If that holds for all, there was a moment when nobody worked. And nobody was about to: the kernel wakes the
reader of a message before the one who sends it goes on. Three things the kernel does later, on its own, and the conductor looks for
each: what was written to a pseudo terminal, packets of a processor with much to do, and connections with very small buffers.

**Who ends a wait?** Something real may end it at the same time as the conductor: a timer of the kernel, the graphics card, a program with the real
clock. So the moment of a wait is one number in the shared memory, and the conductor takes it by an exchange: either the moment comes, or the wait has
ended and the conductor looks again.

Programs that are left when the command has ended are killed: nobody moves their clock any more.

**One wait stays on the real clock:** that of Python's threads for the lock of the interpreter, which they ask for every 5 ms.

No program of the robot knows of this, and nothing of it is in a release.
