# What is left for later

One line for each piece of work that was put off. Who finishes one deletes its line; who puts something off adds one.

## Before the robot walks on the floor

- Walk faster than 0.15 m/s. First measure on a robot, on the stand: how fast a leg servo turns at 10 V, and how far each hip turns before parts or cables touch. With 4.4 rad/s and 0.75 rad about 0.20 m/s is possible (calculated, [ARCHITECTURE.md](../ARCHITECTURE.md) 11.5). Then change `speed`, `limits` and `max_speed` in the robot file and the time in the air in the gait, and try it on the floor in small steps with the owner's `limits.walk_speed`.
- Try **Check servos** on the real robot, in this order, on a firm floor with 40 cm free, one hand at the power switch. Go on only when a step went well. No motor has pushed a knee or a hip against its own metal yet, and nobody knows how hard a servo then presses. Steps 2 to 5 run from a terminal and store nothing: `python -m rospider_os.selfcheck --joints NAMES --touches N --past DEGREES`, with the settings and the account of the web program ([ARCHITECTURE.md](../ARCHITECTURE.md) 10.5).
  1. Motors off: push the elbow and one leg out of their range by hand. Turn on the motors, then stand up. The arm may move by itself for a moment, to the limit stored in its servo, and the page should say so at **Turn on motors**: "The arm may move a little." No Stop may follow.
  2. The arm: `--joints limb_yaw,limb_shoulder,limb_elbow,limb_wrist,limb_roll,gripper`. Watch lidar, body and floor: by the drawing 13 to 54 mm stay free. Backward the shoulder comes near the top plate; there the robot may refuse to go on, which is no fault.
  3. One knee, one touch, its target at most 3 degrees past the drawn end: `--joints lf_lower --touches 1 --past 3`. Watch voltage (it dips with the current) and temperature on the page. Does the plastic give? Do the other five feet stay where they are?
  4. The same knee with three touches, `--past 20`. They must agree within 1 degree.
  5. One front hip: `--joints lf_hip --touches 1 --past 3`, then three touches. By the drawing the leg stays about 12 mm from the lidar.
  6. All of it, on the page. Before that, once: press Stop while a knee is at its end, and lift the robot while a leg is in the air; it must stop and hold.
  7. All of it again. The ends of both checks must agree within 1 degree, and the second may set nothing. Set the thresholds in `src/rospider_os/selfcheck/check.py` from what both say: rest short of the target, voltage, tilt, and the times.
  8. Walk 0.5 m, and measure with the lidar whether the drift to the left and the short way got smaller.
  9. Only then a planted fault: one knee horn moved by one tooth. Then **Undo**.
  - After a good run: delete `tests/robot/joint_ends.py` with its test and its part in `docs/how-to/repair.md`. The check does the same.
- Find the zero point of the arm's joints by itself, which the check cannot: the depth camera sees the floor (gives the sum of shoulder, elbow and wrist), or the body tilts a little while the outstretched arm turns (turntable).
- Stand up and walk on the stand on battery under full load, and log the input voltage of the computer (trial 13 in [ARCHITECTURE.md](../ARCHITECTURE.md)).
- Try what the servos do just after power-on, and how firmly the gripper has to press (trial 3).
- Look whether both fingers of the gripper still close at the same time and meet in the middle: on 2026-12-31 it was opened to 70 degrees twice, and beyond 48 its gears can part.

## Switching off

