# Requirements for the robot software

This file says what the software must do, how well, and within which limits. It does
not choose the design. The first robot is the Hiwonder ROSpider, a six-legged walker with a 6-servo arm.
Nothing here was tried on the robot.

## 0. How to read this file

**Who says it.** Every requirement carries one of two marks:

- **OWNER**: from the owner's list, section 1. Treated as fixed.
- **PROPOSED**: added while designing. It may be changed or struck out. Nearly every *number* here is proposed, also where
  the requirement behind it is the owner's. A number is a starting value until it has been measured.

**How a fact is known.** *Measured* (on this robot model), *read* (in a document, the maker's code or the
maker's published firmware file), *calculated*, or *judgment*. Marks such as [H1] point to section 11.

**Words.**

- **Control board**: the STM32 board between computer and servos. **Computer**: the Jetson Nano or its
  successor.
- **Servo wire**: the single wire that all 24 servos share.
- **Servo owner**: the one running program that opens the control board's port.
- **Client**: anything that asks the robot to do something: web page, assistant, Python program, ROS
  program, gamepad.
- **Control lease**: the right to drive, held by one client at a time. It ends by itself if not renewed.
- **Arm / disarm**: allow / refuse motion. Disarmed does not mean limp: the servos still hold.
- **Limp**: servos without holding force. A standing robot then drops.
- **Stop**, **Lie down**, **Go limp**: the three stopping actions, defined in section 4.2.
- **Scenario**: one concrete, measurable test of a quality.

Contents: 1 the owner's requirements; 2 users; 3 external systems and trust; 4 functions; 5 quality
scenarios; 6 constraints; 7 timing of the servo link; 8 likely changes; 9 non-goals; 10 conflicts, open
points and trials; 11 sources.

---

## 1. The owner's requirements (fixed)

One per line, so that each can be traced. The last column names the scenarios
that test it.

| # | Requirement | Tested by |
|---|---|---|
| O1 | GPU support, ROS 2 and Python are musts | Q18, Q19, Q21, Q22 |
| O2 | The maker's programs, phone app and APIs are not needed and must not shape the design. ROS 2 and Python APIs may be new | section 9 |
| O3 | Moving from the Nano to an Orin, a Raspberry Pi or another board must not require rewriting software | Q14 |
| O4 | The same holds for every layer: operating system, Python, ROS 2, controller interfaces and so on | Q15 to Q18 |
| O5 | GPU use is custom compute code (image features, possibly graph search), with a CPU version as well | Q19 |
| O6 | Servo safety: joint limits, temperature and battery watch, stop when the connection drops | Q1 to Q10 |
| O7 | No client may bypass servo safety | Q2, Q3 |
| O8 | Strong security: SSH by key, nothing else open by default, no default passwords | Q29 to Q31 |
| O9 | Proper configuration parameters: web password, SSH set-up, network, limits | Q32, Q33 |
| O10 | A web interface for browsers on a computer: login, live sensors, driving, stop | Q1, Q11, Q12, Q25 |
| O11 | A small MCP server for AI assistants (MCP: a standard way for an assistant to call tools) | Q12, Q13 |
| O12 | Who is in control must be clear | Q11 to Q13 |
| O13 | A simulated control board and a simulated robot, so most work needs neither robot nor battery | Q26, Q27 |
| O14 | Maintainable by one or two people | Q34 to Q36 |
| O15 | Properly documented | Q26, Q35, Q36 |
| O16 | A new, open source, general-purpose stack for small robots, in its own public repository, usable by anyone | Q15, Q26 |

**What O6 can and cannot mean.** "Stop when the connection drops" covers two connections.

- *Client to robot*: can be fully met (Q1).
- *Computer to control board*: **cannot be met by software on the computer.** By the maker's published
  firmware the board watches no time limit, and the servos keep their last target under power [H1]. This
  was read, not provoked, and the board probably runs another version. The nearest achievable promise is
  Q6 and Q7. The rest is an open safety risk that belongs in the safety page.

---

## 2. Users

All PROPOSED except where section 1 names them.

| User | Wants | Knows | Trusted with |
|---|---|---|---|
| Owner | Install, set up, see, drive, stop, update, recover, from any of several computers | Linux, SSH; not necessarily ROS | Everything the page offers and everything on the computer. Not: loosening limits beyond the robot file |
| Python programmer | Move the robot and read sensors in ten lines | Python; not ROS | Motion within limits, while holding the lease; may not take it from another, clear a stop or turn off the motors |
| ROS programmer | Standard topics; RViz, Nav2, MoveIt from another computer | ROS 2 | Motion within limits, while holding the lease; may not take it from another, clear a stop or turn off the motors |
| AI assistant | A few clear tools with honest answers | Only what the tool texts say | Less than a program: may stop, may not clear a stop, change limits or give itself control |
| Contributor without a robot | Build, test and try everything on a laptop | Programming | Nothing on any robot |
| Bystander (person, child, pet) | Not to be hurt or surprised | Nothing, and never logs in | -- |
| Maintainer (one or two people, often the owner) | Small, regular work; safe changes | The whole system, but forgets it between visits | Releases |

The bystander is no user, but is the reason for the stopping rules and for a sound before unattended motion.

---

## 3. External systems and trust

```mermaid
flowchart LR
  person["Owner's computers"] -- "web page" --> R
  assistant["AI assistant and its host program"] -- "MCP" --> R
  py["Python program"] --> R
  rospc["Computer with ROS tools"] -- "ROS 2, on purpose only" --> R
  admin["Owner"] -- "SSH with key" --> R
  R["Robot software on the computer"]
  R -- "USB serial, 1 Mbit/s" --> board["Control board: 24 servos, IMU,<br/>battery, buttons, buzzer, display, gamepad"]
  lidar["Lidar, serial, sends only"] --> R
  cam["Depth camera, USB, closed library"] --> R
  mic["Microphones, optional"] -.-> R
  src["Package and image sources"] -- "updates, when the owner asks" --> R
```

| Outside system | Facts that bind us | Trust |
|---|---|---|
| Control board | 1 Mbit/s, 8N1; RTS and DTR must be off when the port is opened, or the board may stop. Never confirms a move. Sends reports unasked. Two readers of one port take bytes from each other [H1] | Trusted, but can fall silent |
| Servos | Speak only when asked. Store limits themselves: 85 C (IDs 1 to 20), 70 C (21 to 24), 4.5 to 14.0 V, all measured [H3] | Trusted; let go by themselves when too hot |
| Lidar | 230400 bit/s, sends without pause, takes no commands; about 5000 points and 10 turns a second; blind from 120 to 240 degrees, behind the robot [H4] | Data may be missing |
| Depth camera | Closed library; publishing rights unclear. Contains its own copies of USB, JPEG and thread libraries, so it needs a process of its own | Not trusted to stay alive |
| Gamepad | Arrives through the control board's port, about 20 reports a second [H1] | A client like any other; needs the lease |
| Browser | On a plain `http://` page several functions are missing, and hidden tabs slow their timers | Untrusted; a page can never be the only thing that stops the robot |
| AI assistant | Calls tools on its own judgment | Untrusted input, least power |
| Local network | Other people's devices are on it | Untrusted |
| Program running on the robot itself | Can join the ROS graph and publish on any topic | Untrusted for safety. An administrator (root) can defeat any rule; that is out of scope |

---

## 4. Functions

"Must" = first release. "Later" = the design leaves room, nothing is built.

### 4.1 Function list

| # | The software ... | Source | When |
|---|---|---|---|
| F1 | walks forward, sideways and turns, from one velocity command in m/s and rad/s | OWNER (driving) | Must |
| F2 | stands up, lies down, holds, and sets body height and tilt | PROPOSED | Must |
| F3 | moves the arm and gripper to joint targets, and follows a timed joint path | PROPOSED | Must |
| F4 | checks every joint target against position, speed and step-size limits, whoever sent it | OWNER | Must |
| F5 | watches temperature, voltage and position error of every servo and acts before a servo lets go | OWNER | Must |
| F6 | watches the battery and acts before it is damaged or fails | OWNER | Must |
| F7 | offers Stop, Lie down and Go limp to people, programs and itself (4.2) | OWNER (stop); three kinds PROPOSED | Must |
| F8 | gives driving to one client at a time, and tells everyone who holds it and why the robot last stopped | OWNER | Must |
| F9 | publishes lidar scans, IMU, battery, joint states, camera pictures and health as standard ROS 2 messages | OWNER (ROS 2) | Must |
| F10 | keeps commanded value, measured value and age of the measurement apart | PROPOSED | Must |
| F11 | reports body motion (odometry) with an honest uncertainty, and never calls a commanded motion a measured one | PROPOSED | Must |
| F12 | runs custom compute on camera pictures on GPU or CPU through one call | OWNER | Must |
| F13 | serves a web interface with login, live sensors, driving and stop | OWNER | Must |
| F14 | serves a small set of MCP tools: read state, take a picture, take and give back control, move for a limited time, stop | OWNER; the list is PROPOSED | Must |
| F15 | offers a Python library for programs on or off the robot that need no ROS | OWNER (Python); "no ROS" PROPOSED | Must |
| F16 | runs completely against a simulated control board, and against a simulated robot with sensors | OWNER | Must |
| F17 | reads settings from files, checks them before use and says which file set each value | OWNER | Must |
| F18 | stores and restores per-robot calibration (joint ranges, servo offsets, IMU rest values) | PROPOSED | Must |
| F19 | checks itself at every start and on request from the page: each device, setting, port and version, pass or fail | PROPOSED | Must |
| F20 | uses buzzer, display and buttons: sound before unattended motion, network address, a button for Stop | PROPOSED | Must |
| F21 | records small data streams all the time in a ring, and camera pictures only on request | PROPOSED | Must |
| F21a | keeps pictures and videos on the robot, with a way to look at, download and delete them on the page; a video lasts a chosen time or until it is ended | OWNER | Must |
| F22 | updates, returns to the version before, and shuts down in good order, lying down first | PROPOSED | Must |
| F23 | publishes microphone sound when microphones are fitted | OWNER (optional device) | Later |
| F24 | works with Nav2 and MoveIt 2 through their standard messages, without installing them | PROPOSED | Must (messages), Later (tested set-up) |
| F25 | runs graph search on the GPU | OWNER ("possibly") | Later |

### 4.2 The three stopping actions (PROPOSED)

| | Stop | Lie down | Go limp |
|---|---|---|---|
| Robot does | Body and arm stop. Feet in the air go down on the spot. Then all hold | Lowers the belly to the floor, rests the arm, then lets the servos go | Lets all servos go at once. **It drops** |
| Who | Anyone, always, without lease or confirmation | The lease holder; the robot itself | A person, as a second, separate step |
| After it | Latched: motion needs a deliberate new start by a person | Disarmed | Disarmed |

Why Stop is not "go limp": cutting power makes the robot fall, so it is itself a hazard. Why holding is not
the end either: servos warm while only standing (64 to 67 C seen on another robot of this model [H3]). None
of these is an emergency stop in the sense of a safety standard, and none may be called one.

---

## 5. Quality scenarios

Grades: importance, then technical risk (H high, M medium, L low). "Proof" says where it can be tested:
**sim** (automatic, no robot), **computer** (on the target computer, no servo motion), **robot** (by hand,
robot on a stand first). Numbers are PROPOSED unless marked. "Owner" in the first column marks scenarios
that test an owner's requirement.

### 5.1 Safety

| # | Stimulus | Environment | Response | Measure | Grade | Proof |
|---|---|---|---|---|---|---|
| Q1 Owner | The driving client dies, its tab is hidden, or the network drops | Walking at full allowed speed | The command expires; the robot performs Stop; the lease ends, for a page 3 s after its last message, because short gaps of a home Wi-Fi took control away (owner, 2026-12-31). A returning client moves nothing without a new press or command | Stop begins at most 0.5 s after the last valid command; body at rest 0.15 s later; all feet down at 1.0 s. 0 joint targets caused by a command older than 0.5 s. No motion on reconnection in 100 of 100 trials. If nobody returns: lie down after 60 s | H,H | sim, robot |
| Q2 Owner | A client asks for a joint position, speed or jump outside the limits | Any | Limited or refused at the last step before the serial port; the client is told which | 0 packets outside the limits at the simulated board in 1,000,000 random commands, sent through every public entry | H,M | sim |
| Q3 Owner | A program on the robot publishes straight to a low-level ROS topic, or tries to open the serial port | Walking, another client holds the lease | Limits, stop state and lease still hold; opening the port fails | Same measure as Q2; port refused to every account but one | H,H | sim, computer |
| Q4 Owner | A servo heats up | Standing or walking | Warn; then refuse new walking; then lie down before the servo lets go | Temperature of every servo known, never older than 5 s. Warn at 15 C, lie down at 5 C below that servo's stored limit (70 and 80 C for IDs 1 to 20, 55 and 65 C for 21 to 24) | H,H | sim, robot |
| Q5 Owner | Battery voltage falls | Walking, with short dips under load | Judged over 10 s, so that dips do not trigger it. Below 10.0 V no new walk; below 9.6 V lie down and lock | Lie-down is complete before 9.0 V. No reaction to a 2 s dip of 0.5 V. Values are settings of the power source | H,M | sim, robot |
| Q6 Owner | The servo owner crashes or hangs | Walking | Servos hold the last target, and each target is safe to hold. The program restarts, reads real positions and stays disarmed | No target asks for more than 100 ms of motion while walking. Restart to first temperature reading: 5 s. Largest joint movement caused by the restart: 3 counts (0.72 degrees) | H,H | sim, robot |
| Q7 Owner | The computer hangs, or its supply fails | Standing or walking | Hang: a hardware watchdog restarts it, then as Q6. No supply: the servos hold until heat or an empty battery frees them | Hang to servo watch running again: 120 s. **Failed supply: no measure is possible; documented risk** | H,H | computer, robot |
| Q8 | The control board stops answering, or its cable is pulled | Walking | Seen, shown, latched. The program never claims that the robot has stopped | Detected in 0.25 s. The state shown is "not known", never the last good one | H,M | sim, robot |
| Q9 | A joint does not follow: blocked, unplugged or dead | Walking or arm motion | Motion toward the obstacle ends; the joint is named | Error above 5 degrees for 1 s is reported within 2 s. A servo silent 3 times in a row is reported by joint name | H,M | sim, robot |
| Q10 | The board runs from USB alone and reports about 3.4 V (measured) and sends no IMU data | Servo supply off | Reported as "servo supply off", not as an empty battery. Arming refused, with the reason | Correct state within 3 s in 20 of 20 starts | M,L | sim, robot |

Why 0.5 s: a wireless control standard, says the time without a valid
signal "should not exceed 0,5 s", and ROS's own wheel controller uses 0.5 s. At 0.15 m/s, the
planned speed, the robot covers about 100 mm from the last command to rest (0.65 s, calculated).

### 5.2 Control: two clients and an assistant

| # | Stimulus | Environment | Response | Measure | Grade | Proof |
|---|---|---|---|---|---|---|
| Q11 Owner | The owner's second computer wants to drive | The first computer is driving | Refused, with the name of the computer in control. An express "take control" first stops the robot, then moves the lease; both are told | Commands of two clients never mixed in 10,000 interleaved commands. Every client shows the new holder within 1 s | H,M | sim |
| Q12 Owner | Anyone presses Stop | Another client holds the lease; robot walking | Stop, without lease; latched | From arrival at the robot to body at rest: 150 ms. Works while the holder keeps sending. Section 7.5 has the arithmetic | H,M | sim, robot |
| Q13 Owner | The assistant asks to walk | The owner has not allowed it; or has, and then takes control back | Refused with a reason it can act on. With a grant: motion limited in time, sound first, then motion. The owner can take over at any time | 0 motions without a grant. One call moves for at most 10 s. The assistant cannot clear a stop, change a limit or grant itself control, tested tool by tool | H,M | sim |

### 5.3 Exchanging a layer

These are change scenarios: the measure is the list of files that change.

| # | Stimulus | Environment | Response | Measure | Grade | Proof |
|---|---|---|---|---|---|---|
| Q14 Owner | Somebody moves the robot from the Nano to an Orin or a Raspberry Pi | Released version | New board folder (system image, device names, compute choice, budgets). Same tests pass | 0 changed files in walking, safety, web, MCP and Python client. Two working days for a person who knows the project, after the board's own system runs | H,H | computer, robot |
| Q15 Owner | Somebody adds another robot: other legs, or wheels | Same control board, or another | New robot description, settings and, if needed, motion library and board driver | 0 changed files in safety rules, web server, MCP and Python client. The pages show the new joints from the description | M,M | sim |
| Q16 Owner | The control board or the servo family is replaced | Same robot body | New driver for one narrow interface, and servo data | Changes only in that driver and the robot file. The shared driver test set passes | M,M | sim, robot |
| Q17 Owner | A new Ubuntu or Python version | Between releases | New base image; the test list gains a line | 0 changed files in core libraries. Python 3.12 to 3.14 tested from the start | M,M | sim |
| Q18 Owner | A new ROS 2 release, or another ROS transport | Between releases | Only ROS nodes, launch files and the message conversion change. Transport: settings only | 0 changed files in core libraries, web interface or Python client. All tests pass with two transports | M,M | sim |
| Q19 Owner | No GPU, no CUDA, or the GPU part fails while running | Any board | The same call runs on the CPU and says so | Same results within a stated tolerance on a fixed set of recorded pictures. One failed call at most, no crash. The program starts without any CUDA file present | H,M | sim, computer |

### 5.4 Faults, load and memory

| # | Stimulus | Environment | Response | Measure | Grade | Proof |
|---|---|---|---|---|---|---|
| Q20 | Camera, lidar, web or MCP program is killed | Walking under a person's control | That part restarts alone. If the web server died, Q1 applies. If walking depends on the lost sensor, Stop | Back within 10 s; the camera within 30 s. The control loop misses no more deadlines than in Q21 | H,M | sim, computer |
| Q21 Owner | Everything runs at once: walking, lidar, camera with one viewer, compute on the GPU, web page, recording | Nano 4 GB, 30 minutes, warm | The servo loop keeps its period | At 30 rounds a second: 99.9 percent of rounds start within 5 ms of plan, none later than 33 ms | H,H | computer, robot |
| Q22 Owner | The same load | Nano 4 GB | The budgets of 5.5 hold; an oversized program is ended by the system before the servo owner suffers | At least 1.5 GiB available. Forced memory exhaustion never ends the servo owner, 20 of 20 trials | H,H | computer |
| Q23 | Nobody watches the camera | Robot idle | No conversion or sending of pictures | Camera program below 5 percent of one core without a subscriber, or the camera is stopped | M,M | computer |
| Q24 | One slow viewer on weak Wi-Fi | Two viewers | The slow one loses pictures; the others and the control loop notice nothing | Picture rate of the good viewer falls by less than 10 percent. No queue older than 0.5 s | M,M | computer |
| Q25 Owner | A person drives from the page with mouse or keys | Same network, 5 ms of network delay | Feels immediate; old data never looks live | Press to first command at the serial port: 100 ms at the 95th percentile. Camera to screen: 300 ms. A value older than 3 periods is marked, older than 10 periods is replaced by "no data" | M,M | computer, robot |

### 5.5 Resource budgets on the Nano (PROPOSED, none measured)

What is known: the Nano has 3963 MiB usable (measured). The maker's system with its programs running left
1379 MiB available (measured). The camera's driver alone used about 94 percent of one core as a long-run
average. Four cores are 400 percent.

| Part | Memory | Processor, all running | Note |
|---|---|---|---|
| Operating system and container engine | 600 MiB | 20 % | |
| Servo owner and walking | 150 MiB | 60 % | Highest priority; protected from memory shortage |
| Camera and compute | 700 MiB | 120 % | The camera needs a cheaper driver set-up first (6.2) |
| Lidar, diagnostics, recording, ROS transport | 200 MiB | 40 % | |
| Web server, one viewer with video | 200 MiB | 50 % | Hardware video encoder assumed on the Nano |
| MCP server | 80 MiB | 5 % | Only while used |
| **Sum** | **1930 MiB** | **295 %** | |
| Kept free for the owner's own programs | 1536 MiB | 100 % | |
| Reserve | 497 MiB | 5 % | Memory adds up to 3963 MiB |

Also: from power-on to "ready, disarmed" 90 s; text logs at most 500 MB; ring of recordings at most 4 GB;
the base system at most 12 GB, so that two versions fit on a 64 GB card.

If the measured sum is too high, give up first: recording, then video size, then lidar rate in the page.
Never: the servo loop, temperature watch, Stop.

### 5.6 Working without the robot, and adding to it

| # | Stimulus | Environment | Response | Measure | Grade | Proof |
|---|---|---|---|---|---|---|
| Q26 Owner | A newcomer follows the README | Ordinary Linux laptop, no robot, no ROS installed | Drives the simulated robot from the web page and from Python | 30 minutes including downloads at 50 Mbit/s; tried by one new person per major release | H,M | sim |
| Q27 Owner | A maintainer changes the safety or driver code | Automatic tests, no robot | The *real* driver and safety code run against a simulated board that speaks the real packets, with real wire timing, and can be told to fail | Injected faults covered: silent servo, damaged packet, lost packet, silent board, hot servo, low battery, blocked joint. Full test run: 15 minutes | H,M | sim |
| Q28 | A new sensor is added, for example microphones | Working system | A new driver with a standard message; a line in the robot file; optionally a panel in the page | 0 changed files in control, safety and existing sensors. With the sensor unplugged everything else still starts | M,L | sim |

### 5.7 Security

| # | Stimulus | Environment | Response | Measure | Grade | Proof |
|---|---|---|---|---|---|---|
| Q29 Owner | A stranger on the same network scans the robot | Fresh installation | Only SSH answers, and only with a key | Scan of all TCP and UDP ports: 1 open. No password login, no root login. Same result with every program running, except the web port and the answer to the robot's name once the owner has switched the page on | H,L | computer |
| Q30 Owner | Someone guesses web passwords, or a foreign web page in the owner's browser calls the robot | Web interface switched on | Attempts are slowed; foreign pages are refused | No default password exists: until the owner sets one, login is impossible. At most 10 attempts a minute per address. Every request that changes something fails without a login and with a foreign origin | H,M | sim |
| Q31 Owner | A copy of the image, a log file, a recording or the repository falls into other hands | -- | Nothing in it opens a robot | 0 passwords, keys or network names in image, logs, recordings and ROS parameters, checked in every build. Passwords filled in for the first start are erased from the card's setup file once applied. Keys are made at first start. The password is stored only as a slow, salted hash and never crosses the network readable | H,M | sim |

These follow the lines of the European standard for consumer devices, read in version 2.1.1 [W1]: passwords
unique or set by the user (5.1-1), guessing made impracticable (5.1-5), updates checked for origin (5.3-10),
access to device functions only after login (5.5-4), unused interfaces switched off (5.6-1). It is used as
a checklist; no conformance is claimed.

### 5.8 Settings, updates and upkeep

| # | Stimulus | Environment | Response | Measure | Grade | Proof |
|---|---|---|---|---|---|---|
| Q32 Owner | The owner makes a mistake in a settings file | Before a start, or during running | Refused with file, line, reason and allowed range; the last good settings stay in use, and the robot does not move until it is corrected. A bad network setting does not lock the owner out | 100 percent of unknown names, wrong types and values out of range refused. The previous network settings return after 2 minutes without confirmation | H,L | sim, computer |
| Q33 Owner | The owner tries to loosen a joint, temperature or speed limit beyond the robot file | Any way: file, page, ROS parameter | Refused. Tightening is allowed | 0 ways found by a test that tries each | H,L | sim |
| Q34 Owner | An update fails, or the new version does not come up healthy | Robot lying down or on a stand; an update while standing is refused | Returns to the version before by itself, with settings and calibration kept | Back within 5 minutes without internet, 10 of 10 forced failures, power cut included. Origin and checksum tested before use | H,M | computer |
| Q35 Owner | A maintainer returns after six months to make a release | Nobody to ask | Finds everything in the documents and one release command | Release in half a day, robot tests included. Routine upkeep at most 4 hours a month | H,M | by hand |
| Q36 Owner | A public interface changes: ROS message, web address, tool, setting name, Python function | Pull request | The build stops until contract file and change log are changed as well | Every kind of public interface compared with the last release automatically. A removed item was marked one release earlier | M,L | sim |
| Q37 | The robot fell or stopped, and somebody asks why | Afterward | The record names the reason, the client and the values | The last 10 minutes of commands, targets, temperatures, voltage, IMU and lease changes are kept; reason of the last stop shown in one sentence | M,L | sim, robot |

### 5.9 The ones that shape the design

High importance and high risk: **Q1, Q3, Q4, Q6, Q7, Q14, Q21, Q22**. They ask for

- one small program that owns the servo port and has the last word (Q3, Q6);
- a plan for the time on the servo wire (Q4, Q21; section 7);
- board facts in one place (Q14);
- strict limits for all comfort functions (Q21, Q22).

---

## 6. Constraints

### 6.1 Fixed by the hardware

| Constraint | Evidence | Consequence |
|---|---|---|
| No time limit in the control board: silent computer, servos hold on | Read in the maker's firmware file; not provoked [H1] | Q7 stays a risk. Cure outside this software: board firmware, a separate supervisor, or a switch |
| No move is ever confirmed | Read [H1][H2] | A position is known only by asking, and has an age |
| The board also has no watchdog for itself: after a crash it stays stopped until reset | Read [H5] | Q8; recovery by hand |
| The firmware version cannot be asked for, and the published file seems to differ from the board | Read; partly measured [H1] | Behavior must be tested, not assumed. Do not flash the published file |
| Servos of one message start one after another; "prepare, then start all" is not passed on by the board | Read [H2] | 15 ms between first and last leg servo |
| All 18 leg servos store the full range 0 to 1000 as their position limits | Measured [H3] | **The servos do not protect the legs from hitting anything. Software limits are the only ones today.** |
| Position step 0.24 degrees; dead band about 3 counts; 20 to 30 ms until a servo moves; real speed 3.0 to 3.6 rad/s. On our robot a servo stops 0 to 3 counts short, 1.6 on average | Read; measured by another team without load; measured 2026-12-30, feet in the air | Feedback through the servos is slow (a few hertz) |
| No current or load reading | Read [H2] | Blocking shows only as position error and heat |
| No hardware stop but the power switch, which drops the robot | Not found in the specification | State it on the first safety page |
| Lidar sees nothing behind | Measured [H4] | No walking backward on the strength of the lidar |
| Nano: 4 Cortex-A57 cores at 1.48 GHz, 3963 MiB shared with the GPU | Measured [H6] | 5.5 |

### 6.2 Fixed by software of others

| Constraint | Evidence | Consequence |
|---|---|---|
| CUDA 13 dropped the Nano's GPU generation; CUDA 12.9 accepts GCC up to 14, Ubuntu 26.04 brings GCC 15 | | GPU code is built apart, behind a plain C boundary; toolkit fixed per board |
| ROS 2 Lyrical: ready packages for Ubuntu 26.04 on arm64, source build only on 24.04; Python 3.12 to 3.14 | | An Orin on 24.04 needs a container, or a source build |
| Ubuntu 26.04 cannot be the host on kernel 4.9 (its systemd needs 5.4 or later) | | Fallback: small 24.04 host, 26.04 in a container |
| ROS settings DEADLINE and LIFESPAN do not exist under the Zenoh transport | | Safety timeouts are our own code, by a clock that never jumps |
| Zenoh's router and the usual web bridges listen on all network addresses unless told otherwise | | Q29 is tested with everything running |
| Changing a ROS message breaks programs built with the old one | | Standard messages; own types never edited after release |
| Camera library is closed. As shipped, the driver builds an 8,192,000-byte point message per picture set; at 13.5 sets a second that is 111 MB/s, against 17 MB/s for color and depth (calculated) | | Points off by default; camera replaceable; library fetched by the owner, not shipped |

### 6.3 Fixed by the project

- One or two maintainers (OWNER). So: few programs, few languages, maintained parts of others before own code.
- Public and open source (OWNER). So: no private names, no closed files, licenses recorded.
- The system must work on: Ubuntu 26.04 with a current long-term kernel; the 4.9 kernel fallback; an Orin on Ubuntu 24.04;
  a Pi without CUDA.
- PROPOSED: motion needs no internet. American English, plain ASCII in source text.

---

## 7. Timing of the servo link

This decides the control rate, the watch over temperatures and the speed of Stop.

### 7.1 Two lines, one slow

- **Computer to board**: 1,000,000 bit/s, 10 bits a byte: 0.010 ms a byte. A packet is its content plus 5 bytes.
- **Board to servos**: 115,200 bit/s, one shared wire, one direction at a time: 0.0868 ms a byte.

The board carries out one packet at a time and takes the next only when the wire is free (read [H1]). So the
servo wire is the limit; the computer's line is not.

| Order | Computer to board | On the servo wire | Known by |
|---|---|---|---|
| Move 1 servo | 12 bytes, 0.12 ms | 10 bytes, 0.87 ms; **1.0 ms** each on a robot | calculated; measured 2026-12-30 |
| Move 18 leg servos | 63 bytes, 0.63 ms | 180 bytes, **15.6 ms** | calculated |
| Move all 24 | 81 bytes, 0.81 ms | 240 bytes, **20.8 ms** | calculated |
| Read one position or voltage | 7 out, 10 back, 0.17 ms | 6 out, 8 back, 1.22 ms, plus the servo's delay | calculated |
| Read one temperature | 7 out, 9 back, 0.16 ms | 6 out, 7 back, 1.13 ms, plus the servo's delay | calculated |
| Read one position, all included | -- | **2.7 ms on average**; 17 servos 46 ms | measured by another team [H2] |
| The same on our robot | -- | **2.1 ms on average**, 90 percent 1.9 to 2.7 ms | measured 2026-12-30 |
| Read a silent servo | -- | up to 5 ms, then "no answer"; 4.9 ms on a robot | read [H1]; measured 2026-12-30 |
| Stop command to 18 or 24 servos | 25 or 31 bytes, 0.3 ms | 9.4 or 12.5 ms | calculated |

Unasked reports use little of the line: 114 IMU packets of 29 bytes, 20 gamepad packets of 12 and one battery
packet of 8 come to 3554 bytes a second, 3.6 percent. The lidar's own line is far fuller: about 420 packets of
47 bytes a second are 86 percent of its capacity (calculated), so its reader must never pause for long.

### 7.2 What rate is achievable

Free time = period - moves. Reads are counted at 2.7 ms. The last column keeps 10 percent of the period in
reserve. Everything calculated. With the times measured since then, 1.0 and 2.1 ms, 30 rounds a second leave 15.3 ms
while 18 servos move: 7 reads, 5 with reserve.

| Rounds a second | Period | 18 moves | Free | Reads that fit | Reads with reserve |
|---|---|---|---|---|---|
| 64 | 15.6 ms | 100 % | 0 | 0 | 0 |
| 50 | 20.0 ms | 78 % | 4.4 ms | 1 | 0 |
| 46 | 21.7 ms | 72 % | 6.1 ms | 2 | 1 |
| 40 | 25.0 ms | 63 % | 9.4 ms | 3 | 2 |
| **33** | 30.0 ms | 52 % | 14.4 ms | 5 | 4 |
| **30** | 33.3 ms | 47 % | 17.7 ms | 6 | 5 |
| 25 | 40.0 ms | 39 % | 24.4 ms | 9 | 7 |
| 20 | 50.0 ms | 31 % | 34.4 ms | 12 | 10 |

With all 24 servos moving, 48 rounds a second fill the wire. At 30 rounds, 12.5 ms are free: 4 reads, 3 with
reserve.

### 7.3 What this requires (PROPOSED)

1. **30 rounds a second while walking, as a setting, with 5 reads in each round.** Then every leg position is at
   most about 0.25 s old while it moves, and that of a resting joint about 0.6 s (measured on a robot and on the
   simulated one, see ARCHITECTURE.md, 8.1), if 4 of the 5 reads are positions; the fifth read visits all 24
   temperatures and all 24 voltages in turn, once every 1.6 s. That is well inside the 5 s of Q4.
2. While walking and moving the arm: 3 reads a round. All 24 positions (2 reads a round) are 0.4 s old at worst (calculated; the simulator shows more, see
   ARCHITECTURE.md, 8.1),
   temperatures and voltages 1.6 s. Still enough for Q4 and Q9.
3. Standing still sends few or no moves, so nearly the whole wire is free for reading.
4. The servos make the motion between targets themselves: each move carries a time. So the move time should
   equal the period, and 30 targets a second need not look jerky. Judgment; to be tried.
5. **Never have more than one round of moves waiting at the board.** Moves are not confirmed, so a program that
   sends too fast builds a queue it cannot see, and Stop waits at the end of it. The answer to a read proves
   that everything sent before it has been carried out, because the board works in order. So one read at the end
   of each round is also the brake. This follows from the firmware's one-at-a-time rule and is untested.
6. The sending of moves, the reads and the limits therefore belong to one planner. No other program may use
   the wire.

### 7.4 What it rules out

- A control loop at 100 or more rounds a second, and any controller that expects fresh positions of all joints
  each round. Reading 18 legs once takes about 49 ms; reading and moving them all, about 64 ms: 15 rounds a
  second (another team measured 62 ms with 17 servos).
- Quick reactions to foot contact through servo feedback.

### 7.5 How fast Stop can be

From arrival of Stop at the robot, worst case, 30 rounds a second:

| Step | Time |
|---|---|
| Wait for the next round | up to 33 ms |
| Moves already on the wire | up to 16 ms |
| The stopping targets, 18 servos | 16 ms |
| Servo starts to react | 20 to 30 ms |
| **Sum** | **about 95 ms** |

Hence 150 ms in Q12. Feet in the air then need up to about 0.4 s to come down. Sending Stop at once instead of
in the next round saves up to 33 ms.

### 7.6 To be measured, robot on a stand

- Time from request to answer, for one servo and for 24, directly and after a round of moves. Done, see 7.1.
- Shortest period at which no move is lost.
- Whether the read-as-brake rule holds.
- Whether one stop command to ID 254, "all servos", passes the board. The servo protocol allows it and the
  published firmware does not check the ID. It would take 0.5 ms instead of 12.5 ms.
- What the board and the servos do when the computer goes silent.

Until then "30 rounds a second" is a plan, not a promise.

---

## 8. Likely changes, most likely first

The ranking is judgment; the evidence is given. "Hidden by" names the *kind* of place that should hold the
change. A likely change needs one home; a boundary without a row here is not worth building.

| Rank | Change | How likely, and why | Hidden by |
|---|---|---|---|
| 1 | Gait, speeds, limits, thresholds | Certain, weekly at first. Nearly all numbers are untested | Settings, walking library |
| 2 | Security and bug fixes in packages of others | Certain, monthly | Image build, automatic tests |
| 3 | Kernel and base system of the Nano: a current long-term kernel natively, or 4.9 with container | Very likely within months; not decided, rests on trials | Board folder, image build |
| 4 | Another computer board | Very likely within two years. NVIDIA lists the Nano module until **January 2027** and the Orin Nano until January 2032 [W2]; the Nano also needs CUDA 12 or older, while CUDA has moved on | Board folder, compute library |
| 5 | Camera driver, then the camera itself | Likely. Closed library, high load, one maker | Camera program behind standard picture messages |
| 6 | A sensor is added (microphones first) | Likely; named by the owner as an option | A new driver program |
| 7 | Web and MCP: browser rules, sign-in, protocol versions | Likely. Two MCP versions came 13 months apart, 2025-06-18 and 2026-07-28 | Web server, MCP adapter |
| 8 | Compute functions: new ones, faster ones | Likely; purpose of the GPU requirement | Compute library |
| 9 | ROS 2 release | Likely once in five years. A new release appears each year; Lyrical is supported to May 2031 [W3] | Thin ROS nodes, message conversion |
| 10 | Python and Ubuntu release | Follows rank 9. Python 3.14 ends in October 2030 [W4], *before* Lyrical; Ubuntu 26.04 standard support ends in May 2031 [W5] | Image build |
| 11 | A second kind of robot | Even odds. It is the aim of a general stack, but none is named | Robot description, motion library |
| 12 | ROS transport | Even odds; needed when tools on a laptop should connect easily | Settings |
| 13 | Control board: other firmware (perhaps with a time limit), or another board | Even odds. New firmware is the real cure for Q7 | Board driver |
| 14 | Power source: other battery, mains supply | Even odds. Changes thresholds, not code | Settings |
| 15 | Servos of another family | Unlikely alone; comes with ranks 11 and 13 | Board driver, robot file |
| 16 | GPU of another maker | Unlikely; none of the boards named has one that is wanted | Compute library |
| 17 | Something other than ROS 2 | Very unlikely; ROS 2 is a must | Nothing. Do not build for it |

What the ranking says: ranks 1 to 5 deserve most of the care. Two of them, 3 and 4, concern the ground under the
software, and they may arrive before the first release.

---

## 9. Non-goals

**Decided by the owner:** compatibility with the maker's programs, phone app or APIs; neural networks run from
Python; a page for phones or tablets; a command line tool.

**PROPOSED:**

| Not a goal | Why | Reconsider when |
|---|---|---|
| Certified safety, or a button called emergency stop | Software on this computer cannot give it | Hardware is added |
| Protecting the robot when the computer loses power | Impossible from here (Q7) | Board firmware or a supervisor exists |
| Protection against an administrator or against someone holding the robot | They can replace any part | -- |
| Hard real time (every deadline proven) | The servo wire is slower than ordinary scheduling; Q21 is enough | A robot needs torque control |
| Balance control, stairs, rough ground, contact sensing | Slow feedback; the signal is about twice the noise | Tests on the robot show more |
| Own abstraction over ROS, over GPUs or over many control boards | No likely change needs it (rank 17) | A second real case exists |
| Fleets, cloud service, use over the internet | One robot, one owner. A private network tunnel serves for distance | Someone runs several |
| Navigation and arm planning in the base installation | Large; their messages are enough (F24) | Asked for |
| Behavior engine, app store, plug-in system for the page | No second user of it | A second plug-in exists |
| Speech and language programs on the robot | Not asked for | Asked for |
| Rewriting the control board's firmware in this project | Other skills, other risks. Named as the cure for Q7 | The owner decides |
| An open driver for the camera | Its own project | The closed one fails on a chosen system |
| 32-bit boards, or less than 4 GB of memory | Budgets do not fit | -- |

---

## 10. Conflicts, open points and trials

### 10.1 Conflicts, and what was chosen

| Point | Positions | Used here |
|---|---|---|
| What Stop does with feet in the air | All joints stop where they are; or never freeze on three legs, put the feet down | Body and arm stop; lifted feet go straight down. A few tenths of a second more motion for six feet on the floor. Must be tried on the robot |
| When lost control must have stopped the robot | All motion ended at 0.5 s; or the stop *begins* there | Begins at 0.5 s, feet down at 1.0 s. If 0.5 s must be the end, the timeout becomes about 0.1 s and weak Wi-Fi will stop the robot often |
| Hold still after a restart, or lie down? | "Never move by itself after a fault" against "servos overheat while holding" | Hold first. The ordinary rules for heat, battery and an absent driver may then lie it down, after a sound |
| "Nothing else open by default" and a web interface | They exclude each other on a fresh system | One locked page is open: it takes the first password, with the code on the robot's display, and nothing else |
| Strong security and a robot without internet | On plain HTTP a password can be read on the network; a self-made certificate brings a browser warning | Q31 stands: no readable password. HTTPS with a certificate the robot makes; the owner installs it once per computer, or compares its fingerprint |
| Reading everything and walking fast | One slow wire | 30 rounds a second (section 7) |

### 10.2 Trials that can change these requirements

| Trial | Needs | Decides |
|---|---|---|
| Servo wire measurements of 7.6 | Robot on a stand | Control rate, Q4, Q6, Q9, Q12 |
| A long-term kernel (7.3 or 6.18) with working GPU, CUDA 12.9 and GCC 14; the same in a container | Nano | Rank 3, Q14, Q19 |
| Memory and processor time of ROS 2 with nothing to do, with two transports | Nano | Budgets of 5.5 |
| Camera load by thread, with points off and optimized build; library on Ubuntu 26.04 | Nano, camera | Budgets, Q23 |
| Does the hardware watchdog exist and work under each kernel? The power chip contains one | Nano | Q7 |
| Stop at each phase of a step | Robot, soft floor | The first conflict above |
| Real joint ranges, against body and other legs | Robot on a stand | Q2: without them the limit values are guesses |

### 10.3 Points for the owner

No work waits for them; the reading in use is given.

1. **The gap of Q7.** Shall a dead computer stay an accepted, documented risk, or will hardware or firmware close
   it later? In use: accepted for the first release, with a hardware watchdog for hangs.
2. **Narrower limits stored in the leg servos.** They would be a second barrier that works without the computer.
   But they stay in the servo, and wrong ones stop a leg short. In use: not written; software limits only.

---

## 11. Sources

**Hardware specification** ([rospider-specs](https://github.com/apowers313/rospider-specs); hardware facts only):

- H1: `api/control-board-serial-protocol.md` (all), `api/control-board-reports.md` (most).
- H2: `api/servo-bus-protocol.md` (all). H3: `hardware/servos.md` (letting go, limits, servo map).
- H4: `api/lidar-serial-protocol.md` (timing), lidar entries in `AGENTS.md`.
- H5: `software/control-board-firmware.md` (one row, by search).
- H6: `hardware/specifications.md` (all), `hardware/computer.md` (memory, cooling), `hardware/power.md`
  (voltages), and the memory reading of 2026-12-29.

**Web pages opened on 2026-12-29:**

- W1: ETSI EN 303 645 V2.1.1, https://www.etsi.org/deliver/etsi_en/303600_303699/303645/02.01.01_60/en_303645v020101p.pdf
  - the provisions of sections 5.1 to 5.6 searched and read, not the whole text. Newer versions exist
  (V3.1.3, seen only in a search result).
- W2: NVIDIA Jetson lifecycle, https://developer.nvidia.com/embedded/lifecycle - rows for Nano and Orin Nano. Also
  https://forums.developer.nvidia.com/t/jetson-nano-developer-kit-eol/276729 - read through an automatic extract.
- W3: ROS 2 releases, https://github.com/ros2/ros2_documentation/blob/rolling/source/Releases.rst - automatic extract.
- W4: Python versions, https://devguide.python.org/versions/ - automatic extract; dates are "scheduled".
- W5: Ubuntu release cycle, https://ubuntu.com/about/release-cycle - automatic extract.
- For Q7: systemd's `RuntimeWatchdogSec=`,
  https://github.com/systemd/systemd/blob/main/man/systemd-system.conf.xml - automatic extract. It restarts a hung
  computer, is off by default and needs a hardware watchdog.

**Calculated here:** all of section 7, the data rates and the travel distances, from the byte counts in H1, H2 and H4
at 10 bits a byte.
