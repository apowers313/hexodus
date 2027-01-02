# What is left for later

One line for each piece of work that was put off. Who finishes one deletes its line; who puts something off adds one.

"On the robot" means a real ROSpider. The project's own has run versions up to 0.1.9, of 2027-01-02. What came later has run only in the simulator and in tests.

## Walking, servos and arm

- Walk faster than 0.15 m/s. First measure on a robot, on the stand: how fast a leg servo turns at 10 V, and how far each hip turns before parts or cables touch. With 4.4 rad/s and 0.75 rad about 0.20 m/s is possible (calculated, [ARCHITECTURE.md](../ARCHITECTURE.md) 11.5). Then change `speed`, `limits` and `max_speed` in the robot file and the time in the air in the gait, and try it on the floor in small steps with the owner's `limits.walk_speed`.
- Try **Check servos** on the real robot, in this order, on a firm floor with 40 cm free, one hand at the power switch. Go on only when a step went well. No motor has pushed a knee or a hip against its own metal yet, and nobody knows how hard a servo then presses. Steps 2 to 5 run from a terminal and store nothing: `python -m hexodus_robot.selfcheck --joints NAMES --touches N --past DEGREES`, with the settings and the account of the web program ([ARCHITECTURE.md](../ARCHITECTURE.md) 10.5).
  1. Motors off: push the elbow and one leg out of their range by hand. Turn on the motors, then stand up. The arm may move by itself for a moment, to the limit stored in its servo, and the page should say so at **Turn on motors**: "The arm may move a little." No Stop may follow.
  2. The arm: `--joints limb_yaw,limb_shoulder,limb_elbow,limb_wrist,limb_roll,gripper`. Watch lidar, body and floor: by the drawing 13 to 54 mm stay free. Backward the shoulder comes near the top plate; there the robot may refuse to go on, which is no fault.
  3. One knee, one touch, its target at most 3 degrees past the drawn end: `--joints lf_lower --touches 1 --past 3`. Watch voltage (it dips with the current) and temperature on the page. Does the plastic give? Do the other five feet stay where they are?
  4. The same knee with three touches, `--past 20`. They must agree within 1 degree.
  5. One front hip: `--joints lf_hip --touches 1 --past 3`, then three touches. By the drawing the leg stays about 12 mm from the lidar.
  6. All of it, on the page. Before that, once: press Stop while a knee is at its end, and lift the robot while a leg is in the air; it must stop and hold.
  7. All of it again. The ends of both checks must agree within 1 degree, and the second may set nothing. Set the thresholds in `src/hexodus_robot/selfcheck/check.py` from what both say: rest short of the target, voltage, tilt, and the times.
  8. Walk 0.5 m, and measure with the lidar whether the drift to the left and the short way got smaller.
  9. Only then a planted fault: one knee horn moved by one tooth. Then **Undo**.
  - After a good run: delete `tests/robot/joint_ends.py` with its test and its part in `docs/how-to/repair.md`. The check does the same.
- Find the zero point of the arm's joints by itself, which the check cannot: the depth camera sees the floor (gives the sum of shoulder, elbow and wrist), or the body tilts a little while the outstretched arm turns (turntable).
- Stand up and walk on the stand on battery under full load, and log the input voltage of the computer (the list of trials in [ARCHITECTURE.md](../ARCHITECTURE.md), section 20.2, has the details).
- Try what the servos do just after power-on, and how firmly the gripper has to press. `tests/robot/first_contact.py` asks both.
- Look whether both fingers of the gripper still close at the same time and meet in the middle: on 2026-12-31 it was opened to 70 degrees twice, and beyond 48 its gears can part.

## Memory card, switching on and off

