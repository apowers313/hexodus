# What is left for later

One line for each piece of work that was put off. Who finishes one deletes its line; who puts something off adds one.

## Before the robot walks on the floor

- Walk faster than 0.15 m/s. First measure on a robot, on the stand: how fast a leg servo turns at 10 V, and how far each hip turns before parts or cables touch. With 4.4 rad/s and 0.75 rad about 0.20 m/s is possible (calculated, [ARCHITECTURE.md](../ARCHITECTURE.md) 11.5). Then change `speed`, `limits` and `max_speed` in the robot file and the time in the air in the gait, and try it on the floor in small steps with the owner's `limits.walk_speed`.
- Try **Check servos** on the real robot, in this order, one hand at the power switch. Go on only when a step went well, and note the times.
  1. In the simulator with the same release, once.
  2. Lay some legs and the arm out of place by hand, motors off, then start the check: it must raise and fold the arm and draw in the legs by itself, no faster than when it lies down.
     Then the arm alone: start again, and press "End check" when the page says "Standing up". Watch how near the arm comes to lidar and body, and the temperature of the turntable.
  3. The same, and press Stop while the arm is upright: it must stay up, and fold when the robot lies down.
  4. One leg: press "End check" when the page says "Left middle leg". Do the other five feet stay where they are? Does the foot find the floor without tipping the body?
  5. The same, and lift the robot by hand while a leg is in the air. It must stop.
  6. All of it, twice. Compare what both say, and set the thresholds in `src/rospider_os/selfcheck/check.py`: rest short of the target, voltage, tilt.
  7. Hold one joint of the arm by hand while it turns. It must name that joint.
  8. Only then a planted fault: one knee horn moved by one tooth.
- Push the elbow of the limp robot out of its range by hand and turn on the motors. The arm may move by itself for a moment, to the limit stored in the servo; no Stop may follow. The page should say so at **Turn on motors**: "The arm may move a little."
- Find the zero point of the arm's joints by itself, which the check cannot: the depth camera sees the floor (gives the sum of shoulder, elbow and wrist), or the body tilts a little while the outstretched arm turns (turntable).
- Stand up and walk on the stand on battery under full load, and log the input voltage of the computer (trial 13 in [ARCHITECTURE.md](../ARCHITECTURE.md)).
- Try what the servos do just after power-on, and how firmly the gripper has to press (trial 3).
- Look whether both fingers of the gripper still close at the same time and meet in the middle: on 2026-12-31 it was opened to 70 degrees twice, and beyond 48 its gears can part.

## Switching off