- A new card with the partition of the owner's data, `robot-data`, in the real robot: made and tried only in an emulated computer.
- On the robot, for what an emulated computer [cannot show](../ARCHITECTURE.md#171-cutting-the-power): switch it off in the middle of a start, while it writes a new system, and during a trial. Above all, whether the old kernel in the built-in memory still opens the first partition when the power went while a note was written there. And see how long a full check of the card takes, of `system-a` and `robot-data` together. The starter allows 180 s from its handover until SSH runs. A longer check would be cut off by a reset, and again at the next start. Then the limit has to go, or the system has to switch that watchdog off before the check.
- Measure whether falls from standing harm gears or arm.
- Signing out on a card that takes no more writes: the robot now says that after its next start that browser counts as signed in again. The page does not show it yet: **Sign out** has to wait for the answer of `POST logout` and show its message.
- A loss of servo power below about 10 ms, or one of a few servos only while they move, can pass the guard unnoticed. If servos let go in so short a time, they are sent back to their last targets: by up to about 0.2 rad in the simulator. Find out on the stand whether a real servo lets go that fast, and whether motion data stops and returns together with the power of the servos.

## To measure on the robot

- Whether hips and upper legs can be measured well enough to store what their ends say: two checks on two floors must agree within 1 degree. And whether the free way of the check may be faster than 20 degrees a second: nobody has measured how far a free joint is behind at 40. An upper leg that sits off by less than a whole tooth is not named by the check.
- Joints pushed by hand while the robot stands on the floor: that a leg gives way without a stop after about 2.4 s, that the robot stays up on the other five, and that the foot steps back without catching when the next walk begins. Then a short knock against a leg while it walks: nothing may stop. Tried only in the simulator.
- How far each leg servo stands from its target on the floor, also after an hour of standing and with a low battery. Up to `blocked_at`, 0.087 rad, arming keeps the target; 0.070 was the most seen. Look on the **Legs** screen before a Stop, and again after **Clear stop** and arming: no target may have moved.
- One joint led to its own metal (`touch`), in the order given above for **Check servos**: how hard a knee presses when its target is 6 degrees past the metal, whether the plastic gives, whether less than 3 degrees past it, where only heat ends the press, is harmless, and whether the joint really rests within a degree after a Stop. Three touches in turn may not be stopped with `joint_blocked`, also where readings are late. And with the foot 18 cm up: does the robot lie down and stand up from there without tipping? Leg positions were up to 0.58 s old on the real wire, so the joint may be slower than the 10 degrees a second. Tried only in the simulator.
- Whether a restarted safety program finishes a step on the floor, with a foot in the air: end `rospider-guard` hard while the robot walks. Tried only in the simulator. Restarted while the robot stands, it knows no targets: then the next arming takes the joints where they are, and the body sinks once by what the servos give way. Measure whether that is worth keeping the targets.
- Whether every leg goes back to its target after button K2 was held for a moment, on the stand. A joint that K2 left less than `blocked_at` from its target gets that target again only while another one is farther away; arming keeps it as it is.
- How long the camera needs from the exposure to the picture in the computer: a running clock in the picture. Until it is subtracted in `camera/sources/aurora930/adapter.cpp`, `taken` of a picture is the time of its arrival.
- How long `ros2 launch` needs until the ROS bridge runs, on a busy computer. Then the bridge can have a watchdog of systemd like the other programs. Until then a bridge that hangs loses control, so the robot settles, but only **Restart programs** or the administrator starts it again.
- Whether the walking program is ever silent for more than a moment under full load. After 10 s systemd ends it. On a PC, beside three busy programs on its core and behind all of them, it was silent for 1.3 s at most; the card and the memory of the robot were not tried.
- A leg joint that swings by less than about 8 degrees does not always stop the robot when it is held: the hips in a walk to the side, a middle leg at 0.02 m/s (calculated). Find out on the stand how hard such a servo then pushes and how warm it gets.
- Hold one leg gently with a stick while the robot walks on the stand, at the end of its swing and in the middle, also at 0.15 m/s ahead an upper joint of a rear leg and the knee of a middle leg: it must stop within about 3 seconds, for that knee 6, and name the joint. And walk for ten minutes on carpet: it must never say so without a reason. Tried only in the simulator.
- Stop at each phase of a step, the safety program ended in the middle of a step, and an orderly lie-down of a warm robot: write the steps, then try them on the stand and on a soft floor.
- Find out why a walk to the side sometimes breaks off and begins anew. In the simulator, after 121 rounds ahead at 0.15 m/s and a rest, 4 seconds to the left at 0.1 m/s come 0.25 m in place of 0.39; after 122 rounds all is well. It was so before the feet lifted higher to the side, too. A walk of an ordered distance only takes longer. `test_it_walks_and_stops_on_the_simulated_robot` fails now and then for this reason.
- Walk as far and as straight as ordered: tried in the simulator and on recordings only. On the same carpet and on tiles, walk 0.5 m ahead and back, 0.3 m to the left at 0.04 m/s, and turn by 90 degrees, and measure with a tape. `by` of the answer must be `lidar`, the way right to 2 cm, and the robot straight to 2 degrees. Then the same with a hand over the lidar: `by` is `steps`. Then 0.5 m ahead asked at 0.15 m/s and 0.3 m to the left asked at 0.1 m/s: it must get there. And turn the walking robot by hand by about 30 degrees: the answer must say so.
  - To the left the feet now lift 25 mm in place of 12. If brushing the pile was the cause, a walk by steps comes about three quarters of the way in place of half.
  - How busy the other cores are while the way is measured, and that no more plans are late than before: `tests/board/check.py` while the robot walks. Among them the dearest plan: one for which the first way breaks a rule tries others, and the first of an order looks for its speed.
  - How much memory the walking program and the one that measures hold together: on a PC 72 MiB of the 200 that both may have.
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

- Take a known Wi-Fi away on the page. The robot can do it: `GET wifi` lists them as `known`, and `POST wifi/forget` takes one away ([ARCHITECTURE.md](../ARCHITECTURE.md) 13.4).

## Building and publishing at GitHub

- Try the automatic build. The workflow files exist and have never run.
- Before the first release: make [the settings and the trial of the signature](how-to/release.md) at GitHub. Everything for it is written; the tests of the kept signatures are skipped until then.
- On the robot: a check with `gh`, its time and memory, and one with a wrong clock. Tried on a PC only.
- **Settings**, **Update**, with the new look of the page: commit and run as links, "(not signed)" on **Go back**, a small "Not signed" beside the version in the top bar, and where the system is from.
- Compare the checksum of the pinned `gh` in `host/get-gh` with a newer one now and then: the robot's check is only as good as this program.
- The signed system for the Nano, on the robot for the first time: `put-on-spare` with a packed file, a start without CUDA (the driver must wake the GPU, and no unit may fail), then `gpu/get-parts` on the robot, and a card made from the image.
- **The owner sets** [one variable at GitHub](how-to/release.md#once-before-the-first-release-settings-at-github) to yes for NVIDIA's files in the public system. That the driver's libraries go in is decided; its firmware and the one for USB were not named, and their licenses seem to allow it. Until then GitHub makes no system and no card image.
- Our GPU part in the public system, so that the GPU works without `gpu/get-parts`: GitHub would compile it with CUDA. It then holds a piece of CUDA, `libcudart_static.a`. Attachment A of CUDA's license allows that under conditions that somebody must read first; `card/may-be-published` refuses it until then.
- Keep the sources of the starter's three programs from Ubuntu 18.04 (kexec, busybox, C library) beside the card image as well. Ubuntu's archive has them today.
- Two reasons for a stop have misleading names: `stop_button` means Stop on a page, though the robot file calls the button on the robot so, and `button_k1` is the name of one board's button. New words for both, such as `page_stop` and `robot_button`; give `stop_button` no other meaning. The cheapest time is before the first release.

## One source instead of two

- **The Python library in the middle.** It talks to the safety program itself; ROS, the assistant's tools and the web server use it instead of each having its own connection. To be done before the first public release and after the first walk on the floor, because programs of others will depend on the library.
  - The safety program stays separate, in C++, and goes on checking everything itself.
  - The library is shared code, not one shared process: each program keeps its own connection and its own rights.
  - Pictures and scans go straight from camera and lidar to who needs them.
  - The web server serves many connections at once, a simple program waits for each step: the core of the library must do both.
  - Decide with it whether Python programs on another computer stay.
  - Ready for it: what joins the wishes of several programs into one, `moving.py` of the library, used by ROS; tests of the library that do not know its inside; and files of `rospider_os` that need nothing else of ours, listed as `SHARED` in `tests/test_layers.py`. The next step moves those into the library. Until then `moving.py` needs `rospider_os` installed; nothing public uses it.
- Whether a walking plan is allowed: the walking program could ask the safety program instead of keeping its own copy of the rule. Measure first how long the question takes. The safety program goes on checking every plan itself.
- Which warnings are serious: one table for page and ROS. Written, not tested, on the branch `one-source-later`.
- Sentences for refusals: the page replaces some of those in `src/rospider_os/errors.py`. Put the better wording there.
- The three imitation robots in the tests of page, client and ROS: use the real safety program with the simulated board where possible.
- Times after which a connection counts as lost, how much free space is enough, the clock of the robot on another computer, the name of who is in control, what programs may not do: each stands in more than one place.

## To decide: keep or drop

- Python programs that run on another computer: decide with the library in the middle, above.
- The second way for ROS to use the network.

## Ideas

- A stop to hold in the hand that needs no network: every button of the wireless gamepad stops, none drives. Try first, on a stand, whether the control board itself reacts to the gamepad.
- Build a release for the Jetson on another computer or at GitHub, so that the robot need not run for it.
- **Media** renews its list by itself when another page or a program has added a picture.
- More meters, each left out for a reason:
  - Memory that the GPU uses: only the administrator may read it, and it is part of the computer's memory.
  - Wear of the memory card: these cards do not tell it. The page shows how much is written instead.
  - The exact count of restarts that systemd keeps: our programs may not ask systemd. The web program looks once a minute, so several restarts within a minute count as one.
  - Meters as a recording over days. The recorder keeps the state of the robot, not that of the computer.