- A complete new card in the real robot, written from the image on the release page and set up in a browser over the robot's own Wi-Fi. Both were tried only in an emulated computer and with a made-up robot. It is the first thing that every owner does.
- On the robot, for what an emulated computer [cannot show](../ARCHITECTURE.md#171-cutting-the-power): switch it off in the middle of a start, while it writes a new system, and during a trial. Above all, whether the old kernel in the built-in memory still opens the first partition when the power went while a note was written there. And see how long a full check of the card takes, of `system-a` and `robot-data` together. The starter allows 180 s from its handover until SSH runs. A longer check would be cut off by a reset, and again at the next start. Then the limit has to go, or the system has to switch that watchdog off before the check.
- On the robot: **Shut down...** from standing. Measure how long until the computer is off (the page waits 90 s, which is systemd's own limit for a program that does not end, not a measurement), see what its lights do, and whether the display then says "Safe to switch off" and keeps it. That the board keeps its text is read in the specification, not measured. Put the real time into `OFF_WITHIN` in `web/app.py`.
- The starter with its repair (`starter/init`, `e2fsck`) on a real Nano: does `e2fsck` run under the old kernel, and how long does it take for a system? That kernel should feed the watchdog of the power chip by itself meanwhile.
- Measure whether falls from standing harm gears or arm.
- A loss of servo power below about 10 ms, or one of a few servos only while they move, can pass the guard unnoticed. If servos let go in so short a time, they are sent back to their last targets: by up to about 0.2 rad in the simulator. Find out on the stand whether a real servo lets go that fast, and whether motion data stops and returns together with the power of the servos.

## To measure on the robot

- Tilt the standing body farther than 8.6 degrees. By the geometry of the legs the limit is small: forward or back alone 18 to 25 degrees are possible, to the side 18 to 29. With a reserve of 0.1 rad in every joint, 10 mm under the body and 30 mm of balance with the arm anywhere, this is left (calculated, in degrees):

  | Height | Forward, back | Left, right | Both at once, together |
  |---|---|---|---|
  | 60 mm | 14 | 15 | 12 |
  | 70 mm | 18 | 20 | 16 |
  | 80 mm | 21 | 23 | 20 |
  | 92 mm | 20 | 28 | 23 |
  | 110 mm | 17 | 22 | 19 |
  | 125 mm | 16 | 17 | 15 |

  Joints end it, or the floor under a low body; balance never does. Today both limits at once are 12 degrees together, which is all there is at 60 mm. One limit for every height could be 10 degrees from 70 mm up, or 14 for one direction alone. Not calculated: what the servos on the low side have to hold, whether feet slip, and whether legs touch each other or the body. So first on the robot: 10, 12, then 14 degrees in each direction at 92 mm, one hand at the power switch, and watch load, temperature and feet. Then change `pose` in the robot file.
- Calibrate the tilt sensor of the robot that was measured on 2026-12-30 and 2026-12-31: standing level by its legs, it said 2.0 to 2.5 degrees to the right in every recording. On 2027-01-02 again: 2.4 standing, 2.1 lying, and the same while the robot turned by 200 degrees, so it is no slope of the floor. And as it lies on its belly with nearly the same number, it is not the legs, but the sensor or how it is mounted. Compare with a level on the top plate, then store it.
- Whether hips and upper legs can be measured well enough to store what their ends say: two checks on two floors must agree within 1 degree. And whether the free way of the check may be faster than 20 degrees a second: nobody has measured how far a free joint is behind at 40. An upper leg that sits off by less than a whole tooth is not named by the check.
- Joints pushed by hand while the robot stands on the floor: that a leg gives way without a stop after about 2.4 s, that the robot stays up on the other five, and that the foot steps back without catching when the next walk begins. Then a short knock against a leg while it walks: nothing may stop. Tried only in the simulator.
- How far each leg servo stands from its target on the floor, also after an hour of standing and with a low battery. Up to `blocked_at`, 0.087 rad, arming keeps the target; 0.070 was the most seen. Look on the **Robot** screen, under **Angle**, before a Stop, and again after **Clear stop** and arming: no target may have moved.
- One joint led to its own metal (`touch`), in the order given above for **Check servos**: how hard a knee presses when its target is 6 degrees past the metal, whether the plastic gives, whether less than 3 degrees past it, where only heat ends the press, is harmless, and whether the joint really rests within a degree after a Stop. Three touches in turn may not be stopped with `joint_blocked`, also where readings are late. And with the foot 18 cm up: does the robot lie down and stand up from there without tipping? Leg positions were up to 0.58 s old on the real wire, so the joint may be slower than the 10 degrees a second. Tried only in the simulator.
- Whether a restarted safety program finishes a step on the floor, with a foot in the air: end `hexodus-guard` hard while the robot walks. Tried only in the simulator. Restarted while the robot stands, it knows no targets: then the next arming takes the joints where they are, and the body sinks once by what the servos give way. Measure whether that is worth keeping the targets.
- Whether every leg goes back to its target after button K2 was held for a moment, on the stand. A joint that K2 left less than `blocked_at` from its target gets that target again only while another one is farther away; arming keeps it as it is.
- How old the positions of the joints get while the robot walks and its arm moves: on the stand, walk ahead at 0.1 m/s and turn all five joints of the arm to and fro for a minute, with `tests/board/check.py` beside it. In the simulator a joint that moves was up to 0.7 s old and one at rest 1.4 s. The rule for blocked joints needs three readings within a step cycle, 2.4 s, so a joint at rest may then be judged late. Promised are 0.25 and 0.75 s, and only for an arm at rest. If the robot shows the same, legs have to be read before the arm.
- How long the camera needs from the exposure to the picture in the computer: a running clock in the picture. Until it is subtracted in `camera/sources/aurora930/adapter.cpp`, `taken` of a picture is the time of its arrival.
- Recording everything, for ten minutes, half of them walking, with the camera at its full rate. Only calculated so far:
  - Processor time and memory of the recorder. Its unit may take 90 MiB; a file holds its index in memory until it ends, so look again after 30 minutes.
  - Bytes a second on the card, and `missed` of `GET recording`. Is the card too slow, give up depth at every second picture first.
  - That no round of the safety program and no plan is later than without it: `tests/board/check.py`.
  - Whether `library` of a picture is filled, and in which units: does `capture_timestamp` count evenly with the pictures, and does `rgb_exposure` change when the light does? If it is a clock of the camera, it can tell the time of the exposure. The camera's adapter must be compiled again on the robot first.
- How long `ros2 launch` needs until the ROS bridge runs, on a busy computer. Then the bridge can have a watchdog of systemd like the other programs. Until then a bridge that hangs loses control, so the robot settles, but only **Restart programs** or the administrator starts it again.
- Whether the walking program is ever silent for more than a moment under full load. After 10 s systemd ends it. On a PC, beside three busy programs on its core and behind all of them, it was silent for 1.3 s at most; the card and the memory of the robot were not tried.
- A leg joint that swings by less than about 8 degrees does not always stop the robot when it is held: the hips in a walk to the side, a middle leg at 0.02 m/s (calculated). Find out on the stand how hard such a servo then pushes and how warm it gets.
- Hold one leg gently with a stick while the robot walks on the stand, at the end of its swing and in the middle, also at 0.15 m/s ahead an upper joint of a rear leg and the knee of a middle leg: it must stop within about 3 seconds, for that knee 6, and name the joint. And walk for ten minutes on carpet: it must never say so without a reason. Tried only in the simulator.
- Stop at each phase of a step, the safety program ended in the middle of a step, and an orderly lie-down of a warm robot: write the steps, then try them on the stand and on a soft floor.
- Measure on the Nano with `tests/board/check.py` what the longest plan costs since the repair of 2027-01-02. Where the robot would halt, a plan tries one way more, but the tries share their work: in the test the dearest takes 3030 lines of Python where it took 3230, in random walks with a moving arm 4100 where it took 6000, and while the arm moves every plan takes 900 lines less. The longest took 16.5 ms before, of 16.7 that there are. One late plan is bridged; two in a row hold a walk up.
- Walk to the side with the repair of 2027-01-02, first on the stand, then on the floor: 3 s to each side at 0.05 m/s, ten times, each from where the last one ended. In a drive of 2027-01-02 the robot halted twice by itself, for half a second, because a knee would have needed a few percent more speed than the 3.3 rad/s it may have. Calculated for 400 walks it happened about 180 times, now never. In `state` the field `walking` may not go away while the wish has speed.
- The first two seconds of a walk are slow: the body goes at half of its speed until every foot has had its first step, and is at full speed only after 1.5 to 2.2 s (seen on a robot in every start from rest but two, 2027-01-02). A foot far behind could be lifted first, or two at once. Try it in the simulator with many starts before a robot.
- Why measured joints move a tenth less than ordered while they carry: hips 0.90, knees 0.92 of the ordered angle after the delay of 0.1 s is taken out, and the feet lift 20 mm of 24. That costs 5 to 11 percent of the way, uncertain by 3; of the 27 percent that are missing on that floor the rest is lost between foot and floor. A longer stroke would give it back; walks of an ordered distance do not need it. To correct it in the order: multiply the swing of each joint around its middle while the foot is on the floor, by 1.11 at the hips and 1.09 at the knees, or let the gait plan 10 percent more body speed than it tells. Small in code, but first it takes a measurement on a robot, of each joint, loaded and unloaded, at two speeds and two voltages, as a factor that is right for one robot can be wrong for the next. The risks: joints are asked for a tenth more speed, and the knees are at their limit already (see the halts above), so the fastest walk gets slower or feet lift lower; feet on the floor work against each other when the legs' factors differ, which heats servos and slips; angles come nearer to their limits; and where a joint does not fall short, the robot goes too far. So measure first, and try it on the stand.
- The `drop` of the battery in the robot file: on 2027-01-02 standing cost about 0.2 V at once and walking 0.11 more, where the file has 0.15 and 0.40. So the charge reads up to 10 points higher at the end of a long walk than after a rest. Measure both with a full and a half-empty battery, and the voltage ten minutes after lying down; then set `drop` and `charge`.
- Walk as far and as straight as ordered: tried in the simulator and on recordings only. On the same carpet and on tiles, walk 0.5 m ahead and back, 0.3 m to the left at 0.04 m/s, and turn by 90 degrees, and measure with a tape. `by` of the answer must be `lidar`, the way right to 2 cm, and the robot straight to 2 degrees. Then the same with a hand over the lidar: `by` is `steps`. Then 0.5 m ahead asked at 0.15 m/s and 0.3 m to the left asked at 0.1 m/s: it must get there. And turn the walking robot by hand by about 30 degrees: the answer must say so.
  - To the left the feet now lift 25 mm in place of 12. If brushing the pile was the cause, a walk by steps comes about three quarters of the way in place of half.
  - How busy the other cores are while the way is measured, and that no more plans are late than before: `tests/board/check.py` while the robot walks. Among them the dearest plan: one for which the first way breaks a rule tries others, and the first of an order looks for its speed.
  - How much memory the walking program and the one that measures hold together: on a PC 72 MiB of the 200 that both may have.
- The camera dropped off its USB cable twice on 2026-12-31 while the robot was handled, never while it walked. Look at plug and cable.

## Documentation before the first public release

- Somebody who does not know the project follows the pages from an empty memory card to a standing robot, without help. Every place where they stop is a mistake of the page.
- More pictures: how the cables go, the robot on a stand, and the right standing pose beside one with a wrongly mounted horn. The screens of the website are there.
- Each page that says "nobody has tried this on a robot": try it, or leave it out.

## The website

- A gap of half a second in the connection halts a robot that stands up; the next press on **Stand up** goes on. The guard could finish by itself, because it plays a stored list. But a person whose page is lost could not stop it for up to 3 s, and now the robot is still after 0.5 s.
- After **Clear stop** the page asks for the whole robot again. If the motors of one part had been turned off on purpose, that switches them on again. Found by reading; not run.

## Building and publishing at GitHub

- The last step of [the trial of the signature](how-to/release.md#once-before-the-first-release-try-the-signature), on the robot: a system that is signed, but not as a release, must be refused.
- How long the robot takes to check the signature of an update, how much memory that needs, and what it says when its clock is wrong. Tried on a PC only.
- **Settings**, **System**: show the commit and the build at GitHub as links, "(not signed)" on **Go back**, and a small "Not signed" beside the version in the top bar.
- Now and then take a newer `gh` into `host/get-gh`, with its checksum: with this program of GitHub the robot checks signatures, and the check is only as good as the program.
- The system for the Nano that GitHub builds and signs, on the robot for the first time: `put-on-spare` with a packed file, a start without CUDA (the driver must wake the GPU, and no unit may fail), then `gpu/get-parts` on the robot, and a card made from the image.
- Our own program for the graphics processor in the public system, so that the GPU works without `gpu/get-parts`: GitHub would compile it with CUDA. It then holds a piece of CUDA, `libcudart_static.a`. Attachment A of CUDA's license allows that under conditions that somebody must read first; `card/may-be-published` refuses it until then.
- Keep the sources of the starter's programs from Ubuntu 18.04 (kexec, busybox, e2fsck, C library, zlib) beside the card image as well. Ubuntu's archive has them today.

## The Python library

- Website, ROS bridge and assistant reach the safety program through the same Python library as an owner's program ([why](decisions/0029-one-library-in-the-middle.md)). What is left of that:
  - Not done: sensors without threads in `hexodus.aio`. Each wait for a picture or scan takes a thread; with many streams at once that costs memory. Nobody needs it yet.
  - Before the first public release, register the names `hexodus` and `hexodus` on the public Python index (on 2027-01-01 nobody had them). Our programs require the library by its name; whoever took the name first would be installed in its place wherever the wheel of the library is not given too. Until then give `pip` both wheels, as the README does.
  - `tools/move_into_library.py` goes when no branch from before the move is open any more.
  - Three places of the library still do a thing of their own beside `Connection`, each for a reason. `Link.request` waits for an answer as `Connection.ask` does, but it also gives control back when the call that asked was interrupted, and it reads the answers of a later robot, which the checked types refuse. `Local.stop` sends hello and Stop in one piece and waits for neither, so that a safety program that hangs has the Stop before it as soon as it goes on. Sensors have a reader for threads (`SensorSocket`) and one for an event loop (`wire/sensors.py`). Joining them pays when one of them has to change anyway.
  - Tests that are missing: a path for ROS that begins at a joint outside its range, and Ctrl-C during `gripper`, `arm` and `release`.
- Whether a walking plan is allowed: the walking program could ask the safety program instead of keeping its own copy of the rule. Measure first how long the question takes. The safety program goes on checking every plan itself.

## To do at the robot before the first release

Since 2027-01-01 the website, the ROS bridge and the assistant reach the safety program through the Python library. The robot has been driven that way, but these checks were made only in the simulator, where all accounts are one and nothing has weight.

On the computer of the robot, motors off:

- A program in an account with the groups `hexodus-ros` and `hexodus-sensors` connects without address and key; one in an account without them is told which groups are missing.
- The same program goes on after `systemctl stop hexodus-web`.
- Processor and memory of web server and library, with a release from before 2027-01-01 and with this one: 30 states a second, `drive` 48 times a second, pictures as JPEG and raw. On the desktop computer, before a movement read each state only once, one run of 8 s each: states took 1.7 % of a core before and 2.3 % now, `drive` 3.4 and 4.4 %, `walk` 2.4 and 3.2 %, raw pictures 1.4 % both times. If the robot is 10 to 20 times slower, which is not measured, the difference is 6 to 20 % of a core.
- `tests/robot/key_to_servo.py`, before and after: the way from a key to the servo has not become longer.

On the stand, feet in the air, then once on the floor:

- `walk` for seconds, for meters and for an angle, and `follow` with the arm: no stutter.
- Ctrl-C in the middle of each: the robot settles and keeps its feet under it.
- A program killed with `kill -9` while it walks: the robot settles within about a second.
- Stop on the page during each, and the button at the robot: the program is told `page_stop` or `robot_button`.
- ROS at the same time as a program of the owner: who comes second is refused and told who is in control.

Picking up from the floor, before it can be trusted. So far it has run only with simulated servos, which do not sag, and a camera without the bending of a lens. First on
the stand over a board at the height of the floor, then standing on the floor, with a soft block, and nobody's hands near the gripper:

- How well the bars match the floor: press on a small mark 15, 20 and 25 cm ahead, in the middle and at both sides, lower the open hand, and measure how far the middle of the jaws is from the mark.
  The bars leave out the bending of the lens, and trust the place of the camera on the hand, the zero of every servo and the height of the body. More than 1 cm off is too much: then correct the picture by the numbers of the lens first.
- Whether the camera, looking at the floor, shows a thing half a meter ahead and the near edge of the reach at once, and whether anything of the robot hides a part of it.
- Whether the height of a thing is told well enough by the picture (to a centimeter in the drawn one; not at all from straight above): take a block 6 cm high and one 2 cm high, and see where the pads hold them and that the palm presses on neither.
- How well a thing is found by its color (`page/src/ui/thing.ts`): press on the front edge, the middle and the back edge of a block, a pen and something patterned or shiny, on the floors
  of the home, by day and by lamplight, and look whether the bars stand across its middle each time. A thing of the color of the floor is not found; the range of the same camera could tell it.
  In drawn pictures the middle is at most 1 cm off, and across the jaws 2 mm in nine of ten presses, 3 mm at worst. A thing 4 cm wide that stands diagonally leaves the leaning jaws no more than that.
- How far the hand sags, stretched out, empty and with 50 g: the height of the jaws over the floor against what the page reckons. It measures the sag over the place (`weighs` in `page/src/ui/take.ts`) and
  leads the hand so much farther. What the sag may change on the way down is 13 mm (`NEARLY`), a guess, and a joint that stands more than 0.15 rad from its order (`MOST`) counts as held by something.
- Whether the servos notice a touch: lower the hand onto a book and onto a cup, and look whether the page says "Touched something", how late, and how hard the hand presses by then. It goes by angles that no
  longer follow, five reports long (`STALLED`, `STILL`), and longer while the robot has not heard yet where to go (`UNHEARD`); the servos do not report force.
- Whether a pen that lies turned by 67.5 or 112.5 degrees is taken each time.
- How the hand goes after it touched something while putting down where no mark was set: 1 cm up, and at once to where its line would have ended, so a hand that leans goes aside there and
  may push what it stands on (the step `down` in `page/src/ui/take.ts`).
- Whether the jaws open before the hand has come free of what it touched (the step `open` there): where the arm is slow to come back up, they open while it lifts.
- Whether "Holding" is true with a pen, a block and something soft, and whether "Nothing taken" is said with nothing.
- How far hand and legs still go after the button is let go, and after the Wi-Fi is switched off.
- The four joysticks of **Home** pushed to the rim: full speed of the legs and of the hand, with the gentle start, on the floor the robot will walk on. Before, a joystick began at half of it.
  A small joystick at its ring turns its one servo so that the hand goes 0.12 m/s, as where it is led, and by 60 degrees a second at most (`HAND` and `TURN` in `page/src/ui/controls.ts`): look whether the robot shakes.

## What owners add: containers

Decided on 2027-01-02: what an owner adds to the robot goes into containers, because that keeps things neat, contained and reproducible. Spot (Boston Dynamics) and BlueOS do it that way too. Nothing of this is built.

- **A project is one folder with one file** that says what it needs and what it starts. Any robot can build it again from that. It lies on the partition `robot-data`, which no newer system touches, can start with the robot, and starts again after a crash.
- **A workspace to try things out**, in which `sudo apt install` works. What proves useful there goes into the file of a project.
- **On the website and through MCP:** run a container from an address, or from an image that the owner uploads. Choose which devices it gets, such as the graphics processor, a camera, a USB device or sound. See what runs, its log and what it uses; stop it, start it and remove it.
- **Safety:** a container reaches the robot only as any other program does, with an application key of its own. It never gets the sockets inside the robot, the bus of the servos or the control board, also not as a device to choose. It has limits for memory and processor time, so that walking and the safety program keep theirs.
- **Who may start one:** a container is a program of somebody else on the robot. An assistant may propose one, but the owner says yes on the website, and sees address, devices and rights first. An address is kept with the checksum of its image, so that it does not become another program unnoticed.
- **To find out first:** podman with systemd units, distrobox, or both; what it costs on a Nano with 4 GB in memory and on the card; whether ROS 2, the graphics processor and USB devices work in it.
- **What an owner changes in the system itself** (`apt`, `/etc`, `/usr/local`) is only listed by a system update today, and then left behind. A second way to try: copy the whole running system to the other partition, upgrade the copy, and start it on trial. Until then the guide to updates must say plainly what stays behind.
- **For all of this** the published system file of every version must be kept: a later update can tell from it what an owner has changed.
- **Each release says which parts have really changed**, under its one version number.

## To decide: keep or drop

- `ros.transport = "zenoh"`, the second way for ROS programs to reach each other, beside Fast DDS. Nobody is known to use it.

## Ideas

- A stop to hold in the hand that needs no network: every button of the wireless gamepad stops, none drives. Try first, on a stand, whether the control board itself reacts to the gamepad.
- Play a recording from the robot's own page, without a computer that has this project. Today the file is downloaded and played there.
- More meters, each left out for a reason:
  - Memory that the GPU uses: only the administrator may read it, and it is part of the computer's memory.
  - Wear of the memory card: these cards do not tell it. The page shows how much is written instead.
  - The exact count of restarts that systemd keeps: our programs may not ask systemd. The web program looks once a minute, so several restarts within a minute count as one.
  - Meters as a recording over days. The recorder keeps the state of the robot, not that of the computer.