- On the robot, for what an emulated computer [cannot show](../ARCHITECTURE.md#171-cutting-the-power): switch it off in the middle of a start, while it writes a new system, and during a trial. Above all, whether the old kernel in the built-in memory still opens the first partition when the power went while a note was written there. And see how long a full check of the card takes. The starter allows 180 s.
- Measure whether falls from standing harm gears or arm.
- Signing out on a card that takes no more writes is answered as done. After the next start that browser counts as signed in again, for whoever has copied its cookie. Say so on the page, as a new password does.
- A loss of servo power below about 10 ms, or one of a few servos only while they move, can pass the guard unnoticed. If servos let go in so short a time, they are sent back to their last targets: by up to about 0.2 rad in the simulator. Find out on the stand whether a real servo lets go that fast, and whether motion data stops and returns together with the power of the servos.

## To measure on the robot

- Joints pushed by hand while the robot stands on the floor: that a leg gives way without a stop after about 2.4 s, that the robot stays up on the other five, and that the foot steps back without catching when the next walk begins. Then a short knock against a leg while it walks: nothing may stop. Tried only in the simulator.
- The simulated servo wire is about twice as fast as the real one: while walking, a leg position was 0.48 to 0.58 s old on the robot, and 0.2 s in the simulator. Set the times of the simulated wire from the recordings, then find out whether anything needs the 0.25 s that `tests/board/check.py` asks for. Until then that check fails on the robot while it walks, and rightly.
- How far each leg servo stands from its target on the floor, also after an hour of standing and with a low battery. Up to `blocked_at`, 0.087 rad, arming keeps the target; 0.070 was the most seen. Look on the **Legs** screen before a Stop, and again after **Clear stop** and arming: no target may have moved.
- Whether a restarted safety program finishes a step on the floor, with a foot in the air: end `rospider-guard` hard while the robot walks. Tried only in the simulator. Restarted while the robot stands, it knows no targets: then the next arming takes the joints where they are, and the body sinks once by what the servos give way. Measure whether that is worth keeping the targets.
- Whether every leg goes back to its target after button K2 was held for a moment, on the stand. A joint that K2 left less than `blocked_at` from its target gets that target again only while another one is farther away; arming keeps it as it is.
- How long the camera needs from the exposure to the picture in the computer: a running clock in the picture. Until it is subtracted in `camera/sources/aurora930/adapter.cpp`, `taken` of a picture is the time of its arrival.
- How long `ros2 launch` needs until the ROS bridge runs, on a busy computer. Then the bridge can have a watchdog of systemd like the other programs. Until then a bridge that hangs loses control, so the robot settles, but only **Restart programs** or the administrator starts it again.
- Whether the walking program is ever silent for more than a moment under full load. After 10 s systemd ends it.
- Stop at each phase of a step, the safety program ended in the middle of a step, and an orderly lie-down of a warm robot: write the steps, then try them on the stand and on a soft floor.
- Walk as far and as straight as ordered. Measured with the lidar on 2026-12-31: on carpet the robot comes 73 to 75 % of the way forward, about 50 % sideways, and turns 77 %; on tiles 86 to 93 %. It also drifts to the left.
  - Hold the heading with the motion sensor, and measure the way with the lidar instead of counting steps.
  - Lift the feet higher when walking sideways: 12 mm today against 25 mm of the named gaits. Compare on carpet first.
- The camera dropped off its USB cable twice on 2026-12-31 while the robot was handled, never while it walked. Look at plug and cable.

## Documentation before the first public release

- Somebody who does not know the project follows the pages from an empty memory card to a standing robot, without help. Every place where they stop is a mistake of the page.
- Pictures: there is only one. Needed: how the cables go, the stand or the floor at the first start, the right standing pose beside one with a wrongly mounted horn, the screens of the page.
- Each page that says "nobody has tried this on a robot": try it, or leave it out.
- One reader checks all pages for language, length and order.

## The page

- A gap of half a second in the connection halts a robot that stands up; the next press on **Stand up** goes on. The guard could finish by itself, because it plays a stored list. But a person whose page is lost could not stop it for up to 3 s, and now the robot is still after 0.5 s.
- After **Clear stop** the page asks for the whole robot again. If the motors of one part had been turned off on purpose, that switches them on again. Found by reading; not run.
- Larger text set in the browser changes nothing, because every size in `page/src/style.css` and `page/src/controls.css` is in px. Larger text means zoom (Ctrl and +) until then. Sizes in rem alone are not enough: the heights of bar, buttons and pictures are fixed too, and have to grow with the text.

## Networks

- Take a known Wi-Fi away, on the page and with the setup file. Today a Wi-Fi is only ever added, and with two in reach nobody can say which one the robot takes. In the first setup the robot keeps its Wi-Fi at once, also one in which the owner cannot reach it; then only a cable helps.

## Building and publishing at GitHub

- Try the automatic build. The workflow files exist and have never run.
- Before the first release: start the release workflow by hand on a branch. It signs as a trial. The robot's rule must refuse that signature, and accept it with a test rule that names the branch; the same from a second repository. Keep both small signatures with their lists as test files. In the settings at GitHub: only the maintainer makes, moves or deletes `v*` tags; immutable releases on.
- On the robot: a check with `gh`, its time and memory, and one with a wrong clock. Tried on a PC only.
- **Settings**, **Update**, with the new look of the page: commit and run as links, "(not signed)" on **Go back**, a small "Not signed" beside the version in the top bar, and where the system is from.
- Compare the checksum of the pinned `gh` in `host/get-gh` with a newer one now and then: the robot's check is only as good as this program.
- Build the whole system with kernel and graphics driver there too, not only the release with our programs. Sign it the same way, and let `put-on-spare` refuse one without a signature unless the administrator insists.
- Two reasons for a stop have misleading names: `stop_button` means Stop on a page, though the robot file calls the button on the robot so, and `button_k1` is the name of one board's button. New words for both, such as `page_stop` and `robot_button`; give `stop_button` no other meaning. The cheapest time is before the first release.

## Data of the owner

- A partition of its own for recordings and the owner's files, which no update of the system touches. Until then an update of the system copies the pictures and videos, which takes room twice, and leaves recordings, programs installed by the owner and changed system files behind on the old partition, and the next one erases them.
- Say before an update of the system what will not be carried over.

## One source instead of two

- **The Python library in the middle.** It talks to the safety program itself; ROS, the assistant's tools and the web server use it instead of each having its own connection. To be done before the first public release and after the first walk on the floor, because programs of others will depend on the library.
  - The safety program stays separate, in C++, and goes on checking everything itself.
  - The library is shared code, not one shared process: each program keeps its own connection and its own rights.
  - Pictures and scans go straight from camera and lidar to who needs them.
  - The web server serves many connections at once, a simple program waits for each step: the core of the library must do both.
  - Done: the library holds what it shares with our programs, messages, codes, lines over sockets and clock, in `wire/` and `codes.py`, and what joins the wishes of several programs into one, `moving.py`, used by ROS. Its tests do not know its inside. ROS bridge, servo check, web server and recorder share one connection to the safety program, `wire/connection.py`. Programs have a kind and places of their own on the socket of the bridge, and `about.json` says what the robot is without the web server. On the robot the library uses them itself: a program works with the web server ended and without a key ([record 27](decisions/0027-programs-speak-to-the-safety-program.md)). Programs on another computer stay, with address and key.
  - To try on the robot: a program in an account with the two groups, and one without them. In the simulator all accounts are one.
  - Done: one implementation for movements, `moving.py`, for ROS and for both forms of the library, the one that waits and `hexodus.aio` to `await`. While a call waits, the library repeats its wish once a round.
  - To try on the robot, on the stand and before the first release: `walk` for seconds and for meters, `follow`, Ctrl-C in the middle of each, a program killed while it walks, and Stop. In the simulator all of them work. If a movement stutters there, the commit "One implementation of connection and movements, for programs that wait and for those with an event loop" can be taken back alone.
  - Measure on the robot what a program of the owner takes of the processor. On the desktop computer, one run of 8 s each: 30 states a second took 1.7 % of a core before and 2.3 % now, 48 `drive` a second 3.4 and 4.4 %, `walk` 2.4 and 3.2 %, raw pictures 1.4 % both times. If the robot is 10 to 20 times slower, which is not measured, the difference is 6 to 20 % of a core. The way to save: read a state once, in `link.py`, in place of twice.
  - Not done: sensors without threads in `hexodus.aio`. Each wait for a picture or scan takes a thread; with many streams at once that costs memory. Nobody needs it yet.
  - Before the first public release, register the names `hexodus` and `rospider-os` on the public Python index (on 2027-01-01 nobody had them). Our programs require the library by its name; whoever took the name first would be installed in its place wherever the wheel of the library is not given too. Until then give `pip` both wheels, as the README does.
  - `tools/move_into_library.py` goes when no branch from before the move is open any more.
- Whether a walking plan is allowed: the walking program could ask the safety program instead of keeping its own copy of the rule. Measure first how long the question takes. The safety program goes on checking every plan itself.
- Which warnings are serious: one table for page and ROS. Written, not tested, on the branch `one-source-later`.
- Sentences for refusals: the page replaces some of those in `client/src/hexodus/codes.py`. Put the better wording there.
- The three imitation robots in the tests of page, client and ROS: use the real safety program with the simulated board where possible.
- Times after which a connection counts as lost, how much free space is enough, the clock of the robot on another computer, the name of who is in control, what programs may not do: each stands in more than one place.

## To decide: keep or drop

- Updating the robot from the page.
- The second way for ROS to use the network.
- The comparison of two releases.

## Ideas

- A stop to hold in the hand that needs no network: every button of the wireless gamepad stops, none drives. Try first, on a stand, whether the control board itself reacts to the gamepad.
- Build a release for the Jetson on another computer or at GitHub, so that the robot need not run for it.
- Build only our own programs anew for a quick trial, without the packages of Ubuntu.
- **Media** renews its list by itself when another page or a program has added a picture.
- More meters, each left out for a reason:
  - Memory that the GPU uses: only the administrator may read it, and it is part of the computer's memory.
  - Wear of the memory card: these cards do not tell it. The page shows how much is written instead.
  - The exact count of restarts that systemd keeps: our programs may not ask systemd. The web program looks once a minute, so several restarts within a minute count as one.
  - Meters as a recording over days. The recorder keeps the state of the robot, not that of the computer.
