# Architecture of hexodus

Status: the first release is built and tested in the simulator; no release has been published. What is measured on a robot is marked so. One robot has walked on the floor with it, for a few minutes. To use the software, begin with the [documentation](docs/README.md); this document is about its inside.

This document tells a capable engineer how the software is cut into parts, what passes between them, and why. hexodus is an
open source, general-purpose stack for small robots. Its first robot is the ROSpider; nothing outside that robot's own folders assumes it.

**How to read it.** Sections 1 to 6 give the picture in half an hour. Sections 7 to 12 are the interfaces, for looking up.
Sections 13 to 22 cover running, testing and building it. Reasons and rejected alternatives are in short decision
records in [`docs/decisions/`](docs/decisions/), linked where they matter. Scenario numbers such as Q12 are those of
[`docs/requirements.md`](docs/requirements.md); section 19 states each one in words.

**How a fact is known.** *Measured*: on this robot model. *Read*: in a specification, manual or source text. *Calculated*:
from such facts. *Judgment*: the opinion of this document. Numbers without a mark are starting values, to be corrected by
measurement.

Contents: 1 goals; 2 words; 3 the design in brief; 4 context; 5 layers; 6 components; 7 programs and deployment; 8 data flow;
9 sequences; 10 control and safety; 11 inner interfaces; 12 public interfaces; 13 settings and secrets; 14 security;
15 updates and versions; 16 repository; 17 tests; 18 documentation; 19 scenarios; 20 risks and trials; 21 build order;
22 open questions; 23 sources.

---

## 1. Goals in brief

**What the software does.** It lets one owner, and the owner's programs, drive a small robot, see what it senses, and stop it. There is one password
and no user accounts; the owner may use several computers at once. The owner's page runs in a browser on a computer. There is no
page for phones or tablets and no command line tool. The first robot
is the Hiwonder ROSpider: 18 leg servos, a 6-servo arm with gripper and depth camera, a 2-D lidar (a turning distance
sensor), an IMU (motion sensor), a battery, buttons, a small display and a buzzer. Servos, IMU and battery sit behind a control board that is
reached over USB serial. The first computer is a Jetson Nano with 4 GB of memory.

**What shapes the design**, in this order:

1. **Safety of the servos.** Limits on joints, temperature and battery hold for every client. A dropped connection stops the robot.
2. **Every layer can be exchanged**: computer board, operating system, Python, ROS 2, control board, robot body.
3. **GPU computing, ROS 2 and Python** are musts. GPU use means custom computing on pictures, always with a CPU version.
4. **Security**: SSH by key, nothing else open by default, no default passwords.
5. **One or two people can maintain it.** This rules out much that would be right for a company.
6. **Most work needs no robot**: there is a simulated control board and a simulated robot.

**What it does not do.** It is not a certified safety system and has no emergency stop. It cannot protect the robot when the computer
loses power. It does not balance the robot, navigate, or run neural networks. It is not compatible with the maker's programs.

---

## 2. Words used

| Word | Meaning |
|---|---|
| **Servo** | A motor with its own position control. It is told a target and drives there by itself |
| **Control board** | The microcontroller board between computer and servos |
| **Servo wire** | The one shared line from control board to all servos. It carries one message at a time and is the slowest part of the system |
| **Limp** | A servo without holding force. A standing robot then drops. "Turn off motors" makes all servos limp |
| **Client** | Anything that asks the robot for something: a page on one of the owner's computers, Python program, ROS program, assistant |
| **Lease** | The right to drive, held by one client at a time. It ends by itself when not renewed |
| **Arm, disarm** | Allow, refuse motion. Disarmed is not limp: the servos may still hold |
| **Wish** | What a client asks of the whole robot, for example "0.1 m/s forward, gripper closed". Not yet checked |
| **Round** | One turn of the servo loop, 33.3 ms on the ROSpider. Rounds are numbered |
| **Plan** | What the walking program delivers each round: the next joint targets **and** a safe ending |
| **Ending** | The last part of a plan: 2 to 5 way points that bring the body to rest with all feet on the floor |
| **Pose list** | A stored list of joint positions, for standing up and lying down |
| **Release** | One version of the software, delivered as one read-only file |
| **Assistant** | An AI program that calls tools through MCP, a standard for that purpose |
| **ROS 2, topic, service, action** | The common robot software framework; its named data streams, its request and answer pairs, and its long-running requests |
| **Unix socket** | A connection between two programs on one computer, reached through a file. The file's permissions decide who may connect |
| **systemd** | The Linux program that starts, watches and restarts other programs |

---

## 3. The design in brief

**One small program has the last word.** The `guard` alone may open the control board's port. It holds the limits, the lease, the stop
state and the watch over heat and battery. It is C++, one thread, with no ROS and no network (languages: record [0008](docs/decisions/0008-languages.md)).

**Walking lives beside it, not in it.** The `motion` program is Python and will change weekly. It turns "forward, 0.1 m/s" into joint
targets. If it crashes or hangs, the guard notices the missing plan within one round.

**Every plan ends safely.** Because each plan carries its own ending, the guard can bring lifted feet to the floor when walking code,
client or network fails, without the walking program.

**ROS 2 is a complete interface, not the foundation.** One program, `ros-bridge`, turns the robot into ordinary ROS 2 topics, services
and actions. A new ROS release changes that program and nothing else.

**Pages, the assistant and programs on another computer come in through one web interface.** ROS programs use the bridge, and a Python program on
the robot opens the guard's socket itself. All ways lead to the guard, and there is no other way to the servos. Our Python programs and those of the owner share one library for it, `hexodus` (record [0029](docs/decisions/0029-one-library-in-the-middle.md)).

**The same release runs on every computer.** It is one read-only file holding Ubuntu 26.04, ROS 2 Lyrical, Python 3.14 and our
programs. The host system starts it. Everything a computer board differs in stands in that board's folder.

### Eight rules that everything else follows

1. **One door.** No client reaches a servo except through the guard.
2. **Silence stops.** A wish is valid for half a second, measured so that a delayed wish counts as old.
3. **Every plan ends at rest.** The guard checks that to the end before the first target is sent. That all feet are then on the floor is the duty of the gait; it is tested, not checked by the guard.
4. **Every target is safe to hold.** While walking, no target asks for more than 100 ms of motion, because the servos keep it if the computer dies.
5. **Nothing resumes by itself.** After a stop, restart or reconnection the robot does not continue. It may finish a step or lie down to protect itself, and sounds first.
6. **Heat and battery outrank waiting.** From every state in which servos hold, the robot can lie down without the walking program.
7. **A sender never waits for a receiver.** Live data has no queue; the newest value replaces the older one.
8. **What is not measured is called "not known"** or "commanded", never presented as measured.

---

## 4. Context

```mermaid
flowchart LR
  owner["Owner<br/>browser and SSH on a computer"]
  pyuser["Python program<br/>on or off the robot"]
  ai["AI assistant<br/>on the owner's computer"]
  rosuser["ROS 2 programs<br/>RViz, Nav2, MoveIt"]
  subgraph robot["Robot"]
    sw["Robot software<br/>on the computer"]
    board["Control board<br/>24 servos, IMU, battery,<br/>buttons, buzzer, display"]
    lidar["Lidar"]
    cam["Depth camera"]
    mic["Microphones, optional"]
  end
  rel["Release page of the project"]
  owner -- "page over HTTPS;<br/>files and system over SSH" --> sw
  pyuser -- "same web interface" --> sw
  ai -- "MCP over SSH" --> sw
  rosuser -- "ROS 2, on the robot or<br/>through an SSH tunnel" --> sw
  rel -- "signed release,<br/>when the owner asks on the page" --> sw
  sw <== "serial packets, 1 Mbit/s" ==> board
  lidar -- "serial, sends only" --> sw
  cam -- "USB, closed library" --> sw
  mic -.-> sw
```

| Outside party | Trusted with |
|---|---|
| Control board and servos | Trusted to do what they are told; may fall silent at any time |
| Camera library (closed) | Nothing. It runs apart, without network, and may crash |
| Browser, network, other devices on it | Nothing. A page is never the only thing that stops the robot |
| Python and ROS programs | Motion within the limits, while holding the lease |
| Assistant | Reading and stopping; motion only while the owner allows it |
| Owner over SSH | Everything on the computer. A person with administrator rights can defeat any rule; this is out of scope |

---

## 5. Layers and the dependency rule

```mermaid
flowchart TB
  L6["6 Owner and programs<br/>page, Python programs, ROS programs, assistant"]
  L5["5 Doors<br/>web, ros-bridge, mcp"]
  L4["4 Motion and sensors<br/>motion, camera, lidar, compute library, recorder"]
  L3["3 Guard<br/>lease, limits, stop state, health"]
  L2["2 Device drivers<br/>board driver, inside the guard"]
  L1["1 Release and host<br/>systemd, board folder, kernel, GPU driver"]
  L0["0 Hardware, or its simulation"]
  L6 --> L5 --> L4
  L5 --> L3
  L4 --> L3 --> L2 --> L1 --> L0
  desc["Descriptions, data only<br/>robot file, board file, settings"]
  desc -.-> L5
  desc -.-> L4
  desc -.-> L3
  desc -.-> L2
```

**The rule: an arrow in this picture is the only direction in which code may know about other code.** The guard does not know that
walking, ROS or the web exist; it knows sockets and joints. Knowledge of one *kind* of thing has one home:

| Knowledge of | May appear only in |
|---|---|
| ROS 2 types and libraries | `ros/` |
| The control board's packets, servo numbers, counts | `guard/drivers/rospider_board/`, its simulation, and the robot file; `guard/core/core.cpp`, which holds the time between two motion samples of this board, to notice a short loss of servo power |
| Legs, gaits, feet | `motion/`; `guard/core/way_down.cpp`, which works out from the `leg` entries of the robot file how the feet step before a lie-down (10.3, rule 11) |
| The GPU, CUDA | `compute/cuda/`; the files in which the kernel tells its load: `meters.py` |
| The closed camera library | `camera/sources/aurora930/` |
| Names of computer boards | `boards/` |
| Browsers, the password | `web/` |

**Our programs know the Python library, and it knows none of them.** What both need stands once, in `client/src/hexodus`: the messages of the safety program, of `live` and of the sensors, the table of codes, the connection to the safety program, the lines over local sockets, the reader's end of a sensor socket, and the clock.

A test reads all imports and includes and fails when one breaks this table or this rule. Without such a test the rule would not last (judgment).

**There is deliberately no layer that wraps ROS, no general GPU layer and no general driver framework.** Each would protect against a
change nobody expects, and would cost upkeep every month. Each boundary that does exist answers a named change:

| Boundary | Change it protects against | How likely |
|---|---|---|
| Guard and motion | Gait, speeds and leg geometry | certain, weekly |
| Release and host | Kernel of the Nano; another computer board | very likely within two years |
| Camera program | Another camera driver or camera | likely |
| Compute library | Another CUDA version, or none | likely |
| ROS bridge | New ROS release, other transport | once in five years; transport even odds |
| Web interface | Browser, sign-in and MCP versions | likely |
| Board driver | Other board firmware or control board | even odds |
| Robot file | Another robot | even odds, and the aim of the project |

---

## 6. Components

```mermaid
flowchart TB
  page["Page in the browser"] ==> web
  far["Python programs<br/>on another computer"] ==> web
  near["Python programs<br/>on the robot"] == "ros.sock" ==> guard
  mcp["mcp<br/>one per SSH session"] ==> web
  rosprog["ROS programs"] ==> bridge

  subgraph doors["Doors"]
    web["web<br/>sign-in, HTTP, live data"]
    bridge["ros-bridge<br/>all ROS 2 types"]
  end
  subgraph core["Core: no ROS, no network"]
    guard["guard<br/>lease, limits, states,<br/>health, wire"]
    motion["motion<br/>gait, posture, arm"]
  end
  subgraph sensors["Sensors"]
    camera["camera<br/>pictures, features"]
    compute["compute library<br/>CPU or CUDA"]
    lidar["lidar<br/>scans"]
    rec["recorder"]
  end
  web == "web.sock" ==> guard
  bridge == "ros.sock" ==> guard
  guard == "motion.sock: wish, joints" ==> motion
  motion == "motion.sock: plan" ==> guard
  guard <== "serial packets" ==> board["Control board,<br/>real or simulated"]
  camera --- compute
  camera -- "camera.sock" --> web
  camera -- "camera.sock" --> bridge
  lidar -- "lidar.sock" --> web
  lidar -- "lidar.sock" --> bridge
  sensors -- "both sockets" --> near
  lidar --> rec
  guard -- "watch.sock" --> rec
  subgraph host["Host, as administrator"]
    setup["setup service<br/>at start"]
    update["update service<br/>on request"]
  end
  network["network service<br/>until set up, and on request"]
  card["Setup file on the card"] --> setup
  web -- "network.sock" --> network
  web -- "update.sock" --> update
  update -- "service.sock: lock" --> guard
```

Thick lines can lead to motion. Thin lines carry observations, or requests to the host services.

| Component | One responsibility | Hides | Depends on | Tested by |
|---|---|---|---|---|
| **guard** (C++20, program) | Decides which joint targets reach the servos, and when | Lease rules, limits, wire timing, packets | Linux, a JSON reader; nothing else | Real program against the simulated board, with faults; state table line by line; random input |
| **motion** (Python, program round a library) | Turns a wish into joint targets with a safe ending | Gait, leg geometry, arm and gripper | Robot file, numpy | Library without clock or socket: every plan in all directions, speeds and step phases must pass the guard's checks |
| **camera** (C++, program) | Delivers color, gray, depth and computed tables, only when asked | Closed library, its threads, GPU or CPU | Camera library or a recorded or simulated source; compute library | Recorded pictures; library missing; library killed |
| **compute library** (C interface, C++, CUDA) | Runs one named computation on one picture | CUDA version, memory handling, absence of a GPU | Nothing for the CPU part | CPU result against CUDA result on recorded pictures |
| **lidar** (Python, program) | Turns packets into scans | Serial protocol, angle direction | Serial port | Recorded bytes, damaged bytes |
| **ros-bridge** (Python, program) | Presents the robot as standard ROS 2 | ROS release, transport, message types | ROS 2, the sockets, `path.py` and `moving.py` of `hexodus`: paths, and one wish out of what several programs want | Started against a simulated robot |
| **web** (Python FastAPI, TypeScript page) | Lets the owner and programs in, shows live data, runs the system check | Sign-in, HTTP, browser rules | The sockets | Interface tests without a browser; a few tests in Chromium, Firefox and WebKit |
| **mcp** (Python, started on demand) | Offers a few honest tools | MCP version | `hexodus.aio` | Tool by tool, with and without permission |
| **hexodus** (Python library) | Makes ten-line programs possible, and holds what all our Python programs share | Connections, messages, timing of paths | `httpx`, `websockets`, `numpy`, `Pillow`, Pydantic | Every call and every example program against the guard itself, on the simulator without physics |
| **recorder** (Python, program; for videos it starts `hexodus-video`, C++) | Keeps the last minutes of small data, and the owner's pictures and videos | File formats, the encoder | The sockets, `mcap` package, `libvpx` | Full card, damaged end of file, camera that drops out |
| **setup, network and update services** (Python with its standard library only, three host programs) | Apply the setup file and mount the release at start; first setup in a browser and joining a Wi-Fi; exchange releases | Host accounts, network, signatures | The host's Python, `netplan`, `wpa_supplicant`, `nft`, `curl`, `ssh-keygen`; `gh`, brought along | Every wrong file and request; program cut off at each step |
| **settings** (Python library) | Defines, joins and checks every setting | File layout | Pydantic | Wrong files, loosened limits |
| **simulator** (Python) | Behaves like board, lidar, camera and body | Physics engine, servo model | MuJoCo (an open physics engine) | Compared with recordings from the real board |

**Why the splits are where they are** (records [0001](docs/decisions/0001-guard-outside-ros.md), [0002](docs/decisions/0002-motion-separate-with-safe-ending.md)):

- *Motion apart from guard.* An endless loop or a memory leak in weekly changing gait code must not stop the temperature watch.
- *ROS apart from guard.* A ROS topic does not say who published on it, and a ROS release would change the most dangerous code.
- *Camera apart from everything.* Its library is closed and brings private copies of common libraries.
- *Lease and limits together.* Two programs could disagree about who drives.

**The recorder** writes state and scans only while a servo holds and for one minute afterward, events always. It keeps at most 5 set-aside faults and stops below 2 GB of free space, once giving up its oldest minutes does not help. A fault is a stop, or a lie-down from heat, battery or a missing temperature, that the guard decided by itself.
The recordings are MCAP files of one minute in `/var/lib/hexodus/recordings/`, each with the guard's `hello` at its start, so that it can be read alone; messages are JSON with a schema that common viewers read. `contracts/recording.json` holds the format number and every field; [a how-to](docs/how-to/recordings.md) says how to copy and read them. The number at the start of a name gives the order, whatever the clock says. `faults/<number>-<time>-<reason>/` holds
the files of the last 10 minutes before a fault. Every 2 s the data is brought to the card, and a file without a proper end is repaired at the next start, so a power cut costs about the last 2 s. A damaged place inside such a file costs that portion of 2 s, unless it is the first one, which names the topics, or the length of a portion.
A fault is set aside only when it was itself recorded, so faults on a full card do not push out older ones. These recordings hold no pictures; `client/examples/record_pictures.py` is a short program that saves sets in the format `camera/sources/recorded` reads.

**A recording of everything** is asked for by a person or a program, and lies with the pictures and videos in `recordings/media/`, as `recording-000014-20270102T101500Z.mcap`. It has the format and topics of the ring and, beside them, `/camera`, `/camera/color` and `/camera/depth`, also while no servo holds. State, scans and pictures have one clock, that of the robot; the metadata `clock` leads to the time of day.

- **It never delays the guard or the walking program.** It only reads what they send anyway, at the recorder's low priority. Pictures are asked for one after the other, and the reading rests after each for as long as the work on it took: half a core at most, and a slow card costs pictures, counted in `missed`, never memory.
- **State, scans and events go to the card every 2 s**, apart from the pictures. After a power cut the file gets its end at the next start of the recorder.
- It ends like a video: when asked, after 30 minutes, or when the space for the owner's files is used up.

**A replay** (`python -m hexodus_robot.replay FILE`) runs on a computer, not on the robot. It serves the sockets of guard, camera and lidar from the file, with all times moved to now, and starts the real web program on them. So page and Python library need no second way to read. It gives no control and refuses every order, Stop too, with `replay`: there is nothing to stop. `RobotInfo.replay` names the file, and the page then shows a bar with pause and place in the STOP button's stead, no controls, and no keys that stop or steer.

**Pictures and videos for the owner** (record [0022](docs/decisions/0022-videos-in-vp8-by-the-recorder.md)) are something else than these recordings: files that a person asked for, in `recordings/media/`, kept until somebody deletes them.
`web` asks the recorder for them over `recorder.sock` and reads the finished files itself; it writes none. A picture is the camera's JPEG as it came. A video is VP8 in a WebM file, without sound.

- **It belongs to the recorder, not to the client that asked.** It ends when somebody ends it, when its chosen time is up, after 30 minutes, or when the space is used up. One at a time.
- **Its cost has a limit.** `hexodus-video` runs with one thread at the lowest priority, and rests after each picture for as long as it worked: never more than half of a core, and at most 15 pictures a second. If the computer is slower, or the camera, the video has fewer pictures and the right length.
- **Every 2 s one closed portion that can be played alone is brought to the card.** After a power cut the recorder finishes the file at its next start; about the last 2 s are lost.
- **A camera that drops out does not end it.** The last picture stays until the next one comes.
- **Space.** Pictures and videos never take what the recordings of the robot's data may still need, with 32 MiB for its next minutes, nor the last 2 GB: then they are refused with `no_space`, or the video ends.
- **Names** are `picture-000012-20261230T211405Z.jpg` and `video-000013-20261230T211500Z.webm`: a number that gives the order, and the time in UTC, or `no-date` while the clock is not set.
- If the camera, the encoder or the socket fails, the recording of the robot's data goes on.

**Inside the guard** there is one thread and one loop. The parts are C++ files, not programs:

```mermaid
flowchart LR
  door["door<br/>sockets, message<br/>size and rate"]
  auth["authority<br/>lease, grant, age"]
  rules["class Core: rules,<br/>states, faults<br/>core.cpp, commands.cpp,<br/>state.cpp"]
  player["player<br/>plans, endings,<br/>pose lists"]
  limiter["limiter<br/>last check"]
  driver["board driver<br/>wire plan, packets"]
  health["health<br/>value and age<br/>per joint"]
  door --> auth --> rules --> player --> limiter --> driver
  driver --> health --> rules
  health --> player
```

The board driver accepts only the type `SafeTargets`, and only the limiter can create one. So a path round the limits does not compile.

---

## 7. Programs and deployment

### 7.1 Who runs as what

Every program has its own system account. Of our own programs only the two host services run as administrator; neither listens on the network. A board folder may add small host services, listed in its README; on the Nano that is the voltage watcher (11.8).

| Program | Always on | May open | Network | If it dies |
|---|---|---|---|---|
| guard | yes | control board port | none | Servos finish at most 100 ms of motion and hold. Restarts in about 1 s, sends nothing, disarmed |
| motion | yes | nothing | none | While the robot moves: the ending is played, stop is latched. While it stands: walking is refused. Restarts, also when it hangs: after 10 s |
| web | yes | certificate key, hashes of the password and the keys, the codes of the first setup | one port; one plain page on the robot's own Wi-Fi | Its clients lose the lease, so the robot settles; restarts |
| ros-bridge | yes, can be switched off | nothing | private network with loopback only | ROS clients lose the lease; restarts |
| camera | yes, idle without a viewer | camera, GPU | none | No pictures for up to 30 s |
| lidar | yes | lidar port | none | No scans for up to 10 s; when it hangs, 30 s more |
| recorder | yes | its own folders | none | A gap in the recording; a video ends, readable up to about 2 s before. When it hangs, it is started again after 30 s |
| mcp | started by systemd for each connection of the assistant (12.4) | its key for `web` | none, over the SSH session | The assistant loses the lease |
| setup service | at start only, then ends: applies the setup file, then picks and mounts the release (the good one, or once the one on trial), links its units, lets systemd read them and starts them | everything; reads the setup file (13.1) | none | Our programs do not start; SSH works |
| network service | from the start until the robot has a password and is in its Wi-Fi, and on request (13.4) | everything; takes six requests | the robot's own Wi-Fi, while there is no password | systemd starts it again; the network it had set up is taken back |
| update service | started by a request, ends after it | everything; does seven fixed things (15.1) | fetches a release, under an account without rights | The running release goes on; the next start uses the good one |

### 7.2 One release, four kinds of host

```mermaid
flowchart TB
  rel["One release for arm64<br/>Ubuntu 26.04 files, ROS 2 Lyrical,<br/>Python 3.14, our programs"]
  subgraph n1["Jetson Nano, chosen base"]
    a1["Ubuntu 26.04, patched long-term kernel"]
    a2["systemd starts the release"]
    a3["compute part for CUDA 12.9"]
    a1 --- a2 --- a3
  end
  subgraph n2["Jetson Nano, fallback"]
    b1["small Ubuntu 24.04, kernel 4.9"]
    b2["systemd starts the release"]
    b3["compute part for CUDA 10.2"]
    b1 --- b2 --- b3
  end
  subgraph o["Jetson Orin"]
    c1["NVIDIA's Ubuntu 24.04"]
    c2["systemd starts the release"]
    c3["compute part for JetPack"]
    c1 --- c2 --- c3
  end
  subgraph p["Raspberry Pi"]
    d1["the maker's 64-bit system"]
    d2["systemd starts the release"]
    d3["CPU only"]
    d1 --- d2 --- d3
  end
  subgraph s["Laptop or test server"]
    e1["any Linux, x86 or arm64"]
    e2["pip install, no container, no ROS"]
    e3["simulated board, lidar, camera, body"]
    e1 --- e2 --- e3
  end
  rel --> a2
  rel --> b2
  rel --> c2
  rel --> d2
  whl["The same Python package<br/>that is inside the release"] --> e2
```

**How a release runs** (record [0009](docs/decisions/0009-one-release-run-by-systemd.md)). The release is built by a few steps on an Ubuntu 26.04 base with
the dated package archives of Ubuntu and ROS; a Dockerfile runs the same steps in a container. It is packed as one compressed read-only file. The host mounts it once. For each program systemd is told `RootDirectory=`, so the
program sees Ubuntu 26.04 whatever the host is. There is no container engine on the robot. systemd watches our process itself, and
memory, priority, core and device rights are written in one place.

- The host needs only: a kernel, systemd, SSH, Python 3, `curl`, `netplan`, OpenBSD's `nc`, the GPU driver and the board's own files; a C++ compiler where the camera adapter is compiled (11.6).
- systemd 255 (Ubuntu 24.04) names kernel 3.15 as its minimum [S2], so the 4.9 fallback works on paper. systemd 259 in Ubuntu 26.04 needs 5.4, which is why
  26.04 cannot be the *host* on kernel 4.9.
- The file is compressed with xz, because kernel 4.9 cannot read zstd in this file format.
- The host's GPU driver libraries are made visible inside the release from a list in the board folder.
- **Way back:** the same build is an ordinary container image. If a trial shows that `RootDirectory=` fails on some host, Podman or Docker runs it with the
  same programs and settings.

**On a laptop none of this is needed.** Guard, motion, web, Python client, lidar reader, recorder and simulator form one Python package with the guard already
compiled inside. A newcomer needs `pip install` and `python -m hexodus_robot.sim`. The simulator listens on loopback only and prints `HEXODUS_ADDRESS`, a throwaway `HEXODUS_KEY` and `HEXODUS_RUN`, the folder of its sockets, to paste, and the command that starts the assistant's tools with a key of their own; `--gait DIR` runs an own gait. The simulated robot is
delivered calibrated. ROS comes from the sandbox, a file tree with Ubuntu 26.04 and ROS 2 that needs no root: `tools/sandbox/ros` runs the bridge there beside the simulator.

### 7.3 Programs on the Nano

```mermaid
flowchart LR
  subgraph c3["Processor core 3"]
    guard["guard<br/>real-time priority,<br/>memory locked"]
    motion["motion<br/>raised priority"]
  end
  subgraph c012["Cores 0 to 2, normal or low priority"]
    web["web<br/>up to 160 MiB"]
    bridge["ros-bridge<br/>up to 220 MiB"]
    camera["camera and compute<br/>up to 700 MiB"]
    lidar["lidar, recorder<br/>up to 150 MiB"]
  end
  usb0["USB serial<br/>/dev/hexodus/board"] --- guard
  ser["Serial port of the computer's pins<br/>/dev/hexodus/lidar"] --- lidar
  usb2["USB camera"] --- camera
  gpu["GPU"] --- camera
  web --- net["Network<br/>only when enabled"]
```

A shortened unit file, to show where the safety promises live:

```ini
# hexodus-guard.service
[Unit]
StartLimitIntervalSec=0            # never give up restarting
[Service]
Type=notify
User=hexodus-guard
RootDirectory=/run/hexodus/release
MountAPIVFS=yes
BindReadOnlyPaths=/run/hexodus
BindPaths=/run/hexodus/guard      # the one place where it makes files (13.3)
BindReadOnlyPaths=/dev/log /run/systemd/journal/socket /run/systemd/journal/stdout
PrivateNetwork=yes
CPUSchedulingPolicy=fifo
CPUSchedulingPriority=50
LimitMEMLOCK=infinity
OOMScoreAdjust=-1000               # last to be ended when memory runs out
NoNewPrivileges=yes
CapabilityBoundingSet=
RestrictAddressFamilies=AF_UNIX
WatchdogSec=1                      # fed once per finished round
WatchdogSignal=SIGKILL             # a hung guard writes no memory dump first
TimeoutStopSec=20                  # time to lie down (10.4)
Restart=always
RestartSec=200ms
```

- The unit files travel with the release (15.1). Core numbers and memory ceilings come from the board file; the board's host scripts write them into small override files in `/etc/systemd/system/<unit>.d/`.
- Every unit of the release has the three lines from `NoNewPrivileges=` on. `web` also has `AF_INET` and `AF_INET6`; `ros-bridge` and `hexodus-ros@` have `AF_INET`, `AF_INET6` and `AF_NETLINK`, which ROS needs to list the network interfaces. Whether the closed camera library
  needs `AF_NETLINK` is part of trial 6. The two host services are exempt, because they mount, download and restart. A test checks this.
- Without the second `Bind` line the programs could not write to the host's log [S1].
- The guard feeds its watchdog after each finished round, **also when the control board is silent**. Restarting the guard would not cure the board and would lose the reason.
- `web`, camera, lidar and recorder feed one of 30 s, and the walking program one of 10 s, each from the loop that does its work. A gait that hangs would otherwise keep the only place at the guard for ever, and nobody could walk. What the guard does meanwhile is the same as when the program ends: it plays the
  ending and latches the stop, or holds the robot as it stands. In 28 minutes of recordings from the robot (2026-12-30 and 31, 7 of them moving) at most three plans in a row were late, 0.1 s; full load for 30 minutes (trial 7) has not been tried. The ROS bridge has none: how long `ros2 launch` needs on the Nano is not measured ([later](docs/later.md#to-measure-on-the-robot)).
- `tests/host/test_units.py` holds every line of the units that keeps a promise, with its reason.
- systemd also feeds the computer's hardware watchdog, where one exists, so that a hung computer restarts.
- Access to the serial port is given by account, set by a udev rule (udev names devices when they appear). A device list in the unit file may stop working when a cable is
  replugged and the device gets another number (inferred).

### 7.4 How programs are started

| Command | Does |
|---|---|
| `python -m hexodus_robot.settings join` | checks and joins the settings and says what the robot is, before everything else (9.5): `settings.json` and `about.json` |
| `hexodus-guard --robot FILE --settings FILE --run FOLDER --port DEVICE` | `FILE`s are `robots/<name>/robot.json` and `/run/hexodus/settings/settings.json`; the sockets are made in `FOLDER`, `/run/hexodus/guard`, and beside it the host makes `on-trial` |
| `python -m hexodus_robot.motion`, `.recorder` | one program each; they read `settings.json`. The walking program starts a second one, `hexodus_robot.motion.way`, which measures with the lidar how far a walk came (11.5) and ends with it |
| `hexodus-video` | started by the recorder while a video is recorded: JPEG pictures in, VP8 pictures out. In the working tree `HEXODUS_VIDEO` may name another one |
| `python -m hexodus_robot.lidar [--port DEVICE]` | the lidar program; without `--port` it opens `/dev/hexodus/lidar` |
| `python -m hexodus_robot.web [--loopback PORT]` | the web program: `api.sock` always; HTTPS on 8443 when `setup.json` says so (13.3), then also 8080, which only leads a browser on to HTTPS, if the host has the short address (14); the plain setup page on 8081 while the robot's own Wi-Fi is open (13.4); and with `--loopback` plain HTTP on 127.0.0.1, for the simulator |
| `python -m hexodus_robot.mcp` | the assistant's tools, on standard input and output |
| `python -m hexodus_robot.selfcheck --joints NAMES` | single servos checked from a terminal, for first trials (10.5); stores nothing |
| `hexodus-camera --source aurora930, recorded or simulated --robot FILE --settings FILE --run FOLDER` | the camera program; for `recorded` also `--path FOLDER` (format: [README](camera/sources/recorded/README.md)); for `simulated` the same option names the folder of the simulator's socket; for `aurora930` the same option names another place of the camera library than `/opt/hexodus/camera`. `FILE`s as for the guard, `--run` is `/run/hexodus/sensors/camera`. It serves the `[[sensor]]` that has the kind `color` |
| `python -m hexodus_robot.sim` | a whole simulated robot on a laptop |
| `show-robot` | after the settings: copies the chosen robot's `robot.json` to `/run/hexodus/settings/robot.json`, which the units name |
| `ros PROGRAM ...` | runs a program with ROS 2 set up; for `ros-bridge` and `hexodus-ros@NAME`, which starts the owner's `/etc/hexodus/ros/NAME` |

Five variables move the folders, for simulator and tests: `HEXODUS_RUN` (`/run/hexodus`), `HEXODUS_ETC` (`/etc/hexodus`), `HEXODUS_VAR` (`/var/lib/hexodus`), `HEXODUS_ROBOTS`, a folder with robot files that is looked in before `robots/`, and `HEXODUS_GUARD`, the path of the guard's program. Every program ends in good order at SIGTERM.
What the settings switch off (`ros.enabled`, `camera.mode`) stays off like this: the bridge ends at once with success, and the camera program answers every request with `switched_off`. The number of the release is that of `pyproject.toml`: `hexodus_robot.__version__`, and `HEXODUS_VERSION` in C++.

---

## 8. Data flow

### 8.1 The wire decides the rhythm

The servo wire runs at 115,200 bit/s and carries one message at a time. One target takes 1.0 ms, one reading 2.1 ms on average, and a
number without a servo 4.9 ms (measured on a robot, 2026-12-30). A sound servo leaves about one question in 9,000 open, which takes a little more than 6 ms.

| Round of 33.3 ms | Moves | Readings | Sum | Left |
|---|---|---|---|---|
| Walking | 18, 18.0 ms | 5, 10.7 ms | 28.7 ms | 4.6 ms |
| Walking and arm moving | 24, 24.0 ms | 3, 6.4 ms | 30.4 ms | 2.9 ms |
| Two servos silent while walking | 18, 18.0 ms | 3 good and 2 silent, 16.2 ms | 34.2 ms | none: one reading is dropped |
| Standing still | 0 | 12, 25.7 ms | 25.7 ms | 7.6 ms |

So 30 rounds a second is the plan. While walking with the arm at rest, the position of a joint that moves is at most 0.25 s old, and that of one at rest at most 0.75 s. When a servo leaves a question open, its next turn comes 0.14 s later, so then it is at most 0.35 s. In 27 recordings of a moving robot (2026-12-30 and 2026-12-31) the oldest were 0.21, 0.74 and 0.32 s. Aside, the hips of the two middle legs hardly move, so they are read like resting joints: 0.48 s (measured the same on a robot, 2026-12-31, and on the simulated wire). Nothing needs these sooner: the rule for blocked joints sums over a second or more (10.4), and they swing too little for it. `tests/board/check.py` asks for these three times. While the arm moves too, fewer readings fit: with five of its joints moving, one that moves was up to 0.7 s old and one at rest 1.4 s (simulated; [to measure](docs/later.md#to-measure-on-the-robot)). The arm is read less often, but never left out, and one reading in five is a temperature, a voltage or whether a servo holds.
**If a reading takes more than 3.5 ms in reality, five no longer fit**; the driver then reads less, and trial 1 in section 20 decides the final rate.

### 8.2 Streams

| From, to | Content | Rate | Size | Load |
|---|---|---|---|---|
| Client to web to guard | Wish for body, arm and gripper | 10 to 30/s | 235 B | up to 7 kB/s |
| Guard to motion | Complete wish, joints, IMU samples, fate of the last plan | 30/s | 1.5 kB | 45 kB/s |
| Motion to guard | Plan: 2 targets, 2 to 5 way points | 30/s | 1 to 1.5 kB | 45 kB/s |
| Guard to control board | Moves (63 or 81 B), readings (7 B each) | 30 rounds/s | about 100 B | 3 kB/s |
| Control board to guard | Answers, 114 IMU samples/s, battery 1/s, gamepad 20/s | -- | 8 to 29 B each | 5 kB/s |
| Guard to web, bridge, recorder | Full state with 3 or 4 IMU samples | 30/s | 1.7 kB for 24 joints, 2.3 kB for 40 | 51 kB/s each |
| Web to page | Round number 30/s, state 10/s (up to 30 on request) | -- | 40 B, 1.7 kB | 18 kB/s a viewer |
| Lidar to program | Packets of 47 B, blind behind the robot | 420/s | -- | 20 kB/s, 86 percent of its line |
| Lidar to readers | One scan of about 500 points | 10/s | 4 kB | 40 kB/s |
| Camera library to camera program | Color as YUV 384,000 B and depth 512,000 B | 10/s (measured) | 0.9 MB | 9 MB/s, inside one program |
| Camera to web | One JPEG for all viewers | up to 10/s | about 40 kB (estimate) | 0.4 MB/s |
| Camera to web to an owner's program | Gray, unaltered, only when asked | up to 10/s | 256 kB | 2.6 MB/s |
| Camera to bridge | Raw pictures (RGB and depth), only with a ROS subscriber | up to 10/s | 1.28 MB | up to 13 MB/s |
| Camera to readers | Up to 500 features of 40 B | up to 10/s | 20 kB | 0.2 MB/s |
| Recorder to card | State, scans, events, while a servo holds | -- | -- | about 0.1 MB/s: 4 GB last about 11 hours of standing and walking |
| Recorder to card, while a video is recorded | VP8, 4 bits a pixel and second | up to 15 pictures/s | 640 x 400 | 0.13 MB/s (measured on a laptop): 30 minutes are about 230 MB |
| Recorder to card, while everything is recorded | JPEG as it came; depth packed without loss | up to 15 pictures/s | about 36 kB and 60 to 66 kB (real pictures, packed on a PC) | about 1.5 MB/s: 30 minutes are about 2.7 GB |

### 8.3 Push for state, pull for pictures

- **The guard pushes.** If a client's socket is full, the guard skips that state for that client and counts it. The guard never waits.
  Events, such as "stopped from the laptop", are never skipped; a client 100 events behind is disconnected.
- **Sensors are pulled.** A reader asks "the next set after number 412" and gets the newest one. A slow reader therefore gets fewer pictures and
  delays nobody. Nothing is converted without a request, and after 30 s without one the camera library is told to stop. This one rule covers both the slow viewer and
  the unwatched camera (record [0011](docs/decisions/0011-pictures-jpeg-pull.md)).

### 8.4 Budget on the Nano

The chosen base has 3472 MiB of usable memory (measured, see 20.3), which is what the table adds up to. The ceilings are plans.

| Part | Memory | Processor (400 % = four cores) |
|---|---|---|
| Host system | 450 MiB | 20 % |
| Guard and motion | 150 MiB | 60 % |
| Camera and compute | 700 MiB | 120 % |
| Bridge, lidar, recorder | 370 MiB | 60 %, and up to 50 % more while a video is recorded, or everything |
| Web with one viewer | 160 MiB | 50 % |
| Assistant session | 128 MiB | 5 % |
| **Sum** | **1958 MiB** | **315 %** |
| Kept free for the owner's programs | 1506 MiB | 85 %, 35 % while a video is recorded |
| Reserve | 8 MiB | none |

The camera needs less than planned: the maker's set-up used about 94 percent of a core, but the library alone, called from a small program of ours, used about 6 percent
(both measured, see 20.3). So the 120 percent above is mostly room for computed features. One entry is still at risk: a Python bridge copying raw pictures may cost much of a
core (not measured). A video: one picture of 640 x 400 takes 2 to 4 ms on a desktop computer (measured, i9-14900). A core of the Nano is taken to be 10 to 20 times slower, so at 10 pictures a second it would need 20 to 80 percent of a core; the limit of 50 percent then lowers the number of pictures (calculated, not measured on the Nano). Recording everything packs the depth: 1.5 ms a picture on the same computer, so 15 to 30 ms on the Nano, a fifth to nearly half of a core at 15 pictures a second (calculated, not measured on the Nano). If the sum does not hold, give up in this order: recorder, picture size, ROS raw pictures. Never the guard.

### 8.5 What the meters cost

`meters.py` reads small files of the kernel and starts no program. One reading took 2.2 ms of processor time for 56 files on a laptop-class
computer (measured, 2026-12-31). For the Nano 10 to 20 ms are estimated: less than 1 percent of a core while the page asks every 2 s. All who ask within
a second share one reading, and nothing is measured while nobody asks, except that the web program looks once a minute which of our
programs have started again. The GPU is asked first whether it is switched off, because the question for its load would wake it. The camera
is not started for its meter. The memory that the GPU uses is shown to the administrator only, so it is left out; it is part of the computer's memory.

---

## 9. Sequences

### 9.1 Walking from the web

```mermaid
sequenceDiagram
  participant P as Page
  participant W as web
  participant G as guard
  participant M as motion
  participant B as Control board
  Note over P: The switch slid to "Standing". Taking control is part of it
  P->>W: over live: take, arm, stand, each with the newest round number
  W->>G: take, on the connection opened for this page
  G-->>P: lease 7f3a
  W->>G: arm
  G->>B: read all joints, then hold where they are
  W->>G: stand
  P->>G: keep, 10 times a second, through web
  G->>B: stored pose list: stand up
  G-->>P: standing
  loop every 50 ms while an arrow is held
    P->>W: wish 0.10 m/s, lease 7f3a, seen round 100
    W->>G: the same
    Note over G: right lease? round 100 younger than 0.5 s?<br/>armed? joints inside their ranges? too fast: reduce
    G-->>P: accepted, with the speed that counts
    G->>M: complete wish, at once
  end
  loop every 33 ms
    G->>M: round 103, joints
    M-->>G: plan: targets for 104 and 105, ending
    Note over G: check every point of the plan
    G->>B: 18 targets
    G->>B: reading, one after the other, up to 5
    B-->>G: positions, one temperature or voltage
    G-->>P: commanded, measured, when measured
  end
```

From key or mouse press to the first byte at the serial port: 5 ms network, about 10 ms web, 5 ms plan (the median on the Nano, 11.5), up to 33 ms until the next round, and up to 33 ms while the page waits
for its next sending time; about 86 ms at worst (calculated). The page sends the first change at once and only repeats at 50 ms.

### 9.2 Stop

```mermaid
sequenceDiagram
  participant A as Any page or program
  participant W as web
  participant G as guard
  participant M as motion
  participant B as Control board
  A->>W: stop, no lease needed. The page sends it over live and as POST
  W->>G: stop
  Note over G: latched on arrival, lease ended,<br/>latest end time fixed
  G->>B: first way point of the ending, at once
  G-->>A: stopping, from the laptop
  G->>M: wish is now: stop, end by round N
  alt motion answers in time
    M-->>G: better plan that also ends by round N
  else motion is dead or late
    Note over G: plays the ending it already holds
  end
  G->>B: body at rest, lifted feet go down, all hold
  G-->>A: stopped, with source, time and reason
  Note over G: cleared on a page,<br/>and clearing moves nothing
```

**How fast** (calculated, from arrival at the robot at 0.15 m/s): braking begins after at most 65 ms, that is 16 ms of moves already on the wire, 16 ms of braking targets and
30 ms until a servo reacts, rounded up. Slowing at 1.5 m/s2 takes 100 ms more. So the body rests after about **165 ms**, and the feet are down after about 0.6 s. An
answer still missing from the board normally holds back new moves; Stop may override this for at most three sets of targets.

Why not faster: the robot tips at 3 to 4 m/s2, and at 1.3 to 1.7 m/s2 when its center of mass is 30 mm off (calculated). With the arm far
out, the speed limit falls to 0.10 m/s and slowing to 1.0 m/s2; the rest time stays the same.

### 9.3 Lost connection

```mermaid
sequenceDiagram
  participant P as Page
  participant W as web
  participant G as guard
  participant B as Control board
  P->>W: wish, seen round 500
  W->>G: wish, seen round 500
  Note over P,W: Wi-Fi gone
  Note over G: 0.45 s after arrival, at most 0.5 s after round 500:<br/>the wish expires
  G->>B: ending: body stops, feet down, hold
  Note over G: disarmed. The page keeps its lease<br/>for 3 s after its last message
  Note over P,W: Wi-Fi back, old wishes arrive in a bundle
  W->>G: wishes with round 500
  G-->>W: refused: too old
  Note over P: back within 3 s: the next press walks on.<br/>Later: the lease has ended, reason: silent
  Note over G: 60 s without anyone in control (lie_down_after)
  G->>B: the chime "sleep", 2 s ahead
  G->>B: lie down, then let the servos go
  P->>W: reconnected
  W-->>P: what happened, in one sentence. Nothing resumes by itself
```

If the web program itself dies, its socket closes and the guard acts at once.

### 9.4 From picture to GPU code

```mermaid
sequenceDiagram
  participant R as Reader (bridge, web, Python)
  participant C as camera program
  participant K as Camera library
  participant L as Compute library
  R->>C: features after set 0
  C->>K: start color and depth, if stopped
  K-->>C: one set, 0.9 MB, ordinary memory
  C->>L: hexodus_compute_features(gray view of the same memory)
  Note over L: moves it to GPU memory in the way<br/>that suits this board
  alt GPU answers
    L-->>C: features, computed by cuda
  else GPU reports an error
    L-->>C: same call on the CPU, computed by cpu
  end
  C-->>R: number 413, time when the picture arrived, features, "cuda" or "cpu"
  Note over C: a set arriving meanwhile replaces the waiting one
```

Features are computed in a thread of their own, so readers of pictures never wait for the GPU. An answer with features holds the newest set that was computed, never one older than 1 s; its other parts are of the same set. If a computation takes longer than `wait_ms`, the answer is `no_data` and the next request finds the result.

A GPU call that *hangs* is ended by the watchdog of the camera program: a computation after 5 s, the first contact, which loads the GPU's software, after 20 s. systemd's own watchdog is fed all that time; its `WatchdogSec` must be at least 10 s. After two such ends within 10 minutes the program starts with the CPU version and
says so; it remembers them in `camera-gpu-hung` in its run folder. A call into the camera library that hangs ends the program too, after 10 s, or 30 s while it opens or closes. Pictures do not leave the program on their way to the GPU, because GPU memory cannot be shared between programs on the Nano.

### 9.5 Start-up

```mermaid
sequenceDiagram
  participant S as systemd
  participant C as settings check
  participant G as guard
  participant B as Control board
  participant O as Others
  S->>S: setup service applies the setup file
  S->>S: setup service mounts the release and links its unit files
  S->>C: join and check settings
  C-->>S: one checked file. After a mistake: the last good one, and line and reason
  S->>G: start, in either case
  G-->>S: ready: its sockets are open
  S->>O: start motion, web, bridge, lidar, camera, recorder
  G->>B: open port, both control lines off in one call
  B-->>G: battery and IMU reports
  G->>B: read positions, temperatures, voltages, stored limits and offsets
  Note over G: supply on? all joints answer? posture?<br/>settings not looser than the robot file?
  Note over G: Watching or Stopped, disarmed. No servo was moved.<br/>Display shows state and address
```

**A missing control board is a state ("not known"), not a failed start**, so page and sensors work without it. A board that answers for the first time is treated as at a start.

**After a restart of the computer the robot assumes that somebody had stopped it.** If the guard finds no notes in `/run/hexodus/guard`, all joints answer, the posture is not lying and `force` is not `limp`, it starts in Stopped, treated as a person's stop, with the
reason "restarted, earlier stop not known". It is cleared on a page. Otherwise a robot that stood through a hang would be lowered after a minute, perhaps onto the hand for which somebody had pressed Stop.
If a servo cannot say whether it holds (trial 3), it counts as holding.

If the settings hold a mistake, the last good ones stay in use so that page and sensors work, the guard refuses to arm, and page and system log name the line (section 13.2). If there are no good ones yet, the guard starts with
the limits of the release, watches, and refuses to arm. SSH is never affected. Once everything runs, `web` does the system check and writes its result to the system log. The check also shows free space, a card that has become read-only, a host update waiting for the next start, and a release older than 6 months.

### 9.6 The guard restarts in mid-step

```mermaid
sequenceDiagram
  participant G1 as guard, old
  participant V as /run/hexodus/guard (memory)
  participant G2 as guard, new
  participant B as Control board
  G1->>V: every round: last targets, ending, state
  Note over G1: crash. Servos finish at most 100 ms, then hold,<br/>perhaps with three feet in the air
  G2->>B: read all joints. Sends no target
  G2->>V: what was going on?
  alt walking less than 5 s ago, every joint where arming would keep its last target (10.3, rule 2) or one step behind, no person's stop
    G2->>V: delete the notes on this ending
    G2->>B: the chime "about to move", 0.5 s later the stored ending: feet down
  else anything does not fit
    Note over G2: hold still
  end
  Note over G2: watching, disarmed,<br/>reason: guard restarted while walking
```

The latched stop is kept in a file of its own. The notes on an ending are deleted before the ending is played, so it is played at most once.

One step behind: the driver keeps the newest targets back while a question to a servo is open. A guard that ends in that moment has noted them, but no servo has heard them. Without this allowance 1 of 82 such restarts in the simulator, at 0.15 m/s, left the feet in the air.

This is the one motion after a restart. The reason: a servo holding the body on three legs carries 26 to 37 percent of its largest torque and heats quickly; on six
legs it is about 10 percent (calculated).

### 9.7 Update

```mermaid
sequenceDiagram
  participant P as Page
  participant W as web
  participant U as update service
  participant G as guard
  participant S as systemd
  P->>W: install 1.3.0
  W->>U: install 1.3.0
  U->>G: lock
  G-->>U: only when every servo is limp or the servo supply is off.<br/>Arming is refused from now on
  U->>U: fetch, check signature, unpack
  U->>U: check today's settings with the checker of 1.3.0
  U->>U: note "try 1.3.0, good 1.2.0"
  U->>S: restart into 1.3.0, once. It refuses to arm while on trial
  alt self-check passes within 5 minutes
    U->>U: mark 1.3.0 as good
  else fails, crashes or power is cut
    S->>S: no mark: next start uses 1.2.0
  end
  P->>W: reconnected
  W-->>P: result and reason
```

---

## 10. Control ownership and safety

### 10.1 Who drives

There is one lease for the whole robot. The guard keeps it, because the guard is the only place that sees every wish
(record [0003](docs/decisions/0003-one-lease-kept-by-the-guard.md)).

- **Taking it** gives the client a random lease name. Every wish carries it. A late wish of a former holder has the wrong name and is refused.
- **Freshness.** The guard sends its round number 30 times a second. `take`, `arm`, `stand`, `lie_down`, `clear_stop`, `motors_off`, `allow_assistant`, `keep` and `wish` return the newest number their sender has seen (`seen`). Such a command is refused with `too_old` when that round is more
  than 0.5 s ago, or larger than the present one. A wish is valid until 0.45 s after its arrival, and never longer than 0.5 s after *that round*. No common clock is needed, and an old command that was stuck in the network does nothing. Clearing
  a stop is also refused, with `newer_stop`, when the present stop was latched after round `seen`: its sender has not seen that stop. Stop itself never needs `seen`.
- **Losing it.** While the body or the arm moves: when the wish expires. Then the robot comes to rest and is disarmed. A program, ROS or the assistant has lost control with it. A page keeps the lease
  under the rule for a robot at rest: a Wi-Fi often holds messages up for half a second, and the person is still there. The robot walks on only after a new press. While the robot stands still, the message `keep` holds the lease: it ends after 3 s without any message, and 5 minutes after the last other command of
  this client. This holds for page, program, ROS and assistant alike. `keep` never renews a wish. Always: when the connection closes, on Stop, when the robot has lain down, or when a page takes over. A page also gives it up when it is hidden.
- **Standing up** is a movement without a wish, because the guard plays a stored list. Meanwhile a `keep` younger than 0.5 s stands in for the wish; without it the robot holds where it is, and lies down after the usual time alone. An empty wish (no speed, pose or joint) also ends the standing up, but control stays; any other wish is refused with `busy`.
  A lie-down that has begun is finished unless somebody presses Stop.
- **In the web interface a lease belongs to one `live` connection.** When that closes, the lease ends at once.
- **A lease moves nothing by itself.** The robot must also be armed, by a separate request.
- **The owner does not manage the lease.** The switch slid to "Standing", "Keep standing" and "Clear stop" on a page take a free lease as part of what they do, and lying down
  gives it back. Only when another computer, a program or the assistant holds it does the page show "Take control", one click. The robot settles before the lease
  moves. The drive controls never take it.
- Every client sees at all times who holds the lease, since when, and why the last one ended.

| Who | Take a free lease | Take it from another | Stop | Arm | Clear a stop, turn off the motors, allow the assistant |
|---|---|---|---|---|---|
| Page, signed in | yes | yes; the robot settles first | yes | yes | yes |
| Python program: on the robot in the two groups of 12.2, elsewhere with an application key | yes | no | yes | yes | no |
| ROS programs, together one client | yes | no | yes | yes | no |
| Assistant | only while the owner allows it | no | yes | no | no |
| Button K1 on the robot | -- | -- | yes | no | no |
| Button K2 on the robot | -- | -- | -- | -- | nothing; never hold it, see below |
| The robot itself | -- | ends any lease | yes | no | no |

- **How the guard knows who is speaking.** Each door has its own Unix socket, and file permissions alone decide which system account may connect:
  the guard does not ask the kernel who calls. Only `web` may say which computer or program a connection speaks for, because it has checked the sign-in.
- **Every signed-in page is the owner.** There are no roles. A browser left signed in on an unlocked computer can do everything a page can do.
- **Clearing a stop on a page gives that page the lease, in the same step.** Otherwise a waiting program could take it in the moment between the two. Nothing moves.
- **Never hold button K2.** On the one robot we tried, holding it for about 2 s made the control board move the legs by itself, like a walk, for 9 s, against the targets of the guard (2026-12-30).
  The guard ignores K2 and cannot switch this off. It holds against it by sending its own targets again (section 10.4), which was tried only in the simulator. The published firmware does not show it; the board probably runs another version. Nobody has tried a long press of K1.
- **Permission for the assistant** is given on any page, for 10 minutes. It ends early on Stop, on a take-over, and 3 s after the last visible page of the owner is
  gone. It also ends when the robot has lain down, because the assistant cannot arm. The page that allows it takes the lease, whoever had it, arms the robot and hands the lease over. One movement lasts at most 10 s and is announced by a chime, 1 s ahead. The guard sees to both: the first wish of the assistant that would move the robot from rest is accepted, but the guard sounds for 1 s before it passes it on; and after 10 s in `moving` its wishes count as empty until one is empty.
- **Gamepad.** In the first release it is only *shown* (state and the ROS topic `joy`); it does not drive. The board may go on repeating the last report of a gamepad that is
  switched off, which nobody has tested. Driving needs that test, a button that must be held, and an entry in the settings.

### 10.2 The three stopping actions

| | Stop | Lie down | Turn off motors |
|---|---|---|---|
| The robot | Body and arm come to rest; lifted feet go down; all servos hold | Sounds unless a page asked, rests the arm, sets feet that a walk left elsewhere under the body, lowers the belly to the floor, lets go | All servos, or the joints named, let go at once. With all of them **it drops** |
| Who | Every page and program, always | The holder; a page when nobody holds the lease; the robot itself | A page, after a confirmation, when the robot is stopped, at rest and level |
| Afterward | Latched until cleared | Disarmed, limp. A latched stop stays latched | Disarmed, limp. The stop stays latched |

**Stop is not an emergency stop** and is never called one. It asks a program to act. The page and `SAFETY.md` say so.

### 10.3 States

```mermaid
stateDiagram-v2
  [*] --> Watching: start
  [*] --> Stopped: start, a stop was latched before,<br/>or no notes, not lying and not limp (9.5)
  Watching --> Ready: arm, by the holder
  Ready --> Moving: accepted wish, or stand
  Moving --> Ready: plan says done and its targets no longer change, or standing
  Ready --> Watching: lease ended
  Moving --> Settling: silence, take over, Stop, fault, heat
  Settling --> Watching: at rest, cause was silence or take over
  Settling --> Stopped: at rest, cause was Stop or fault
  Settling --> LyingDown: at rest, cause was heat or battery
  Ready --> Stopped: Stop, fault
  Watching --> Stopped: Stop
  Stopped --> Watching: cleared
  Watching --> LyingDown: asked, or nobody for 60 s, or heat, battery
  Ready --> LyingDown: asked, or heat, battery
  Stopped --> LyingDown: a person asks, or heat, battery
  LyingDown --> Watching: down, servos let go
  LyingDown --> Stopped: down, a stop was latched before
  LyingDown --> Stopped: Stop
  NotKnown --> Stopped: board answers again, latched
```

**Not drawn, to keep the picture readable:** when the control board is silent for 0.25 s, every state goes to NotKnown. When the guard is told to end, 10.4 applies.

"Watching" is the ordinary disarmed state: everything is read, nothing is sent. Two more values stand beside the state, because they are independent of it:

- `force`: `holding`, `limp`, `mixed`, `not_known`;
- `posture`: `standing`, `lying`, `other`, `not_known`. It reads `standing` from the end of a stand-up until the robot lies down or a leg servo goes limp, because after walking the feet are not where the stored pose has them. After a silence of the board it is `not_known` until every leg servo has said again that it holds; one that does not ends the `standing`. Otherwise, and after a start of the guard, it is judged from measured joints. A leg servo that is silent does not count there, because its last reading may be from before the robot lay down: while more than half of them answer, those decide between `lying` and `other`, and instead of `standing` it is `not_known`.

"Turn off motors" is possible in Stopped only. It is left out of the drawing because it changes `force` to `limp`, not the state.

**Finer rules, each closing a known trap** (record [0004](docs/decisions/0004-what-stop-and-lie-down-do.md)):

1. **No target is sent while limp or disarmed.** By the maker's examples a target makes a limp servo hold again (read, not tried). While limp, the driver only reads. Exceptions: an ending, also the stored one of 9.6; lying down; and what 10.4 does with a joint far from its target.
2. **Arming** reads all joints first. A joint that was told to hold and holds keeps its last target, unless it stands farther from it than `blocked_at` (0.087 rad, 5 degrees) or was found blocked. A limp one keeps it only within its
   `keep_within` (0.02 rad, about 1.2 degrees, unless the robot file says more). For every other joint, and for all after a restart of the guard, the measured position becomes the target. A servo that carries weight gives way: on the floor one stood 0.04 rad from its target at the median and 0.070 at most, and the elbow of the arm 0.038 in the air
   (measured on a robot, 2026-12-31). Taking that for the new target would let the body sink with every arming, and it did until then. A joint that a hand holds away by less than `blocked_at` goes on pushing, as it did before arming. All joints answer, or arming is refused and the joint named. Where they are is never a reason (rule 9). A limp joint must be read twice at the same place, because the arm still falls for a moment after a lie-down, and a target where it was would pull it back with full force.
   A servo cuts every target to the limits stored in itself, and one beyond them runs there as soon as it holds: an elbow, limp at -119 degrees, ran by itself to its stored -108.5 (measured on a robot, 2026-12-31). So a joint found beyond them counts as standing at them, and target and servo agree. Arming, and an order to lie down, wait until the limits are read, which takes up to a second after the servos got power. A servo that answers but does not tell them within 3 s does not keep the robot from it; it counts as standing where it is.
3. **In Settling, whatever the cause, a plan may improve the ending but not lengthen it.** The latest end time is fixed when Settling begins, and motion receives it as `end_by`.
4. **A person's Stop is respected longer than others.** After it the robot does not lie down merely because nobody is there. Only heat and battery may move it, after 5 s of
   sound. If a person stops *that* lie-down, perhaps because a hand is caught, the robot holds and does not try again by itself. It says when the servos will probably let go,
   and offers "Lie down" and "Turn off motors". This too survives a restart of the guard.
   Turning off a motor makes the stop a person's as well, because something may be caught there. That motor stays off until somebody arms the robot or asks it to lie down: when it lies down by itself, the other servos bring it down.
5. **Only a person at a page clears a stop**, whoever made it, also one from button K1. K1 is small and sits inside the body, out of reach on a robot that moves, so it needs no rule of its own. It is a short press.
   A stop from a page or K1 replaces every older one; a weaker one, from a program or the guard, does not replace theirs. Every Stop halts a lie-down, whoever stopped the robot before.
6. **A latched stop survives a restart of the guard**; it is kept in memory in `/run/hexodus/guard`, where only the guard can write. After a restart of the computer, section 9.5 applies.
7. **A servo that let go from heat** comes back by itself when cooler (read). Until a person arms again, its target is kept equal to its measured position, so it does not jump.
8. **Walking needs a finished stand-up.** `stand` from `lying` stands up; from `standing` it succeeds at once and moves nothing. **From anywhere else it folds the robot first**, with the lists and the speeds of `lie_down` (rule 11) but without letting go, and then stands up: nobody has to put limbs in their places by hand. `playing` is `lie_down` or `rest_limb` meanwhile, then `stand`; `keep`, Stop and an empty wish work as in the rest of the stand-up.
   When only the arm is out of place, only the arm folds first: beyond a limit, in the way, or farther from the last pose of `rest_limb` than a limp arm sinks (`posture_within`). Such an arm may lie on the floor or on the robot, so on its way it is first brought upright (`raise_limb`), the shoulder before the rest: that lifts it off the floor wherever it lies. The same goes for lying down when the robot does not stand. A robot that stands does not sink: what is out of its place comes back (rule 9), and that is all. With posture `not_known` it is refused with `wrong_posture`. A wish with a speed, a pose or a leg is refused with
   `wrong_posture` unless the posture is `standing`. Arm and gripper joints are allowed in every posture. When servos are limp, `lie_down` first reads all joints and holds them where they are, as in arming. It is then refused for the same reasons as arming, the lock of the update service included. While any servo holds, a silent one is no such reason: the others bring the robot down, as when it lies down by itself.
9. **A joint found outside its limits**, as when other software left it there or a calibration is narrower, is never a reason to refuse anything (the owner, 2026-12-31). Arming accepts it and holds it where it is. The next order is accepted too: the robot first brings the joint inside, no faster than half the speed of an arm joint and in 1 s at least, and then does what the last wish says. So it is with everything that a hand or its weight has moved elsewhere:
   - an arm joint beyond its limit, or, before a walk that names no joint of the arm, an arm within 25 mm of the legs: the arm folds, upright first when it is far away (rule 8);
   - two neighboring hips beyond the limit of their pair: both give way;
   - before a walk, a pose or a leg that moves alone, a foot of the standing robot more than 1 mm off the plane of the others, as after a hand has turned a leg: the body levels itself and each foot steps back to where standing up puts it, as in rule 11.
   Meanwhile `status` is `moving` and `playing` is `rest_limb`. The wish must be repeated as ever; the newest one counts. An empty wish and Stop hold everything where it is, and `stand` and `lie_down` work. No target ever goes farther out than the joint was found.
   **A gripper is the exception**, because too far open it can break: found beyond its limits it is armed in every posture, always closes, with any order for it and at the latest with the next wish of any kind, and never opens farther. It keeps no other movement waiting: nothing folds for it.
10. **What a page orders is silent; every other movement from rest is announced by a sound**, listed in 10.4. Arming stays silent too, because it moves nothing.
11. **Before the body sinks, every foot is where the first pose of `lie_down` has it.** A walk leaves feet up to 6 cm away. Dragged there under load, two opposite feet could catch, carry the whole robot
    and hold a knee back (seen in the simulator, at a friction of 0.7 and more). So the guard first levels the body while every foot stays where it stands, then lifts the feet over one by one, the farthest first: 0.4 s each, 2.4 s for all six.
    Feet within 1 cm are not lifted. A joint farther from its target than `blocked_at` counts where it is found, because its foot may be braced against the floor. If it was read before 0.2 s had passed since the lie-down began, it may have been on its way: it is read again first, or its old place would throw it back. It works this out from the `leg` entries of the robot file and needs no walking program. A foot is lifted only when the others hold the middle of the body at least 4 cm inside their edge.
    When the feet are in their places already and the body is lower than that pose, as after a stand-up or a lie-down that somebody stopped halfway, the robot does not rise first: the legs wait 1.3 s while the arm folds, and go on with the stored step next below.
    A leg with a motor that is off or silent does not count and does not step; a foot that must stay down because of that is drawn in over the floor and may still catch. A Stop holds the robot at once, also with a foot in the air.
12. **Standing up ends with the arm.** While its motors were off it may have sunk, in front of the lidar for example. Once the body is up, the guard plays `rest_limb` at no more than half the speed of each joint, if a joint of it is farther from there
    than its `keep_within`. The same rules hold as for the rest of the stand-up: `keep`, Stop, and an empty wish. `posture` is `standing` already. It does not happen when a servo of the arm is off, or the robot has no `rest_limb`.
13. **At rest an arm servo may stay where it stands.** A servo often stops a few counts short of its target, goes on pushing and gets hot: one that stood 3 counts short rose from 40 to 61 C in 172 s (measured on a robot, 2026-12-31).
    So after 1 s at rest, when two readings agree and lie within `keep_within` of the target, the servo is told to stay there. Clients, plans and the state keep the target that was asked for, and the distance is always measured from that one. It is done once for each target.
    If the joint then sinks farther than `keep_within`, it gets its target back for good. So an arm that sinks under its own weight never gets farther than `keep_within` (1.2 degrees) below what was asked for, plus what it hangs below any target, however often it is moved, stopped or armed.
    Not for the joints that carry the body, which would sink, and not for a gripper, which has to press.

### 10.4 Rules the robot follows by itself

When several apply, the more severe one wins: `continue < warn < refuse new walking < stop < lie down`. The robot never turns its motors off by itself, except when it lies.
Tilt and faults of a joint also stop a lie-down on its way, even when a stop is latched already. Three exceptions: nothing in this table stops one for heat, battery or missing temperatures; tilt does not stop one before the guard ends, because nobody would watch the robot afterward; and a servo that was silent before the lie-down began does not stop it, because the others can bring the robot down.
After such a halt the time without anybody in control begins again, so the robot tries again.

| Condition | Action |
|---|---|
| A servo 15 C below its stored switch-off limit (70 C; 55 C for the four at the end of the arm) | Warn, refuse new walking |
| A servo 5 C below that limit (80 C; 65 C) | Lie down; lock until 15 C cooler. For a hot arm servo alone: rest the arm first |
| No temperature of a servo for 5 s | Refuse walking; after 30 s lie down. Time in which the board was silent or the supply off does not count: nothing could be read, and nothing may move when it returns |
| Battery below 10.0 V, judged over 10 s | Refuse new walking |
| Battery below 9.6 V, judged over 10 s | Lie down; lock until 11.1 V or more over 10 s |
| Lying with motors off, battery below 9.3 V for 5 minutes, `power` is a battery, supply not off | The chime `must_lie_down`, and the warning `battery_flat`; when `web` sees that warning it sends `power_off` (15.1). The pack must not be charged below 9 V (hardware specification) |
| The driver reports that the servo supply is off | "Servo supply off"; arming refused |
| No tilt data for 0.5 s while the servo supply is on | Refuse new walking; name it |
| A joint far from its target. Each reading is compared with the target valid when it was read, summed over one step cycle or 1 s, whichever is longer. The sum starts anew when a lie-down or arming begins. A reading counts for twice `blocked_at` at most, so a knock that is over within half that time stops nothing. For a joint of a leg that has not moved by more than half of `blocked_at` (2.5 degrees) while its error changed by more than 1.2 times `blocked_at` (6 degrees), a quarter of the mean is enough: held in the middle of its swing it is never far from its target. At 0.15 m/s ahead 36 of 40 joints held at different moments stopped the robot after 1.9 to 3 s. The lower joint of a middle leg, which swings by only 9 degrees, took up to 6 s. At 0.06 m/s, at 0.07 m/s to the side and while turning all 27 tries stopped it within 2.5 s (simulated). A swing of less than about 8 degrees may not be found at all: the hips in a walk to the side have that, and so has a middle leg at 0.02 m/s. A sound robot stays far from this rule: in two sessions of a real one, walking and at rest, the error of a leg joint that stood so still changed by 3.3 degrees at most (recordings of 2026-12-31), and 18 simulated minutes of walking in all directions stopped for nothing. The rule is for legs only: a gripper that has closed on something stands still on purpose. The sum starts anew also when a joint gets the place where it was found as its target | At rest, unless a stop is latched already: no stop. The joint stays where it was pushed, or at its limit, and the warning `joint_pushed` names it until the next movement. While the robot moves: Stop; name the joint; set its target to where a reading of the last round finds it; offer to turn off this joint's motor. A joint led past its limits with `touch` counts from 3 degrees on (10.5), and the quarter does not apply to it: it stands still against its end on purpose |
| At rest, a joint that answers and holds is farther from its target than `blocked_at` | Something moved it: a push, or another program of the control board. Until 1 s after the last such reading the guard sends the targets of all joints again, 30 times a second. To a servo that is only pressed this says nothing new. If the joint does not come back, the row about a blocked joint applies. In the simulator, a walk played by the board turned a standing robot by 6 degrees instead of 59. Never tried on a robot |
| A servo silent 3 times in a row | Stop; name it. When a servo answers again, even after one missed question, its last targets may not have arrived: in a robot at rest a joint farther from its target than `blocked_at` is held where it is found, otherwise its target is sent again. Less than that may be the weight of the robot, which would sink with every lost answer. The board itself says that a servo is silent. An answer that is lost or late, as on a busy computer, counts only when nothing has come from that servo for 1 s. When two or more are silent and motion data has ended too, the servos have probably lost their power and let go, and the board says so only after up to 2 s, or never when it was short: the guard forgets all targets, ends control with `supply_off` and sends nothing until somebody arms again. A shorter loss shows neither in a position nor, once the next target has made the servos hold again, in whether they hold. It interrupts motion data, though, which comes every 9 ms: 0.0145 s was the longest pause among 192,798 samples on a robot. So after a pause of more than 0.015 s, or after a servo was silent, the next round waits some milliseconds until one servo has said that it still holds. If it says no, the same follows as above. If the board says that it is silent while motion data flows again, the next servo is asked, because a sound one leaves a question open now and then; when that one is silent too, the same follows as above; if it alone let go, the guard stops and asks the others. An answer that is lost is asked for again, three times at most: after 45 to 60 ms (calculated) the round goes on, because a Stop or a lie-down may be in it, and the next round asks again. In the simulator no limp servo got a target after a loss of 24 ms or more. After a shorter one the rest of a packet that is on the servo wire already can still reach some, and one below about 10 ms can pass unnoticed. When only some servos lose power, motion data goes on: while they move, that is found only if one of them was asked meanwhile. Never tried on a robot. A lie-down for heat or battery waits, too, until the servos have said whether they hold: limp ones stay limp. A servo that may be somewhere else than its last target gets 0.1 s for its next one, so that it does not jerk. A servo that was told to let go and is silent counts as limp until it says that it holds, or a robot that lies would lie down again and again. If it answers again, it is told once more to let go. |
| A plan missing: one round / two rounds / three rounds | Second target of the last plan / its ending begins / stop latched, "walking program silent", or `own_body` when the last one was refused for that (10.5). This counts only while the robot moves by plans, not while the guard plays a stored list. While it stands without motion connected, nothing is latched and walking is refused |
| Body tilted more than 35 degrees | Stop. Until the body has been level for 2 s, requests to clear the stop, lie down or turn off the motors are refused: on an edge the robot would fall. Clearing then checks first that every servo answers. When the tilt sensor has been silent for 5 s, its last value refuses nothing any more: a person looks, and clearing the stop says that the robot stands level. New walking stays refused, and until then the robot does not lie down merely because nobody is there |
| Board silent for 0.25 s | State "not known", never "stopped". Port present but silent: reopen once. Port gone: look for it every 2 s and open it when it appears. The last targets may not have arrived: they are forgotten, and the next movement begins where the joints are found |
| Servos hold, nobody in control for `lie_down_after` (60 s; the owner may set 10 to 600), no person's stop, not tilted | Sound 2 s ahead, lie down |
| Guard restarted while walking | Section 9.6 |
| The guard is told to end, by a shutdown or a restart of its service | If servos hold: end the lease, play the ending, sound 2 s ahead (5 s after a person's Stop), lie down from the stored list, let go, exit. If all are limp, the supply is off or the board is silent: exit at once. Just after a start it first finds out which of these holds |

**The charge** is worked out by the guard alone, so that everybody shows the same number. One thing follows from it: the warning `battery_warning`, when it is below the owner's setting of that name (10 percent; 5 to 50). The warning ends when the charge has risen 5 points above that, so that it does not come and go under load. It rules nothing: refusing to walk, lying down and switching off use the volts, and no setting changes those. How: [sensors](docs/reference/sensors.md#how-the-charge-is-worked-out).

The robot file alone says what is fitted. A joint without a temperature entry has no temperature rule, and the page shows this as a Caution. An expected part that is missing refuses arming.

Because a missing `motion` latches nothing while the robot stands still, restarting `motion` alone is enough to try a changed gait.

A plain rule such as "5 degrees off for 1 s" would never report a blocked leg at 0.15 m/s, because each part of a step lasts only 0.4 to 0.9 s (calculated). Hence the sum over a cycle.

**Every sound that the guard makes.** The buzzer has one tone at a time and no loudness, so a chime is a run of short notes. Each situation has its own. Up means beginning and down means ending; major is good, minor needs something, and a tritone, the most restless interval, is trouble. The owner chose these six by ear on 2026-12-31. In the order in which they give way to each other, the first before all others:

| Situation | Chime as delivered | Heard | Why it sounds so |
|---|---|---|---|
| `must_lie_down`: a servo is too hot, no temperature is known, or the battery is empty | C7 G6 Eb6 C6 | as often as it fits into the time before the robot lies down: once in 2 s, three times in 5 s. Once with the warning `battery_flat` | slow heavy steps down in minor |
| `something_wrong`: the guard latched a stop by itself. Never for the Stop of a person or a program | F6 B6 F6 B6 F6 B6 | once | a fast tritone: come and look |
| `about_to_move`: every other movement from rest that no page ordered | G6 G6 C7 | 0.5 s ahead, for the assistant 1 s | two equal notes and a jump up, left open |
| `sleep`: nobody was in control for `lie_down_after`, or the guard is told to end | E7 D7 C7 G6 C6 | as often as it fits: once in 2 s, three times in 5 s | down, each note longer than the last, ending at home |
| `battery_low`: the warning `battery_warning` or `battery_low` began | Eb6 C6, Eb6 C6 | when no other chime plays or announces a movement; again after 5 minutes while the warning lasts | a falling minor third: tired, not alarming |
| `ready`: the robot can be used after its computer started | C6 E6 G6 C7 | once | a major chord up to the home note |

- **When the robot is ready.** The guard finds no notes of an earlier guard in `/run`, which is empty after a start of the computer; `web` has connected, and so has the walking program if the robot walks; and arming would not be refused, so board and servos have answered. A stop before that, whatever its cause, ends the wait: such a start has no "ready". A restart of the programs or an update has none either.
- **Rounds.** The guard sends each note in the round in which it is due and never waits for one. A note is not sent into the one before it. A chime gives way only to one further up in the table.
- **A Stop ends a chime that announces a movement**, and so does somebody who takes control in time.
- **The owner's choice.** `[chimes]` in the settings file (13.2) or **Settings**, **Robot** on the page gives any situation another chime, or `"off"`; what is set on the page counts at once. The times before a movement stay the same, also in silence, so a chime may last no longer than the time before its movement, and 3 s where there is none. `sounds = false` silences all.
- **Trying one.** `try_chime` (11.4) plays notes once, when no chime of the robot plays. Any chime of the robot cuts it off.
- **Outside the limits of the buzzer nothing is sent**: 100 to 5000 Hz, 0.03 to 0.99 s a note. The settings are checked for it, the guard checks what it reads, and the driver holds each note within them. A chime that the guard cannot read stays silent, and the robot moves all the same.

How they sound with the rounds of a real robot is not yet heard.

**How long a robot may stand alone.** Standing costs heat. On the first robot an arm servo that strained against a pose warmed by 16 C in 55 s and by 21 C in 172 s (measured 2026-12-31, the first before rule 13 was built), and the worst leg servo by 15 C in the first 50 s after standing up, later by 1 to 2 C in 10 s (measured the same day, standing and walking in turn). So 50 s more than the 10 s of earlier builds cost at most about 15 C in one arm servo and in a leg. The heat rules above hold during all of the time and are not changed by the setting.

| When | Lead time | What it tells people nearby |
|---|---|---|
| The robot lies down by itself: nobody in control, heat, battery, no temperature, end of the guard | 2 s; 5 s after a person's Stop | it moves now though nobody ordered it: hands away |
| A program, ROS or the assistant asks to lie down, or a restarted guard finishes a step | 0.5 s | the same, for a movement that somebody far away or nobody ordered |
| A program or ROS asks to stand up | 0.5 s | a robot that lay still rises |
| First movement of the assistant from rest | 1 s | the same: no person holds a button |
| Flat battery while lying | none | nothing moves: charge it, the computer goes off |

The control board beeps by itself when one of its buttons is pressed and below 9.6 V. The guard cannot turn that off.

### 10.5 How limits are enforced

| Check | Where | On what |
|---|---|---|
| Body speed above the limit: reduced, keeping its direction. Ahead, aside and turning each count as a part of their own limit, and the root of the sum of the squares may be 1 at most: a foot has one speed for all three. A joint or pose part outside its limits, or joint targets that together break a pair limit: refused with `outside_limits`, naming part and range | guard, on the wish | every wish; the answer says what was accepted |
| Belongs to this lease; answers this or the last round | guard, on the plan | every plan |
| Every joint inside its limits, at every point. Not the one that the wish names in `touch`, see below | guard, on the plan | targets and ending |
| Neighboring joints inside their pair limits, for example two hips of the same side | guard, on the plan | as above; written as `a*q1 + b*q2 <= c` in the robot file |
| Speed between points, 3.3 rad/s for the legs | guard, on the plan | interpolated each round |
| Ends at rest, within 0.9 s | guard, on the plan | the ending |
| `done` is believed only when first, second and every way point equal the targets last sent; otherwise the robot counts as moving | guard, on the plan | every plan |
| Arm and gripper keep 5 mm from legs, body and sensors on the whole way, and 25 mm from the legs when the robot walks; else `own_body`, with the part | guard, on the wish | wishes that move arm or gripper, or begin a walk |
| The same, with 2 mm | guard, on the plan and before standing up | every round to the end of the ending; every third round of the way up |
| Position, step size and freshness once more. A joint found outside its limits may only come inside | limiter, just before sending | every single target |
| Packet is on the short list of allowed ones | board driver | every packet |

A plan that fails one check is refused whole and counts as missing. One that is good in itself but came too late to be used is only missing (11.4). If the *limiter* has to change something, that is a fault of ours: it is logged and motion ends.
The commands that write a servo's number, offset or stored limits do not exist in the driver (record [0016](docs/decisions/0016-no-servo-settings-written.md)).

**The arm and the robot's own body.** The guard has every solid of `robot.urdf` as a box (11.2) and measures the gaps between those of arm and gripper and all others. Three rules keep this from trapping the robot. An arm that is too near already, because somebody
pushed it while it was limp, may go anywhere but nearer. Lying down is never checked: it must stay possible, and it folds the arm. Where the arm would be in the way of standing up, that folds it first in the same way. A walk that names no joint of the arm folds an arm that is too near the legs, and is refused only when it asks for that place. Nor is standing up checked with an arm that sank onto the robot while it was limp, because that lifts it (10.3, rule 12). Stop needs no movement. The 25 mm are what a step brings a leg nearer than it stands: at most 24 mm in 60 walks of our gait (calculated).
The boxes of the ROSpider enclose every part of `model.json`: `make_urdf.py` puts them round the parts, and a test cuts every triangle along them. Folded, its arm keeps 9 mm from the body (the box over the top plate); the other stored positions keep 24 mm, all of them more from legs and lidar. The page and `Limb` have stricter rules of their own and find ways round; the guard only refuses.
Not looked at: the floor, which only the page knows, what the gripper holds, and the arm against itself. One look compares some ten pairs of boxes, a plan at most a few hundred; a test counts them. That stays so with many boxes, because a ball round all boxes of a link tells first which links are near.

**A joint that touches its own metal.** To find out whether a horn sits on the right tooth, a joint has to go where its metal ends it, past its limits. A wish that moves one `leg` may name one of the three joints in `touch`. For that joint alone, and only as long as every wish names it:

| Rule | Value | Who sees to it |
|---|---|---|
| Which joints | those with `ends` in the robot file: every knee on both sides, the corner hips away from the middle leg | guard, on the wish |
| How far | past every limit in force, also a calibrated one, up to `ends` and 0.34 rad more (one tooth of the horn, and 5 degrees), but no farther than the servo's own stored range. While that is not read: nowhere. Pair limits stay | guard, on wish and plan, and limiter |
| How fast, outward past the limit | 10 degrees a second | guard, on the plan |
| How far ahead of its last reading, outward | the gait keeps to 6 degrees; more than 8, or no reading, is refused with `too_far_ahead`. Coming back is always allowed | both |
| How it ends | the ending leads it no farther out (guard); `legged` puts it back to its last reading, so nothing presses after a Stop, silence, heat or a crash | both |

As soon as no wish names it, it may only come back, and it may take its time: the walking program brings the leg home first, and until it is inside its limits no other joint can be named (`busy`). Past its limits it counts as blocked (10.4) from 3 degrees behind its target on, not from `blocked_at`: a servo may give all its force there already. So whoever goes on pressing is stopped after about a step cycle. Less than 3 degrees behind nothing ends it but heat; how hard a servo presses then, nobody has measured. A guard that was ended hard during a touch takes the pressure off when the motors are turned on the next time, not before.

**The ranges are built in.** All 18 leg servos store the full range as their own limit (measured), so the limits in the robot file are the only ones. That file says which numbers were seen on a robot and which come from drawings or calculation. Zero points are those that the
corrections stored in the servos give. So a robot stands and walks without a calibration (record [0021](docs/decisions/0021-calibration-is-optional.md)).

**The rule for a tilted body works without a calibration.** The reading of the sensor is then used as it comes. On the one robot tried it read 2.3 degrees at rest on a box, turn rates included, and nobody knows how level the box was. So on that robot the stop at 35 degrees (10.4) comes at 33 to 37 degrees if the box was level.
What another robot's sensor reads is not known. The limit stays the same: the outermost pose of the body is 12 degrees from level, which leaves room for an error of 20 degrees before a stop comes for nothing. A stop that comes late by a few degrees is accepted.

**Setting level is for repairs**: after the control board was replaced, or for a more exact tilt reading. The page takes the rest values of the tilt sensor on level ground, with a stop latched and the motors off, so no program can arm meanwhile.
`web` writes them to `calibration.toml`; they count from the next start. Values that are more than 10 degrees from level are refused: measured on a slope, they would move the 35 degrees of 10.4 by as much. So are turn rates of more than 0.35 rad/s: the robot moved meanwhile. The judged tilt is off by about half a second of a wrong rate, so one that just passes moves the 35 degrees by up to another 10. `web`, the settings check and the guard all refuse both.

**Nobody measures joints by hand.** Until 2026-12-31 the owner could turn every joint to both ends and into a drawn pose on the page. That gained one degree at most, could only narrow the ranges, and looked like a step somebody must take. The self-check (below) stores what it finds by itself, and ranges and zero points measured
on a terminal (`tests/robot/first_contact.py`) can still stand in `calibration.toml`, for single joints or all. They count only inside the ranges of the robot file; a zero point further from it than the tolerance named there (0.02 rad, and 0.26 for a knee, where a horn may sit one tooth off) is refused, because a wrong one would
move the real limits. A file that is damaged, so that it cannot be read or does not even begin with its format, counts as none, and the system check names it (record [0024](docs/decisions/0024-the-power-switch-is-the-way-off.md)). A wrong entry in a readable one, for one joint or for the tilt sensor, is not used either, and named in `ignored` (13.2). A range that leaves nothing of the owner's limits, or no room for a stored motion, is left out alone; the zero point beside it counts. Nothing with such an entry can be stored, and **Set level** names the mistake: writing the file anew would lose what the owner put there.

For each such joint the file also holds the offset stored in its servo. At start the guard compares the offsets; where one differs, the warning `servo_exchanged` names the joint. That forbids nothing: the old values stay in force, and they move the zero point by 0.02 rad at most, that of a knee by 0.26, and the range only inward. This catches most exchanged servos. Without such joints nothing is compared. As soon as such a robot lies with its motors off and nobody in control, `web` deletes the entries of that joint, also from `calibration-before.toml`, restarts the programs, and the screen **Check servos** asks for a new check.

**The self-check of the servos** (record [0028](docs/decisions/0028-the-robot-measures-its-joints-and-stores-what-two-ends-prove.md)) needs no hands. `selfcheck` runs inside `web`, but moves the robot as an ordinary program: its own connection of the kind `program`, the lease, wishes, `stand` and `lie_down`. So every rule of the guard holds, and pages see who is in control. Each joint turns through its whole range where nothing else is near, a leg only while the robot stands on the other five: outward at 0.35 rad/s, and the last 20 degrees before a drawn end of its own at 10 degrees/s, with `touch`. Its end is where two readings running are 3 degrees behind the target of 0.1 s before; then it goes back 2 degrees at once, and three touches must agree within 1 degree. After every two legs the robot lies without force for 30 s. It adds rules of its own, all stricter: on the free way it turns back when a joint is 6 degrees behind,
and it sends a Stop when the body tilts by 8 degrees while a leg moves or a foot finds no floor. It ends by lying down when a servo is warm or silent. Nothing moves for long unwatched: the screen **Check servos** asks once a second for the progress, and a hidden page does not ask. After 5 s without a question the movement under way, a few seconds long, is the last; the robot holds still before the next one, with all rules of the guard in force. When a page asks again it goes on; after a minute it ends and lies down. So a glance at another tab costs nothing. After a rest the motors go on again only when a page looks. When legs or arm are out of place it asks for `stand` first and ends that with an empty wish as soon as the folding is over (`playing` changes to `stand`): so the lists of the guard fold them, and it has none of its own. Its report is `/var/lib/hexodus/web/self-check.json`, written in one step: for each servo how far it turned, where its ends are and are drawn, where something held it, and what was set.

**What it stores.** Only after a check that nothing ended, and only for legs (`selfcheck/ranges.py` judges, `settings/found.py` stores): the zero point of a knee both of whose ends lie off to the same side by the same amount, 2 to 14.4 degrees, when the zero point, with what is stored already, is then no more than a tooth; and a narrower limit where something held a joint inside its range at the same place in two checks running. All else is only said. Then `web` asks the update service for `restart`, because settings count from a start; where it is refused, the report says so. Before the first such change the joints are copied to `calibration-before.toml`. `POST self-check/undo` puts them back with the motors off, leaves `[tilt]` alone, deletes the copy and restarts.

**In small steps, for a first trial:** `python -m hexodus_robot.selfcheck --joints lf_lower --touches 1 --past 3` turns only the named joints, touches less often, sends none farther than so many degrees past its drawn end, prints where each ended and its lowest voltage, and stores nothing. It needs the account of `web`; Ctrl-C lays the robot down.

### 10.6 What stays unsafe

[`SAFETY.md`](SAFETY.md) begins with this list, in words for owners. Change both together.

- **The computer loses power, or hangs where no hardware watchdog works: nothing in software can act.** The servos hold their last targets until they get too hot or the battery is
  empty. Then the robot drops. The control board has no time limit of its own (read in the published firmware, not provoked).
- The control board can hang; only its reset button brings it back.
- The power switch is the only hardware stop and the ordinary way to switch off, at any moment (record [0024](docs/decisions/0024-the-power-switch-is-the-way-off.md)). It drops a standing robot. Shutting the computer down lowers the drain on the battery; only the switch ends it.
- Stop makes servos hold. A trapped hand stays trapped until somebody turns off the motors.
- The robot does not see table edges, stairs or anything behind it.
- The guard proves that a plan stays within limits and ends at rest. That all feet are then on the floor, and that the robot keeps its balance, is the duty of the gait; it is tested, not checked by the guard.
- Packets carry an 8-bit checksum: about 1 in 256 randomly damaged packets passes (calculated). The next round corrects it.

---

## 11. Inner interfaces

These are for people who work on the stack. They may change between minor versions. Two are public but experimental until 1.0: the class `Body` of an own gait (11.5) and the compute interface (11.7). The commands of `web.sock` and the request and answer lines of the sensor sockets are public in the form in which the web interface offers them (12.3).

### 11.1 Device driver: between limiter and control board

One driver per control board, compiled into the guard. It owns the *timing* of its wire, because another board has another wire
(record [0007](docs/decisions/0007-driver-owns-the-wire-plan.md)). The guard asks for a round; how many readings fit is the driver's business.

```cpp
enum class What { position, temperature, voltage, holding, offset, switch_off, limits };  // the last three are read after a start

struct Reading {                                   // the driver delivers these when they arrive, each as an event
  JointIndex joint;
  What what;
  std::optional<double> value;                     // empty: the servo did not answer
  Time taken;                                      // seconds, from a clock that never jumps
  double high;                                     // of `limits`: the upper one; `value` is the lower one
};
using ReadOrder = std::vector<Wanted>;             // joint and What, most urgent first
enum class Supply { on, off, not_known };          // servo supply, an event like the others

class BoardDriver {
 public:
  virtual int  fd() const = 0;                     // the guard's loop waits on it
  virtual Time deadline() const = 0;               // when on_data must be called even without data
  virtual bool open(std::string& why_not) = 0;     // must not move, reset or release anything
  virtual void close() = 0;
  virtual bool on_data(EventSink& out) = 0;        // readings, IMU, battery, supply, buttons, faults; false: the port has gone
  // One round: send targets, then read as much as fits, most urgent first.
  virtual void begin_round(const SafeTargets& targets, const ReadOrder& wanted) = 0;
  virtual void brake(const SafeTargets& targets) = 0;      // send now, ahead of everything not yet sent
  virtual void let_go(const JointSet& joints, const LimpPermit& permit) = 0;
  virtual void forget(const JointSet& joints) = 0;         // may be limp: send them their next target even if it is the last one
  virtual void sound(Sound sound) = 0;
  virtual void show(std::string_view line1, std::string_view line2) = 0;
};
```

Rules every driver obeys, checked by the tests of the ROSpider driver:

- No call waits. No call sends a move except `begin_round` and `brake`. An empty `SafeTargets` sends no move.
- `open` sends nothing that moves. For the ROSpider board both serial control lines are switched off **in one system call**: one line on and the other off is
  the board's reset (read in the schematic). Linux switches both on when a port is opened, so there is a short moment nobody can remove; trial 2 looks at its effect.
- Readings are sent one after another, each after the last answer, so Stop never waits behind a row of them.
- **Backlog brake.** New moves are held back until the last reading of the round before has been answered. The board works in order, so an answer proves
  that earlier moves were carried out (read in the published firmware; trial 1). At most one round can wait in the board. A round that is
  short of time drops a reading before it skips moves. A set of targets that is replaced while it waits, by the next round or by a Stop, never leaves; the next one then gets the time of as many rounds, up to 100 ms, so no joint is asked to go faster. An answer that is lost holds moves back for its own time only, about 15 ms: a robot that froze in mid-step would make up the whole way in one jump
  when answers return. So while every answer is lost, moves go out without proof, until the guard stops the robot after a little more than 1 s (10.4).
- **One press of button K1 is one Stop**, whichever of its reports arrives first: pressed, held, released or click.
- **A battery report above 20 V is dropped**, like such a report of a servo: no pack for these servos gives that, and one damaged report would lift the lock of an empty battery.
- **`supply` is worked out here**, because the signs differ from board to board. On the ROSpider, about 3.4 V without IMU data means that the board runs from USB alone.
- `velocity` is reserved, not built. A wheel cannot "hold its last target": its safe value is zero, and its board needs a time limit of its own. The type exists now so that a wheeled
  robot does not change this interface.

### 11.2 Robot description

One folder per robot: `robots/<name>/`. `robot.toml` is the truth for the software; `robot.urdf` (the usual format for a robot's shape) serves drawing and ROS. A test compares joint names,
limits and lengths of both, and that every pose list stands on level feet.

```toml
# robots/rospider/robot.toml, shortened
format = 1
name = "rospider"
title = "ROSpider"
driver = "rospider_board"
motion = "legged"                    # which body model in motion/. Left out: the robot stands and lies, but does not walk
rounds_per_second = 30               # read by guard, driver, motion and simulator

[device.board]                       # what is attached; the board file says what its ports are called
usb = "1a86:55d4"
imu_axes = ["y", "-x", "z"]          # x, y, z of the body in the axes of the sensor
[device.lidar]
port = "header-serial"

[[joint]]
name = "lf_hip"                      # left front; also lm lr rf rm rr
title = "Left front hip"
number = 5                           # as printed on the servo, for people
kind = "position"
wire = { servo = 5, zero_count = 500, direction = -1 }    # only the driver and the simulator read this
limits = [-0.6, 0.6]                 # radians
ends = { low = -0.9 }                # radians beyond the limits: where the joint's own metal ends it, by the drawing. Default: none known
speed = 3.3                          # rad/s
group = "legs"
temperature = { warn = 70.0, lie_down = 80.0 }
words = ["forward", "back"]          # directions of smaller and larger angles, for people

[[joint]]
name = "gripper"
title = "Gripper"
number = 24
kind = "position"
wire = { servo = 24, zero_count = 500, direction = 1, stored_low = 380, stored_high = 800 }  # the last two, the limits stored in the servo, only for the simulator. Default: 0 and 1000
limits = [-0.5, 0.71]
speed = 2.0
group = "gripper"
direct = true                        # may stand in a wish. Default: false
keep_within = 0.10                   # radians, see 10.3. Default: 0.02
# blocked_at = 0.087                 # radians of mean error, see 10.4. The default
# zero_within = 0.02                 # how far a calibration may move the zero point. The default; knees have 0.26, a horn on the next tooth
gripper = { closed = -0.5, open = 0.71, squeeze = 0.07 }   # the angles of 0 and 100 percent open
temperature = { warn = 55.0, lie_down = 65.0 }

[[pair_limit]]                       # neighboring hips may not close on each other
joints = ["lf_hip", "lm_hip"]
factors = [1.0, -1.0]
max = 0.9

[[leg]]
name = "lf"
title = "Left front"
joints = ["lf_hip", "lf_upper", "lf_lower"]
hip_at = [0.0932, 0.051, 0.0012]
lengths = [0.0450, 0.0771, 0.1246]
zero = [0.7854, -0.3890, -1.4914]    # where the three links point while the joints are at 0

[body]
outline = [[0.111, 0.040], [0.111, -0.040], [-0.112, 0.0]]     # seen from above, for drawings
max_ending = 0.9
step_cycle = 2.4                     # seconds of the slowest gait, for the rule of blocked joints
max_tilt = 0.61
# posture_within = 0.35              # radians a leg joint may be off a stored posture and still count as in it. The default
max_speed = { x = 0.15, y = 0.10, turn = 0.5 }                 # both only with motion
pose = { height = [0.060, 0.125], roll = [-0.15, 0.15], pitch = [-0.15, 0.15] }   # lowest, highest

[[gait]]                             # one that a walk may ask for by name (11.4); only with motion
name = "wave"
title = "Wave"
text = "One foot in the air at a time, from the rear leg to the front leg: the steadiest gait and the slowest."
max_speed = { x = 0.03, y = 0.02, turn = 0.14 }

[[pose_list.lie_down]]               # played by the guard, without motion. Feet elsewhere step to where the first pose has them, see 10.3
seconds = 1.2                        # at least; longer when a joint would exceed its speed, or an arm joint half of its speed
joints = { "*_upper" = 0.760, "*_lower" = -0.677 }   # a joint not named keeps its position
# also pose_list.stand, pose_list.rest_limb: for a hot servo of the arm alone, and at the end of standing up;
# and pose_list.raise_limb: before rest_limb, when the arm lies elsewhere

[limb_pose]                          # named poses for page and programs
straight_up = { limb_yaw = 0.0, limb_shoulder = 0.0, limb_elbow = 0.0, limb_wrist = 0.0, limb_roll = 0.0 }
reach_down = { limb_yaw = 0.0, limb_shoulder = -0.704, limb_elbow = -1.258, limb_wrist = -1.179, limb_roll = 0.0 }

[limb_pose_title]                    # what people read. Default: the name in words, "Straight up"
carry = "Fold"

[[sensor]]
name = "scan"
title = "Lidar"
kinds = ["scan"]
socket = "lidar.sock"
frame = "lidar_link"
rate = 10.0
blind = [[2.094, 4.189]]             # radians, counterclockwise from ahead: hidden by the robot itself

[[sensor]]
name = "camera"
title = "Camera"
kinds = ["color", "gray", "depth", "features"]
socket = "camera.sock"
frame = "camera_color"
rate = 10.0

[power.lipo-3s]                      # chosen by `power` in the settings. Volts, see 10.4
battery = true
refuse_walk = 10.0
lie_down = 9.6
unlock = 11.1
power_off = 9.3
charge = [[9.6, 0], [11.52, 53], [12.6, 100]]  # shortened: volts at rest -> percent, from 0 at lie_down
drop = { holding = 0.15, walking = 0.40 }       # volts lost under load; both may be left out
[power.bench-supply]
battery = false

[texts]                              # where to find things, in words
stop_button = "Button K1 on the control board"
```

- **The body's axes.** x forward, y left, z up; the origin `base_link` is the middle between the two middle hips, at the height of the hip joints. The `height` of a pose is the distance from the floor to this origin.
- **A leg** is described so that one formula holds for every robot with three joints per leg. With the joint angles a, b, c: `direction = zero[0] + a`, `upper = zero[1] + b`, `lower = zero[2] + b + c`; the foot is `reach = lengths[0] + lengths[1]*cos(upper) + lengths[2]*cos(lower)` away from the hip in that direction
  and `lengths[1]*sin(upper) + lengths[2]*sin(lower)` above it. So a larger hip angle turns the leg counterclockwise seen from above, a larger upper angle raises the knee, and a larger lower angle swings the foot outward, on both sides of the body.
- **IMU samples** in all our messages are already turned into the body's axes: rad/s and m/s2, +9.8 on z at rest. They are not corrected by the calibration of the tilt sensor, so a new calibration can be taken from them. The `tilt` in the state is corrected, and page and rules use that one.
- **`frame` names a link of `robot.urdf`; that file alone says where the link sits and what it hangs on.**
- **`direct`**: the guard refuses a joint without it in a wish, with `not_supported`. Leg joints have none; they are moved only by a gait. Allowing them later means this one value and code in motion.
- **The open end of a gripper** is where it stays whole, not where its servo ends. The gears of the ROSpider's two fingers can part beyond 48 degrees, 700 counts of servo 24 (calculated from the maker's drawings, not tried); its servo would go on to 72. So `open` is 40.7 degrees: what `keep_within` and `zero_within` allow stays below 48 as well.
- **`squeeze`** is how far the closed gripper presses on what it holds (11.5). It must be smaller than the tolerance of the rule for blocked joints and than `keep_within`.

**What the guard reads.** `python -m hexodus_robot.robotfile compile` checks `robot.toml` and writes `robot.json` beside it: the same names and structure as JSON, every default filled in, optional parts that are not there left out, and `*` in pose lists written out into joint names. The copy is kept in the repository, and a test fails when it is not current. So the guard needs no second file parser,
and what a release contains cannot be loosened later. The guard refuses to start with a file it cannot read, and ignores `title`, `words`, `texts`, `outline`, `limb_pose` and `sensor`.
For a robot with `direct` joints the compiler adds `shape` from `robot.urdf`: each link that a joint moves, where it hangs, and its solids as boxes with the name of the leg or sensor they belong to (10.5). Links with only a mesh are left out. So the file is compiled again after a change of the drawing.

### 11.3 The core in C++

```cpp
class Authority {                       // who drives; no clock inside, time is passed in
 public:
  const Holder& give(ClientNumber, const Party&, Time now);
  void wish(Time now, Time seen);       // seen: when the round began that the sender had seen
  std::string_view over(Time now, bool moving) const;      // why the lease is over now, or nothing
  bool end(std::string_view reason, const std::optional<Party>& by, Time now);
};

class Player {                          // plans, endings, pose lists
 public:
  std::optional<PlanFault> accept(Plan, RoundNumber now, std::optional<RoundNumber> end_by);
  Used next(RoundNumber round);         // by position in the list, not by clock
  void begin_ending();
};

class Limiter {                         // the only maker of SafeTargets
 public:
  SafeTargets check(const Targets&, const Health&, RoundNumber now, JointSet& changed);
};

class Core : public EventSink {         // the rounds, the rules of 10.4 and the state machine of section 10
 public:
  void lines(std::span<const std::pair<ClientNumber, std::string>>, Time now);  // every Stop among them first
  Time next() const;                    // when step() must be called at the latest
  void step(Time now);
};
```

- None of these classes reads a clock, a file or a socket. Tests pass in time and events, so a day of heat passes in milliseconds. The program reads the time and waits in exactly one function.
- `way_down()` puts the steps of 10.3, rule 11, before the stored list; the player then plays one list like any other.
- The player goes through a plan **by position, not by clock**. After a pause of the computer it continues where it was and does not jump ahead.
- After start-up the guard allocates no memory that grows, writes to no disk, and takes no lock. Log lines go to a pipe that never blocks; dropped lines are counted.

### 11.4 Local sockets

The guard's five lie in `/run/hexodus/guard/`; those of the sensor programs in 11.6. All are Unix *stream* sockets, because SSH can forward those. A message is **one JSON object on one line**: to the guard at most 4 KiB, from the guard at most 64 KiB. The format is defined once, as
Pydantic models, and exported as JSON Schema; the C++ reader is tested with the same good and bad examples (record [0005](docs/decisions/0005-local-sockets-with-json-lines.md)). The first message in each direction is `hello`.

**Rules for every message.**

- `t` names the type. Every message to the guard and into `live` carries `"v":1`. Every message from the guard carries `now`.
- **Commands are read strictly**: an unknown field, a missing field, null, a whole number given as `1.0` or `"1"`, a number that is not finite, a text with control characters, or a value outside its range is `bad_message`. A command that exists but not on this socket, or not for this kind of client, is `not_allowed`. Readers of the guard's messages ignore fields and events they do not know.
- **`stop` is the exception: it is obeyed whatever else is wrong in its message**, on `web.sock`, `ros.sock` and `watch.sock`, and with or without a `v`. The other two sockets know no `stop`: the update service has no need of one, and a walking program that finds a fault sends no more plans, which stops a moving robot after three rounds. What cannot be read is left out, and a reason is cut to 200 characters, with a space for each that cannot be printed. A robot older than a client, or a program that puts the text of an error into the reason, must not lose a Stop. Only a line that is no JSON, or longer than 4 KiB on a local socket (64 KiB on `live`), is no Stop.
- **A field that does not apply is left out, never null.** Only inside arrays null stands for "not known".
- `id` is optional and chosen by the sender. A command with an `id` gets exactly one `result` with the same `id`. Without one, only a refusal is answered.
- A line that is too long is answered with `bad_message`, and the connection is closed. So is a connection that has not said `hello` within 5 s, except that `stop` is obeyed before `hello`. A 17th connection gets `busy` and is closed. On `ros.sock` so does a 13th program when it says `hello`, so that programs always leave room for the bridge.
- `contracts/examples/` holds good and bad examples of every message, each with the error expected.

| Socket | Who may connect | In | Out |
|---|---|---|---|
| `web.sock` | account of `web` | take, release, keep, allow_assistant, end_permission, arm, wish, stand, lie_down, motors_off, clear_stop (the answer carries a new lease), stop, show | hello, round, state, event, result |
| `ros.sock` | account of `ros-bridge`, the owner's programs in the group `hexodus-ros`, owner | take, release, keep, arm, wish, stand, lie_down, stop | same |
| `service.sock` | administrator, for the update service | lock: refuse arming until this connection closes or the guard restarts; granted only when every servo is known to be limp, or was told to let go and is silent, or the servo supply is off | hello, result |
| `watch.sock` | group `hexodus-watch` | stop | same as `web.sock` |
| `motion.sock` | account of `motion` | plan | hello, round, result (only for a line that is no plan) |

```json
{"t":"wish","v":1,"id":812,"lease":"7f3a91","seen":88213,"velocity":[0.10,0.0,0.0],"pose":{"height":0.09,"roll":0.0,"pitch":0.0},"joints":{"limb_yaw":0.3,"gripper":0.1},"within":0.1}
{"t":"result","now":5123.930,"id":812,"ok":true,"velocity":[0.10,0.0,0.0]}
{"t":"keep","v":1,"lease":"7f3a91","seen":88213}
{"t":"result","now":5123.930,"id":812,"ok":false,"error":"held_by_other","holder":{"kind":"page","name":"Desktop","client":3,"since":5000.5}}
{"t":"event","round":88240,"now":5123.922,"what":"stopped","by":{"kind":"page","name":"Laptop"},"reason":"page_stop"}
{"t":"plan","v":1,"for":88216,"lease":"7f3a91","q1":[0.12],"q2":[0.13],"ending":[{"s":0.10,"q":[0.14]},{"s":0.35,"q":[0.10]}],"velocity_estimate":[0.09,0.0,0.0],"done":false,"gripped":false}
```

`recorder.sock` of the recorder is not among them. The account of `web` alone may ask there: `list`, `picture`, `video`, `end_video`, `video_state`, `recording`, `end_recording`, `recording_state`, `delete`. One question, one answer, `done` or `refused`, and the connection ends. The recorder checks the account at the other end.

(Real plans have one number per joint, in the order that `hello` gives.) `for` is the round in which `q1` is to be sent: the round answered plus one.

**Commands and what they carry**, besides `t`, `v` and `id`. A question mark means "may be left out".

| Command | Fields |
|---|---|
| `hello` | `name`?, `state`? (true: send the state; default true). On `web.sock` also `kind`? (`page`, `program`, `assistant`). Without a kind that connection speaks for nobody and may send only `stop`, `end_permission` and `show` |
| `take` | `seen`, `from_other`? (page), `name`? (a new name for this connection; not for page and assistant). The result carries `lease`, after settling if somebody else had it |
| `release`; `keep`, `stand` | `lease`; `lease`, `seen` |
| `arm` | `lease`, `seen` |
| `wish` | `lease`, `seen`, `velocity`?, `pose`?, `joints`?, `within`?, `until`?, `leg`?, `touch`? |
| `lie_down` | `seen`, `lease`? (a page may leave it out when nobody is in control) |
| `motors_off` | `seen`, `joints`?, `code`?. Without `code` the result gives `code`, `joints` and `drops` (whether the body will fall), and nothing happens |
| `clear_stop` | `seen`. The result carries a new `lease` |
| `allow_assistant`; `end_permission`; `lock` | `seen`, `client`; nothing; nothing |
| `stop` | `reason`?; on `web.sock` also `by`?, for a Stop that came over HTTP |
| `try_chime` | `notes`: a list of [when it begins, hertz, seconds]; plays them once. Only `web` may, for a signed-in page. `not_supported` with `sounds = false`, `busy` while a chime of the robot plays |
| `chime` | `name` and `notes`, as above, or none for silence: another chime for a situation. Only `web` may, when the owner has chosen it on the page. It counts at once and until the guard ends, and a chime that plays is played to its end; `web` tells it again to each guard that starts. `not_supported` with `sounds = false` |
| `lie_down_after` | `seconds`, 10 to 600: how long the robot stands with nobody in control. Only `web` may, when the owner has set it on the page. It counts at once and until the guard ends; `web` tells it again to each guard that starts. A time that is over already still leaves the 2 seconds of the melody |
| `show` | `text`: at most 18 ASCII characters for the second line of the robot's display. The guard writes the first line, the state, itself, and clears the second when this connection closes |
| `plan` | `for`, `lease`, `q1`, `q2`, `ending`, `velocity_estimate`, `done`, `gripped`?, `walked`?, `walking`? |

- **Who speaks.** On `ros.sock` the client says in `hello` whether it is `ros` or a `program`; left out, it is `ros`. Both may do exactly the same: the kind is for the sentence "program nav2 is in control" and for the 12 places that programs have. On `watch.sock` the kind is `program`. Where a name is left out, the kind stands for it.
- **When the result comes.** At once, when the command is accepted; how a movement goes on is told by the state and by events. Four wait: `take`, until a former holder's movement has settled; `arm`, `clear_stop` and `lie_down` with limp servos, until all joints have answered; `allow_assistant`, which does everything in one step: it ends any lease, arms and hands the new lease to the assistant, and is refused for the same reasons as `arm`.

**Answers.** `hello` gives `v`, `boot`, `round`, `round_seconds`, `release`, `robot`, `client`, `joints` (the order of all arrays), `offsets` and `stored_limits`: the lowest and the highest angle that each servo has stored, `null` until it is read. Who said `hello` before that hears both in the event `offsets`. Every round each connection gets either `state` or, when it asked for no state, the short message `round` with the number alone.
A `result` that says `ok: false` carries `error` and, where they apply, `part` and `allowed` (`outside_limits`), `holder` (`held_by_other`), `reason` and `by` (`no_lease`, `stopped`). `reason` is a code when guard, button or web program chose it, and free text when a person or program sent it with a Stop.

**Codes.** `client/src/hexodus/codes.py` is the one table of error codes, reasons, warnings, events and failed plan checks, each with a plain sentence, of which warnings are serious, and of what a client is called in a sentence. No program has such a table of its own; `tests/test_one_source.py` looks for one. `contracts/errors.json` is its copy for page and programs, `contracts/errors.hpp` that for C++.

**Why a command is refused**, where the code does not say it by itself. The order is that of the checks: the first that applies is the answer.

| Situation | Code |
|---|---|
| Not for this kind of client; `take` by the assistant without permission; `allow_assistant` for a client that is no assistant | `not_allowed` |
| `state` is `not_known`: everything but `stop`, `release` and `end_permission` | `board_not_known` |
| A stop is latched: `take`, `arm`, `stand`, `wish`, `allow_assistant` | `stopped` |
| No stop is latched: `clear_stop`, `motors_off` | `not_stopped` |
| Settling, a stored motion, another `take` that waits, or a lock of the update service (`arm`) | `busy` |
| `motors_off` with a code that is older than 60 s, or given in another state | `too_old` |
| The settings hold a mistake, or are looser than the robot file | `settings_refused` |
| The robot has no such joint or action | `not_supported`, with `part` |
| An expected part does not answer (`arm`); no tilt data, or no temperature of a servo for 5 s (`walk`) | `part_missing`, with `part` where it is a joint |
| `motion` is not connected: `walk`, `pose`, `joints` | `motion_missing` |
| A servo is above its lower limit (`walk`), or locked after heat (everything that moves) | `locked_hot`, with `part` |
| Battery below the limit for walking (`walk`), or locked after it was empty (everything that moves) | `locked_battery` |
| `lock` while a servo holds, or while that is not known | `motors_on` |
| A joint without force does not come to rest within 3 s (`arm`, `lie_down`, `allow_assistant`) | `joint_moving`, with `part` |

**One wish covers the whole robot** (record [0019](docs/decisions/0019-one-wish-for-the-whole-robot.md)). Every part is optional. A missing `velocity` means zero; a missing joint or part of `pose` keeps its last target. The gripper is a joint.
Arming forgets the targets of earlier wishes, so an old movement never comes back. From then on a joint not named keeps the target that arming gave it (10.3, rule 2), and a part of the pose not named stays as the body has it.
`within` (0.033 to 0.5 s, default 0.1) is the time in which motion brings the joints to their targets, in a straight line and never faster than a joint's own speed.

**A walk with an end of its own** is a wish with `until`: `{"number":7,"unit":"meters","amount":0.5}`. The unit is `meters` (length of the way), `radians` (angle turned) or `steps` (in one step every leg moves once); the amount is above 0, and the direction is that of `velocity`. The walking program ends the walk there (11.5). The guard passes `until` on, and `walked` back in the state: `number`, `gone` in the same unit, `reached`, `done` once the feet are at rest, and `by`: `lidar` when the way was measured, `steps` when it was calculated.
The client repeats the wish as for every walk until it reads `done` with its number, so silence, lease, Stop and all limits hold unchanged. A new walk has a new number; the same number goes on with the walk before. Then the client sends a wish without `until`.

**A walk with a gait of its own** is a wish with `gait`: `wave`, `ripple` or `tripod`, those of the robot file. Without it the walking program chooses by the speed, as ever. The guard slows the speed down to what this gait can do, and the answer's `velocity` says so; it passes the name on, also in the state. A name that the robot does not have, and any name while an own walking program walks, is refused with `not_supported`, part `gait`. The gait may change with every wish.

`leg` names the three joints of one leg, with their angles: that leg moves alone and slowly while the others stand. It is for the self-check. It follows the rules of a pose (the robot must stand), and its angles the limits of joints and of pairs; together with a speed it is refused with `not_supported`. Unlike a pose it is not kept: as soon as a wish does not name it, or no wish comes, the foot goes back to where it stood.
One of the three joints may stand in `touch` as well, beside `leg`: that one may pass its limits, slowly, to find its own metal (10.5). One that has no such end, or whose servo has not told its range, is refused with `not_supported`, part `touch`.
Every plan on the way is checked as ever. Near the place where the foot stood, each ends with six feet on the floor, so silence and Stop put it down within a second. From farther away than 0.9 s reach (about 1.3 rad), the ending leaves the leg in the air where it is: with the next wish it comes back before anything else happens, and after a Stop the guard sets it down before the robot walks or lies down (10.3). `legged` leads a leg that far only where its foot is at least 2 cm up and finds a way back that stays off the floor; elsewhere it stops short. `legged` sends such a foot at most 4 cm below the floor; what presses too long is stopped as a blocked joint. An own gait may ignore `leg`; then nothing moves.

**A path never crosses a socket to the guard.** Whoever sends it steps through it and sends, 10 to 30 times a second, the point that lies `within` ahead. So silence stops a path like everything else.

**One connection for each client.**

- The Python library and all our programs in Python use one piece of code for it, `hexodus/wire/connection.py`. Exceptions: the walking program, which must not wait for an event loop; the judge of the simulator; and the host's trial of a new release, which runs without our packages. It sends at most 7 messages in a round and, beside them, 3 Stops, which do not wait for the others; what comes faster waits for its turn. Without a line for 2 s it takes the guard for hung.
- `web` opens one connection to the guard for each `live` connection, says once at the start who is speaking (kind and name), and closes it when `live` closes. So lease, message limit and disconnection apply to each client alone.
- One further connection is opened first and kept: it delivers the state that `web` shares among its viewers, and carries Stop from HTTP. On the others the state is switched off in the first message. At most 16 connections.
- The bridge is one client and has one connection.
- `kind` is one of `page`, `program`, `ros`, `assistant`, `button`, `guard`. `name` is the computer or the program, never a person. A name has at most 40 and a reason at most 200 printable characters, without line breaks; others are refused, but for the reason of a Stop. The page shows the kind before the name of everything that is not a page.
- **Permission for the assistant.** `hello` gives each connection a `client` number. `allow_assistant` names that of the assistant, and the guard gives the new lease to that connection in an event. `web` sends `end_permission` 3 s after the last visible page is gone.

**One clock in all messages.**

- Every message from the guard and from a sensor carries `now`, seconds of the robot's never-jumping clock at sending. Everything measured carries `taken` on the same clock, IMU samples included. Age is `now` minus `taken`.
- `hello` carries `boot`, taken from `/proc/sys/kernel/random/boot_id`, so that times of two starts are never compared.
- A receiver on another computer keeps the smallest difference seen between its own clock and `now`, and converts with it.

**State** says what the robot does and what it can do now:

- `status` (`watching`, `ready`, `moving`, `settling`, `stopped`, `lying_down`, `not_known`), `force`, `posture`, `supply`; `tilt`, roll and pitch as the guard judges them; `playing` while a stored motion runs; `holder`; `last_end` (why the holder before lost control); `permission`; `last_stop`; `warnings` with code, joint and value; `battery` with `voltage`, `judged` (mean of 10 s) and `charge` (percent, about; left out while it is not known); the new IMU samples; the `wish` in force; the `gamepad`.
- `lie_down_in`: seconds until the robot lies down by itself.
- Values per joint, as arrays in the order that `hello` gives: `commanded`, `measured`, `taken`, `temperature`, `voltage`, `health_taken`, `holding`. Limits and targets use angles corrected by the calibration, everywhere outside the driver.
- `gripped`: the gripper holds something, as motion last reported it; false when it is limp.
- `moved`: `[x, y, turn]` since the guard started, summed from `velocity_estimate`.
- `walked`: how far the last walk with `until` is, as the walking program says; absent before the first one.
- `walking`: only while the robot walks. Its `velocity` is the speed that the gait walks up to: that of `wish`, or less where the legs cannot do it. An own gait may leave it out.
- `cannot`: a map from an action refused now to its error code, for example `{"stand":"locked_hot"}`, filled by the same function that refuses the command. The actions are `arm`, `walk`, `pose`, `joints`, `stand`, `lie_down`, `motors_off`, `clear_stop` and `lock`. It is answered as for a client that is in control and has armed, so `no_lease`, `held_by_other` and `not_armed` never stand here; the holder says that. Python package, ROS and the assistant's tools leave out `motors_off`, `clear_stop` and `lock`, because they may not ask for these at any time.
- `counters`: rounds late, longest round, plans missed, how often a movement was held up, plans refused, readings failed, bad checksums, messages skipped. `held_up` counts two missed plans in a row: a walk brakes then, and starts again gently with the next plan. So a client that walks by `wish` reads it before and after: what it grew by is how often this walk was held up, and why one ordered by time came less far. The answers of the Python library and of the assistant's `move` say it. The longest round includes its waiting: about 33.5 ms is normal at 30 rounds a second (measured on a robot, 2026-12-31).
- `lost`: per joint, the readings that its servo left without an answer while it had power, since the guard started.

**The other messages.**

- `motors_off` may name joints; without names it means all.
- `hello` and an event `offsets` carry the offset and the limits read from each servo.
- A refused plan (failed check, joint) and an ending that is being played are events, so a recording can explain a fall. Accepted plans are not recorded.
- `round` on `motion.sock` carries round, `now`, the `lease` that goes back in the plan (the last one also while the robot settles after its end), the arrays `commanded`, `measured` and `taken`, the new IMU samples, the wish completed with what a client left out, `end_by`, and `last_plan`: first, second, ending or refused; the failed check; the joint.
  `plans` is true while the guard wants plans: from arming until the robot has settled after the lease ended, except while the guard plays a pose list or has given up waiting for a plan.
- **How a plan is played.** `q1` is sent at the start of round `for`, `q2` a round later, then the ending, which counts its seconds from there. After a Stop or silence the ending begins right after the target sent last, which may be `q1`; it then takes up to one round longer where a joint could not reach the first way point in time from there. The `s` increase; the last is at most `max_ending`. Each step may be 0.001 rad longer than the speed allows, so numbers may be rounded to four decimals.
  With `end_by`, a plan must be at rest by that round: `for + 1 + s / round_seconds <= end_by`, where `s` is that of the first way point after which nothing changes; `for + 1` when all way points equal `q2`, and `for` when `q1` does too. A plan that comes a round late is used from `q2` on. By then the robot is not at `q1` but where the plan before, or the ending, has it. If `q2` is too far from there, or the end was fixed in the meantime and this plan ends later, it is dropped: it counts as missing, but not as refused, because its sender could not know.
  This happens when the first plan of a quick movement comes late, for example the first step of a walk, and when a Stop meets a plan on its way.
- **When motion is asked.** `round` goes to motion once a round, half a round before the next targets are due, so that wishes and readings of the first half count at once; after a Stop or silence it goes at once, with a new round number. A plan answers it before the next round.
- `stop` is acted on as soon as it is read, before any other waiting message. Each client may send 20 messages a round; one that sends more is disconnected. So nobody can bury a Stop. When the guard itself was late, what came meanwhile counts for the rounds that it missed.
- Unknown message types, unknown fields in a command other than `stop`, and values that are not finite numbers are refused.

`mcp.sock` lies in `/run/hexodus/` but carries MCP, not our messages (12.4).

### 11.5 Motion

```python
# From hexodus_robot.motion. JointVector: numpy array, radians, in the order of RobotDescription.joints
@dataclass(frozen=True)
class Observation:
    round: int
    t: float                           # seconds, never-jumping clock
    commanded: JointVector
    measured: JointVector              # nan: not known
    taken: JointVector                 # when each was measured
    imu: NDArray[np.float64]           # n x 7: taken, 3 turn rates, 3 accelerations; n may be 0
    last_plan: LastPlan                # what became of it: first, second, ending, refused; failed check, joint
@dataclass(frozen=True)
class Wish:                            # complete: joints a client left out are filled in
    velocity: tuple[float, float, float]
    pose: tuple[float, float, float]   # height, roll, pitch; nan: not asked for since arming, keep what the body has
    joints: Mapping[str, float]
    within: float
    until: Until | None = None         # where the walk ends by itself: number, unit, amount. A gait need not look at it
    leg: Mapping[str, float]           # three joints of one leg that moves alone; empty: all stand
    gait: str | None = None            # one of ours by name; None: the body chooses. An own gait is never asked for one
    touch: str | None = None           # this joint of `leg` may pass its limits (10.5), as far as RobotDescription.touch
@dataclass(frozen=True)
class Plan:
    first: JointVector                 # target for the coming round
    second: JointVector                # used if the next plan is late
    ending: Sequence[WayPoint]         # 2 to 5: seconds from the start of the ending, joints. The last one is rest on all feet
    velocity_estimate: tuple[float, float, float]     # what the body probably does, for odometry
    done: bool                         # the wish is reached and no target changes any more: Moving becomes Ready
    gripped: bool = False              # the gripper holds something
    coasts: float = 0.0                # seconds: a wish without speed now would lead so much farther, at this velocity_estimate
    steps: int | None = None           # that every leg has made since the walk of this Wish.until began. None: not counted
    aims: tuple[float, float, float] | None = None    # the speed that it walks up to; `walking` in the state says it to everybody

class Body(Protocol):
    """No clock, files or sockets. After reset(), the same sequence of calls gives the same sequence of plans."""
    def __init__(self, robot: RobotDescription, settings: MotionSettings) -> None: ...
    def reset(self, now: Observation) -> None: ...
    def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan: ...

class Limb:                            # arm and gripper planning, free for every gait
    def __init__(self, robot: RobotDescription) -> None: ...
    def plan(self, now: Observation, wish: Wish, ending: Sequence[float]) -> Plan: ...
    # way points at exactly these seconds; leg joints: held where they are
```

The full text, with the typed robot description, is [`docs/interfaces/hexodus_motion/__init__.pyi`](docs/interfaces/hexodus_motion/__init__.pyi).

- **When it is called.** Our program calls `reset()` each time `plans` (11.4) becomes true, so at every arming and after every stand-up, and `plan()` only while it is true. In `reset()` the Body takes its present pose from `commanded`.
- **An own gait** is a folder `/etc/hexodus/gaits/<name>/` with a class `Body`, chosen with `motion.program` in the settings. Our motion program loads it, so socket, timing and memory locking stay ours, and the same limits hold. A copy of `legged` is a valid start. This is the
  supported way to control all joints directly. Programs may stream targets for arm and gripper joints as part of a wish; leg joints are moved only by a gait.
- **Arm and gripper planning is a class of its own**, `Limb`. Our gait calls it and an own gait can call the same, so MoveIt and the arm buttons go on working. It is called inside `plan`, because arm and legs share the wire and the center of mass.
  The gait chooses the times of the ending, within `end_by`, and fills in the legs. In `legged` the arm waits, at most 0.4 s, while the feet come down at the end of a walk, because it could move the center of mass off the feet that carry. What it missed it then catches up gently (`PACE` in `motion/limb.py`), once, beside what is wished meanwhile.
- **`hexodus_robot.motion.check`** is the test our gait must pass; the function `check` raises `GaitFailed`. It runs on any `Body`, for the robot of the settings or the one given. It does not know the guard's check of the arm against the body (10.5):
  limits; every round of every ending, played from the first and from the second target (feet that are down stay down and do not slide, lifted ones come down, the center of mass stays above them, and the body does not tilt, rise or sink suddenly); each direction of walking, with `velocity_estimate` compared to the way of the feet; every joint of a wish. A pose whose parts are each in range but which the legs cannot reach is led by the gait to the nearest one they can; `check` tests this too. The command also says how long a plan takes on the computer it runs on.
- **Distance, angle and steps** (`Wish.until`) are ended in one place for every gait, by the class `Order` of the walking program. It sums `velocity_estimate` as the guard does for `moved`, or takes what the lidar says (next but one point), so speeding up and slowing down count, and gives the gait a wish without speed in the round that brings the end nearest to the goal: half a round of walking off at most, 2.5 mm at 0.15 m/s and 0.5 degrees at 0.5 rad/s.
  Steps are counted by the gait, because only it knows them: `legged` lets a leg that has made all of its steps stay down, so that the walk ends with every leg having moved equally often. With a gait that leaves out `steps` such an order ends at once, not reached. An order also ends unreached when nothing moves for 1 s, or the guard takes the speed away.
- **Straight on is straight.** A foot that slips more than another turns the robot: on a carpet by 12 to 15 degrees a meter (measured on a robot, 2026-12-31). While a wish has speed but no turn, the class `Heading` turns against it, for every gait: 1 rad/s for each radian off, and never more than 0.5 rad for each meter. So a wrong sensor can bend the way and do nothing worse. Somebody who nudges the walking robot by less than 0.35 rad sees it turn back: nothing tells that from a floor that turns it.
  The motion sensor shows some turning at rest, which is learned while no joint is told to move; before that, without the sensor, and after more than 0.35 rad off, which means that somebody turned the robot, nothing is corrected.
  On a robot, 2027-01-02, by the lidar: 4.2 m ahead in eleven pieces, each straight within 2 degrees, the longest 2.0 m. To get that, the legs turned 12 to 17 degrees to the right for each meter of their steps.
  On such a walk `velocity_estimate` tells the turning that the sensor saw, corrected or not, so `moved` shows a robot that somebody turned. Without the sensor, or when the lidar contradicts it, it tells none.
- **The way is measured with the lidar where that can tell, and otherwise counted in steps**, for `meters` and `radians`. Feet slip: of the way by steps a robot came 73 to 77 % on a carpet, 44 to 52 % aside, and 85 to 93 % on tiles (2026-12-31). Every second scan is laid on an earlier one (`scans.py`).
  This needs about 1.2 ms on a laptop, too long for the plan loop on a small computer, so a second program does it on the other cores. Between two results steps count, each for as much as the steps before really brought. `moved` in the state then follows the measured way, also to the side.
  - **Steps count again**, for the rest of the order, when the scans do not say where the robot is (in a bare corridor, or with too few walls), when nothing came for 1 s, when lidar and motion sensor differ by more than 0.1 rad and 5 % of the turn, or when a meter by steps is less than 0.35 m or more than 1.2 m by the lidar. An angle is only taken from the lidar when the motion sensor agrees. `gone` is then the whole way by steps, so the robot walks less far, not farther.
  - **A walk always ends by steps.** A measured one may have half of its amount more, but at most 0.4 m: by so much a lidar that is wrong, and that nothing contradicts, can make it too long. An order that ends there is not reached (`walk_ended`): on a carpet that gives 74 % this begins at 1.1 m.
  - Played over the recordings of a robot, the result was within 20 mm and 1 degree of a second method; with the feet in the air it went back to steps after 2.5 s. **No robot has walked with it yet.** In the simulator a robot on a carpet comes 0.50 m for an ordered half meter, and 0.37 m by steps.
- **While the robot settles** (`end_by` is given) the wish has no speed, and its joints are those where the ending leaves them. In the last round of an ending the guard asks for no plan, because none could be at rest in time.
- The first `Body` is `legged`: one clock for all legs, one family of gaits that runs smoothly from "one foot in the air" to "three feet in the air", never fewer than three feet on the
  floor, first target speed 0.15 m/s, acceleration at most 0.8 m/s2.
  **It walks as fast as the legs can, which is less than the accepted speed when much is asked at once** (calculated, at the height it stands up to). The direction stays the same. `velocity_estimate` tells the speed reached, and `moved` in the state is summed from it.

  | Wish: ahead, aside, turn | Walks with |
  |---|---|
  | 0.15, 0, 0 or 0, 0.10, 0 or 0, 0, 0.5 | the same |
  | 0.10, 0, 0.3 | the same, within 2 % |
  | 0.15, 0, 0.2 | 0.12, 0, 0.17 |
  | 0.15, 0, 0.5 | 0.09, 0, 0.31 |
  | 0.15, 0.10, 0 | 0.09, 0.06, 0 |
  | 0.15, 0.10, 0.5 | 0.08, 0.05, 0.27 |

  **Three members of this family have names**, for a wish with `gait`. Their speeds are those of the robot file, calculated at the height it stands up to; lower or higher, and slantwise, the legs may do less, and `walking` in the state says how much.

  | Gait | Feet in the air at a time | Ahead, aside, turn at most |
  |---|---|---|
  | `wave` | one | 0.03, 0.02, 0.14 |
  | `ripple` | two | 0.08, 0.05, 0.35 |
  | `tripod` | three | 0.15, 0.10, 0.5 |

  Without a name it is the steadiest that does the speed and lifts the feet 25 mm, or else as high as the legs can. To the side that needs more feet in the air than ahead: two at 0.04 m/s (calculated). Before, the robot lifted them only 12 mm there, and came about half of its way on a carpet, against three quarters ahead (measured 2026-12-31). The higher lift is tried in the simulator alone. Above 0.07 m/s to the side and 0.1 m/s ahead the knees are too slow for 25 mm.
  **A walk of an ordered distance or angle stays below that**, unless it names a gait: with lower feet a carpet takes about half of the way, and the robot would not get there. So at full speed it takes up to half longer, on tiles too.
  **Changing the gait needs no waiting for a phase**: the share of the step that a foot is in the air runs from one gait to the other within a second, and every member on the way keeps three feet or more on the floor. Tests change it at every moment of a step.

  **Two numbers that nobody has measured hold it at 0.15 m/s** (calculated): the speed of a leg servo, 3.3 rad/s, of which the gait uses 85 % in the air, and the range of the hips, 0.6 rad to each side, of which the way of the body in an ending must stay free. A higher `max_speed` alone makes it slower,
  because the gait then breaks off steps. With 4.4 rad/s and 0.28 s in the air it could walk with about 0.17 m/s, with hips that turn 0.75 rad as well about 0.20 m/s; with wider hips alone no faster.

  Over a strongly tilted body at its highest it is slower still, down to 0.03 m/s, and part of the tilt is given up while it walks.
- **The gripper may press on what it holds.** When the closing gripper no longer follows, motion sets its own target once to the measured position plus the squeeze and reports `gripped`; this counts as `done`. The ending carries the same target. The guard's rule for blocked joints stays
  unchanged; it does not fire, because the squeeze is smaller than its tolerance. A soft thing that gives way within the first quarter of a second is followed.
  After that, or when the gripper has reached the angle asked for, the order is over: when the thing slips out, the jaws stay where they are and `gripped` ends. **Only another angle for the gripper is a new order.** Every wish that reaches motion names the last one again, so motion cannot see who repeats it, and a walk or a change of height
  much later must not close the jaws on a finger. Who wants to close them further with the same angle sends another one first, as `gripper()`, the ROS action and the page do. A gripper closes with at most 1 rad/s, and its target stays within 0.15 rad of the last reading; before `gripped` is known, the ending
  goes back to the last reading and the squeeze. So a Stop at the moment of contact does not leave a joint that counts as blocked.
- Python is fast enough. On the Nano it had no reserve. Half a round is the time there is for a plan, 16.7 ms. Measured with a wish that changes every round, 3000 plans, processor time:

  | | Median | 95 % | 99 % | Longest | Over 16.7 ms |
  |---|---|---|---|---|---|
  | On the Nano, before the gait was made faster | 14.0 ms | 19.2 ms | 24.1 ms | 31.6 ms | 554 |
  | On the Nano, since then (1500 plans) | 5.0 ms | 9.9 ms | 10.6 ms | 16.5 ms | none |

  The Nano takes about 14 times as long for this as the desktop on which it was written. The faster gait does a little less than half the work a plan, in lines and in calls (counted). With the one before, about one plan a minute came late in real walks, and the second target bridged it.
  When a way to go on breaks a rule, the plan tries the next one. What two tries share is calculated once: the arm, and the steps when only the pose or the lift differs. The dearest plan of the test takes 3030 lines of Python, one that needs no second try up to 1520. Slower legs are the last way, where the robot would halt: tried earlier they made some walks shorter.
  Small arrays cost more than what is computed in them: for one leg or one place take plain numbers and `math`, for many poses at once take numpy. `hexodus_robot.motion.check` measures a gait on the computer it runs on, and `tests/board/check.py` fails when 99 of 100 plans need more than half a round on the Nano.
  The program locks its memory. After start-up it calls `gc.freeze()` and switches automatic collection off; it collects only while the robot is not moving.

### 11.6 Sensors

Every sensor program offers one socket with the same small protocol. The robot file names it, and it lies in a folder of the same name: `lidar.sock` in `/run/hexodus/sensors/lidar/`. Who may connect: the accounts of `web`, `ros-bridge`, `recorder` and `motion`, and the owner, whose access exists for the bridge on a laptop. The sockets are not a public interface. A reader sends a line; the answer is a line and then the given number of bytes.

```json
{"want":{"color":"jpeg","depth":"raw"},"after":412,"wait_ms":500}
{"number":413,"now":5123.922,"taken":5123.881,"frame":"camera_color","parts":[{"kind":"color","as":"jpeg","width":640,"height":400,"bytes":39120},{"kind":"depth","as":"raw","width":640,"height":400,"bytes":512000}]}
```

- `after` asks for an item newer than that number; `wait_ms` (0 to 10000, default 500) is how long to wait for it. Without `after` the newest item is the answer. No item older than 1 s is handed out. A number larger than the newest one comes from before a restart of the sensor program and counts as left out.
- A sensor program that has not answered 3 s after `wait_ms` hangs. Every reader takes this, and an answer that does not fit the request, for a program that has ended: it closes the connection and tries again.
- A refusal is one line without bytes, `{"now":5124.4,"error":"no_data"}`, and the connection stays open. Codes: `no_data`, `sensor_missing`, `not_installed`, `switched_off`, `not_supported` (kind or form), `bad_message`, `busy`.

`taken` of a picture is when it had come to the computer; how long before that it was exposed is not known. `library` holds what the camera's library itself says of it, `rgb_exposure` and `capture_timestamp`, unchanged and without a promise about their units; it is left out when there is nothing.

All parts belong to one exposure; their bytes follow in this order, at most 8 MiB together. With `"taken_after":5123.9`, a time on the robot's clock, in place of `after`, the answer is an item taken after it.

| Kind | Forms |
|---|---|
| `color` | `raw` (RGB), `jpeg` |
| `gray` | `raw` (8 bits): the brightness part of the camera's YUV picture, no conversion |
| `depth` | `raw` (16 bits, millimeters; 0 is "no value"), `png` |
| any computed kind, for example `features` | `table`: `rows` records without gaps. `columns` gives name, type as numpy writes it (`f4`, `u1`, ...) and count of each; `by` says `cuda` or `cpu` |
| `scan` | `raw`, 32-bit floats: first `count` distances in meters, then `count` strengths. `first_angle` and `step` are radians, counterclockwise from ahead; a missing direction is "not a number". The rays stand in the order of measuring: `taken` is the first ray, and `seconds` is the time to the last. So `step` is negative for a lidar that turns clockwise, like that of the ROSpider, and `count` may differ from scan to scan |
| `sound` | reserved for microphones |

- The first answer on a connection also carries `lens` for each kind of picture: `fx`, `fy`, `cx`, `cy`, `distortion`. The camera program delivers depth laid over the color picture as a lens without distortion would show it, so the `distortion` of `depth` is five zeros also when that of `color` is not. All numbers are little endian. The clock is that of 11.4. `taken` of a camera picture is the moment when the picture reached the computer: exposure, depth and transfer lie before it, and how long they take is not measured.
- **A new sensor** is a new program with this socket, its folder (13.3) and a `[[sensor]]` entry in the robot file. A new *kind* that is not a table also needs one converter in the bridge and one panel in the page.
- **An owner's own sensor goes in through ROS**, beside the bridge in the ROS network. Then ROS programs see it, and page and Python library do not. Web, bridge and recorder read the list of sensors from the robot file or from `about.json`, not from fixed names.
- Sound will return every block after number N that is still held, not the newest. This is an exception to rule 7 and is built with the first microphone.
- If more than about four sensor programs of our own come to exist, this protocol has to be compared again with using ROS inside.

**Camera program.** The closed library is loaded with private names, so that its copies of JPEG, USB and thread libraries cannot be mixed with ours. If that fails in the
trial, the few lines that fetch pictures become a program of their own and pass them on through shared memory; nothing outside the camera program notices
(record [0014](docs/decisions/0014-camera-library-kept-apart.md)). Points in space are never computed there: that alone would be 82 MB/s (calculated).

**The camera adapter is compiled on the robot.** The owner downloads library and headers; the project passes neither on. The lines that call the library are one small source file with a plain C interface of ours: open, start, next set, stop, close. A script in the board
folder compiles it against the owner's download into `libhexodus_camera_aurora930.so`, in `/opt/hexodus/camera/`, a folder only the administrator can write, which the camera's unit attaches read-only at the same path. The maker's library lies beside it. It is compiled inside the release's file tree or against an older C++ library than the release has, never a newer one. The compiler call is [camera/sources/aurora930/build](camera/sources/aurora930/build); its [README](camera/sources/aurora930/README.md)
names the archive and checksum of the version tried. The camera program loads this file if it is there, and otherwise says "camera library not installed".

**Lidar program.** It reads 47-byte packets and builds scans. Directions blocked by the robot's own body are marked "no value", not "far away".

### 11.7 GPU compute

A plain C interface, so that C++, Python and any CUDA version can meet (record [0012](docs/decisions/0012-compute-as-c-library.md)).

```c
typedef enum { HEXODUS_COMPUTE_ANY = 0, HEXODUS_COMPUTE_CPU = 1, HEXODUS_COMPUTE_CUDA = 2 } hexodus_compute_backend;
typedef struct { const uint8_t *data; int32_t width, height, stride; } hexodus_compute_gray8;
typedef struct { int32_t max_count; float threshold; } hexodus_compute_features_options;   /* least contrast, above 0 to 255 */
typedef struct { float x, y, score, angle, size; uint8_t descriptor[20]; } hexodus_compute_feature;   /* 40 bytes */

int32_t hexodus_compute_abi_version(void);
hexodus_compute_status hexodus_compute_open(hexodus_compute_backend wanted, hexodus_compute_context **out);
hexodus_compute_status hexodus_compute_features(hexodus_compute_context *, const hexodus_compute_gray8 *, const hexodus_compute_features_options *,
                                                hexodus_compute_feature *out, int32_t capacity, int32_t *count);
const char *hexodus_compute_backend_name(const hexodus_compute_context *);    /* what the last call really used */
const char *hexodus_compute_last_error(const hexodus_compute_context *);              /* with NULL: of the last hexodus_compute_open */
void hexodus_compute_close(hexodus_compute_context *);
```

- The **CPU version is the reference**. `hexodus_compute_features` works with whole numbers only, and both versions share the arithmetic (`compute/features.hpp`), so the CUDA version gives the same bytes. `hexodus-compute-check FOLDER` proves it on the stored pictures in `compute/pictures/`; with `--cuda` a missing GPU is a failure.
- `hexodus_compute_features` finds corners (FAST, 9 of 16) with a direction and a descriptor of 160 bits (in the manner of ORB), at one scale.
- `libhexodus_compute.so` holds the CPU version and never needs CUDA. `libhexodus_compute_cuda.so` is looked for when a context is opened. `compute/cuda/build FOLDER` makes it once per CUDA version, without a GPU, with the compiler that version
  accepts: CUDA 12.9 takes GCC 6 to 14, Ubuntu 26.04 brings GCC 15.
- When a context is opened with CUDA, one small computation shows whether the library was built for this GPU; if not, opening fails or, with `HEXODUS_COMPUTE_ANY`, the CPU is used.
- If the GPU reports an error, the same call is done on the CPU and the context stays there. `hexodus_compute_backend_name` says so.
- **A new computation** is one C function with a CPU version, a CUDA version if it is worth it, and a few lines in `camera/render.cpp`; web, bridge and Python need no change. Graph search, if it comes, is `hexodus_compute_graph_search`. There is no general "GPU buffer" type until two functions need to
  pass GPU data to each other.
- **An owner's own GPU code runs in the owner's own program**, on pictures from `hexodus` (12.2). It joins the compute library only when it is to be part of the release.
- The compute interface is experimental until 1.0.
- CUDA 13 no longer supports the Nano's GPU. The Nano stays on 12.9; other boards move on; the interface stays.

### 11.8 Board support

Everything about a computer board is in `boards/<name>/`. Moving to another board means writing this folder and nothing else.

| File | Content |
|---|---|
| `board.toml` | What its serial ports are called, core numbers, memory ceilings, compute choice, GPU library list, hardware watchdog |
| further folders | Only what this board needs. The Nano has `kernel/`, `gpu/`, `starter/` and `card/`: its whole card described by files, with clock limits and voltage watcher |
| `README.md` | What was tested, when, on which revision, and by whom; the kernel series and the date its support ends; added host services |

`host/install` turns the board's system into a host, the same way on every board: accounts, SSH settings, firewall, setup, network and update service, `systemd-timesyncd`, `SystemMaxUse=500M` for the log; and from robot file and board file the names under `/dev/hexodus/`, cores and memory ceilings. On boards whose maker supplies the system it also sets the automatic updates of 15.2. With `--release` it adds the first release. It names missing packages before it changes anything. May be run twice without harm. The camera adapter is compiled by `camera/sources/aurora930/build`, the GPU part of the compute library by `compute/cuda/build`; the host shows both to the release.

```toml
# boards/jetson-nano/board.toml, shortened
format = 1
name = "jetson-nano"
title = "NVIDIA Jetson Nano"
[ports]
header-serial = "/dev/ttyTHS1"       # line speeds belong to the driver and the lidar reader
[run]
control_core = 3
other_cores = [0, 1, 2]
memory_mib = { motion = 200, web = 160, camera = 700, ros_bridge = 220 }
[compute]
backend = "cuda"
host_libraries = "gpu-libraries.txt"
[watchdog]
hardware = true
seconds = 16                         # the chip knows 2, 16, 64 and 128; other values are rounded up
```

- **Power on the Nano:** the scripts set the processor to at most 1479 MHz and the GPU to 614 MHz, and install a watcher that slows both down when the input voltage falls (20.3). It writes to the system log, which the log download includes.
- **Time:** `systemd-timesyncd` keeps the last time on the card. Until it has set the clock, the page says "time not set" and shows ages. Stops and recordings carry `boot` and `now`, so their order is always right. Pictures and videos have a number for it.

**The promise a board folder makes** is checked by a test in the repository that is run on the robot, `tests/board/`: ports present under their names; accounts and rights right; real-time priority granted; release mounts; watchdog answers; compute runs; clock limits in force and voltage watcher running, where the board has them; only SSH
reachable from outside while the page is off. On newer NVIDIA systems the list of GPU libraries can be compared with the lists that NVIDIA's own container tool reads [S8].

Levels of support, stated openly: **tested** (the project owns one and tests every release), **reported** (somebody ran the check), **untested**.

---

## 12. Public interfaces

People build on these. A change follows the rules of section 15. What a robot does not have is absent, not empty.

### 12.1 ROS 2

All names are relative, so a second robot can have a prefix. Topics of a sensor begin with its name; `scan` and `camera` below are those of the ROSpider. "Once a round" is 30/s on the ROSpider. Units and frames follow the ROS conventions: meters, radians, x forward, y left (record [0006](docs/decisions/0006-ros-2-through-one-bridge.md)).

"Reliable 1" means reliable delivery with a queue of 1. "Kept" means a late subscriber gets the last message (transient local). A best-effort subscriber can read a reliable publisher. No function depends on the settings DEADLINE and LIFESPAN, because
the Zenoh transport lacks them.

| Name | Kind | Type | Rate | QoS | Owner |
|---|---|---|---|---|---|
| `cmd_vel` | topic, in | `geometry_msgs/TwistStamped` | 10 to 30/s | reliable 1 | ros-bridge |
| `cmd_pose` | topic, in | `geometry_msgs/PoseStamped`: body height above the floor and tilt. A `position.z` of 0 or not a number keeps the height | on change | reliable 1 | ros-bridge |
| `control_state` | topic | `hexodus_msgs/ControlState`: state, force, holder, last stop, warnings | 2/s and on change | reliable 1, kept | ros-bridge |
| `joint_states` | topic | `sensor_msgs/JointState`, **measured** positions only: the joints read in this round, stamped with the time of that reading [S11] | once a round | reliable 5 | ros-bridge |
| `commanded_joint_states` | topic | `sensor_msgs/JointState` | once a round | reliable 5 | ros-bridge |
| `commanded_pose` | topic | `geometry_msgs/PoseStamped`: height and tilt in force. The height is not a number until one was asked for after arming | on change | reliable 1, kept | ros-bridge |
| `imu/data_raw` | topic | `sensor_msgs/Imu`, no orientation | about 114/s | reliable 10 | ros-bridge |
| `imu/data` | topic | `sensor_msgs/Imu` with roll and pitch as the guard judges them; the heading is not known, so its uncertainty is huge | once a round | reliable 5 | ros-bridge |
| `battery_state` | topic | `sensor_msgs/BatteryState`, `percentage` from 0 to 1; what is not measured is "not a number" | 1/s | reliable 1, kept | ros-bridge |
| `odom` | topic | `nav_msgs/Odometry`, an estimate from `moved`; the uncertainty grows with the distance | once a round | reliable 5 | ros-bridge |
| `/tf`, `/tf_static` | topic | `tf2_msgs/TFMessage`: `odom` to `base_link`, joints, sensors | once a round; once | ROS defaults | ros-bridge; `robot_state_publisher` |
| `robot_description` | topic | `std_msgs/String` | once | reliable 1, kept | `robot_state_publisher` |
| `scan` | topic | `sensor_msgs/LaserScan` | 10/s | reliable 5 | ros-bridge |
| `camera/color/image_raw` | topic | `sensor_msgs/Image` `rgb8` | to 10/s, only with a subscriber | reliable 1 | ros-bridge |
| `camera/color/image_raw/compressed` | topic | `sensor_msgs/CompressedImage` | same | reliable 1 | ros-bridge |
| `camera/depth/image_raw` | topic | `sensor_msgs/Image` `16UC1`, millimeters | same | reliable 1 | ros-bridge |
| `camera/color/camera_info`, `camera/depth/camera_info` | topic | `sensor_msgs/CameraInfo` | with each picture; also alone | reliable 1 | ros-bridge |
| `<sensor>/<kind>`, for example `camera/features` | topic | `sensor_msgs/PointCloud2`: every computed table, with its named columns | only with a subscriber | reliable 1 | ros-bridge |
| `joy` | topic | `sensor_msgs/Joy` | about 20/s | reliable 1 | ros-bridge |
| `diagnostics` | topic | `diagnostic_msgs/DiagnosticArray`: the guard's counters and lost answers per joint; `computer` with the values of `GET meters`, except those of card, network and sensors, which this program cannot see. Measured only while somebody listens | 1/s | ROS default | ros-bridge |
| `take_control` | service | `hexodus_msgs/TakeControl`: name in; ok, reason, holder out | -- | default | ros-bridge |
| `release_control`, `arm`, `stand`, `lie_down`, `stop` | service | `std_srvs/Trigger` | -- | default | ros-bridge |
| `walk` | action | `hexodus_msgs/Walk`: velocity, and one of meters, radians and steps in; how far it went out | feedback 10/s | default | ros-bridge |
| `limb_controller/follow_joint_trajectory` | action | `control_msgs/FollowJointTrajectory` | feedback 10/s | default | ros-bridge |
| `gripper_controller/gripper_cmd` | action | `control_msgs/ParallelGripperCommand` | feedback 10/s | default | ros-bridge |

- **Only three types are ours**, `ControlState`, `TakeControl` and the action `Walk`. A released type is never edited; a changed one gets a new name.
- **The bridge plays `follow_joint_trajectory` and `gripper_cmd`** by stepping through the path, and merges them with `cmd_pose` and a fresh `cmd_vel` into one wish. When `cmd_vel` goes silent, velocity is left out. A path that is too fast for a joint is refused before it starts.
  ROS does not tell the bridge that the program behind an action has died; such a path runs to its end unless it is canceled or the robot is stopped. When the lease ends, for any reason, the bridge ends all actions with an error and drops their paths; it accepts a new one only while it holds the lease. `gripper_cmd` reports `gripped` as `stalled`. The two actions for the arm exist only when the robot has an arm or a gripper.
- **`walk` takes the place of `cmd_vel`** until its end (`until`, 11.4), beside paths of the arm and `cmd_pose`. A `cmd_vel` or a newer goal ends it as `replaced`, a cancel lets the robot come to rest. A goal that makes no sense or takes more than 10 minutes fails with a sentence. Like a path it goes on when only the program behind it has died. Nav2's own actions for a distance and an angle know neither steps nor walking sideways.
- **The gait**: field `gait` of the goal of `walk`; for `cmd_vel` the parameter `gait` of the node, which may change at any time. Empty: the robot chooses.
- **All ROS programs together are one client.** `cmd_vel` is obeyed after `take_control`. When two programs send `cmd_vel` within one second, the bridge refuses both and says why. A program that only announces the topic does not count.
- A `cmd_vel` with a time stamp older than 0.3 s, a `cmd_pose` older than 0.5 s, or one in the future, is dropped, with a hint about clocks. Why a wish was refused, with the range allowed, stands in the log and for 5 s in `diagnostics`. The bridge adds the round number it received to this and to services without fields, so the rules of freshness and silence hold as for everybody, and it sends `keep`. It works out its own offset between the robot's clock and wall-clock time, on the robot and on a laptop.
- **There is no service to clear a stop, none to turn off the motors, and no topic for raw joints.** ROS does not say who calls, so these stay with the page.
- Publishing on `joint_states` or `control_state` from another program does nothing to the robot; nothing that moves it listens there.
- **Nav2** needs `cmd_vel`, `odom`, `/tf` and `scan`. **MoveIt 2** needs `joint_states`, `robot_description` and the two actions. The arm action's result reports "stopped" or "refused, outside limits" in the
  standard error fields.
- **Network.** Bridge and ROS programs on the robot share a private network that contains nothing but loopback. The unit template `hexodus-ros@.service` starts a program inside it, with `Restart=no` and `MemoryMax=`; [a how-to](docs/how-to/own-program.md#a-ros-program) shows it. So neither a transport's open port nor a wrong setting reaches the outside.
- **From a laptop:** the launch file `laptop.launch.py` forwards the sockets through SSH, for which `host/install` puts the owner's account into the groups `hexodus-ros` and `hexodus-sensors`, and starts the same bridge *on the laptop*. Its argument `prefix` is used as namespace and frame prefix. RViz there sees ordinary topics, with no ROS traffic between the machines.
  The bridge on the robot may stay connected: for the guard the two are separate clients, and the lease decides between them. Raw pictures are too large for most Wi-Fi; the compressed topic is meant for this case.
- Transport: Fast DDS first, because it needs no extra router program. Zenoh is tested once before a release and chosen by the setting `ros.transport`, which also holds for the owner's programs on the robot. On a laptop they need `RMW_IMPLEMENTATION=rmw_zenoh_cpp` in their environment.

### 12.2 Python

One plain package, `hexodus`, without ROS, for Python 3.12 or newer. It needs httpx, websockets, numpy, Pillow and Pydantic. On the robot it speaks to the safety program and the sensors itself, through `ros.sock` and the sensor sockets, as the ROS bridge does: a program works with the web server ended. From elsewhere, and for the assistant, it goes through the web interface, by HTTPS or an SSH tunnel. `hexodus/local.py` and `hexodus/remote.py` are these two ways; all above them is the same ([record 27](docs/decisions/0027-programs-speak-to-the-safety-program.md)).

**Three levels in one package.** All share one lease, arming, one set of limits, Stop, units, joint names and the robot's clock.

| Level | Calls | Timing | When the program is late or dies |
|---|---|---|---|
| 1 Wait | `stand`, `lie_down`, `walk`, `pose`, `move_joints`, `follow`, `gripper`: return when done or raise an error. For beginners, scripts, notebooks | the package | The robot begins to settle at once when the program dies, and after at most half a second when it is late; feet are down about 0.6 s later |
| 2 Stream | `drive(...)`: one wish for the whole robot, body speed, height and tilt, arm and gripper joints | the caller, 5 to 30 times a second. The newest wins; at most one is used per round | The same. `ControlLost`, reason `silent`. A loop slower than twice a second uses `walk(seconds=...)` |
| 3 Own gait | the class `Body` of `hexodus_robot.motion` (11.5), for all joints. Try it with `python -m hexodus_robot.sim --gait DIR`; on the robot only `motion` is restarted | called once in every round | The guard plays the stored ending |

```python
# Walk half a meter, take a picture, lie down. The same program runs against robot and simulator.
from hexodus import Robot

with Robot() as robot:                                # or Robot("https://robot-7f3a.local")
    print(robot.state().battery.voltage)
    with robot.control("first walk") as c:            # raises HeldByOther if somebody drives
        c.arm()
        c.stand()
        c.walk(forward=0.10, seconds=5)               # returns when done, raises Stopped if stopped
        robot.camera.frame().save("view.jpg")
        c.lie_down()
```

```python
# Follow a rule of your own. drive() is one wish that lasts half a second: call it in a loop.
from hexodus import Robot, Stopped

with Robot() as robot, robot.control("keep away") as c:
    c.arm(); c.stand()
    try:
        for scan in robot.lidar.scans(timeout=0.4):   # a silent lidar raises TimeoutError, and the robot settles
            free = scan.nearest(-0.4, 0.4)            # meters, straight ahead; None if not known
            c.drive(forward=0.08 if free is not None and free > 0.6 else 0.0)
    except Stopped as stop:
        print("stopped:", stop.reason, "by", stop.by and stop.by.name)
```

**The whole interface** is one typed file, [`docs/interfaces/hexodus/__init__.pyi`](docs/interfaces/hexodus/__init__.pyi): these two classes, the data classes and the errors. Meters, radians, seconds; x forward, y left, z up. `taken` is seconds on the robot's never-jumping clock.

```python
class Robot:
    description: Description
    camera: Camera                                   # the sensor named "camera"
    lidar: Lidar                                     # the sensor named "scan"
    def __init__(self, address: str | None = None, key: str | None = None) -> None: ...
    # context manager
    def close(self) -> None: ...
    def state(self) -> State: ...
    def states(self, rate: float = 10) -> Iterator[State]: ...       # up to 30; newest wins
    def events(self) -> Iterator[Event]: ...                         # from now on; none skipped
    def sensor(self, name: str) -> Sensor: ...
    def now(self) -> float: ...                                      # the robot's clock; on the robot equal to time.monotonic()
    def stop(self, reason: str = "") -> None: ...                    # needs no control; from any thread
    def control(self, name: str) -> Control: ...                     # takes control at once, or raises HeldByOther

class Control:
    # context manager
    def release(self) -> None: ...                                   # settles, gives control back; end of the with block calls it
    def arm(self) -> None: ...
    # 1 WAIT
    def stand(self) -> None: ...
    def lie_down(self) -> None: ...
    def walk(self, forward: float = 0, left: float = 0, turn: float = 0, *, seconds: float | None = None,
             meters: float | None = None, radians: float | None = None, steps: int | None = None,    # one of the four
             gait: str | None = None) -> Moved: ...                  # by name; None: the robot chooses
    def pose(self, height: float | None = None, roll: float = 0, pitch: float = 0) -> None: ...
    def move_joints(self, joints: Mapping[str, float], *, seconds: float) -> None: ...   # longer if a joint would be too fast
    def follow(self, path: Sequence[tuple[float, Mapping[str, float]]]) -> None: ...      # refused before it starts if too fast
    def gripper(self, opening: float) -> bool: ...                   # 0 closed, 1 open; True: it holds something
    # 2 STREAM
    def drive(self, forward: float = 0, left: float = 0, turn: float = 0, *,
              height: float | None = None, roll: float | None = None, pitch: float | None = None,
              joints: Mapping[str, float] | None = None, within: float = 0.1,
              gait: str | None = None) -> Velocity: ...
```

**What the package promises**

- A program can never get round the guard, clear a stop, turn off the motors or take control from another client.
- While the robot stands still, control stays for 5 minutes after the last command of the program. **One background thread receives, and sends `keep` ten times a second. Only while a call waits for a movement does it repeat the wish of that movement, once a round; between calls it never sends one.** If no wish is answered for 0.5 s, the connection counts as lost. A program that dies loses control at once, because its connection closes.
- **Interrupting a waiting call** (Ctrl-C, a notebook's stop button): the package repeats the zero wish until the robot is at rest, at most 2 s, then raises `KeyboardInterrupt`; control stays. During `stand()` it sends one empty wish; the robot then holds where it is, and its posture is `other`.
  `lie_down()` and a pose that has begun are finished; `stop()` ends them.
- **`walk` ends after a time, a way, an angle or a number of steps.** `estimated` in its answer is calculated from the movement of the legs; feet that slip are not noticed. No amount, two, zero, one without end, or a speed that does not lead there raises `ValueError`; a walk of more than 10 minutes at the asked speed raises `OutOfLimits`. That is as long as a permission of the assistant, and the most that `lie_down_after` allows. Steps count with the longest cycle, 2.4 s, so at most 250.
  A walk that ends early raises as before, and `moved` of the error says how far it came, without the last centimeter or two of coming to rest. When the gait cannot go on, the code is `walk_ended`.
- **`gait`** of `walk` and `drive` is a name from `description.gaits`, which also tells what it is and how fast. One that is too slow for the speed walks as fast as it can, and the returned speed says so. Another name raises `Refused`, code `not_supported`.
- End a `drive` loop with `walk(seconds=0)`: it returns when the robot is at rest and keeps control. When streaming a path, send the point that lies `within` ahead, or the joints lag by that time.
- Leaving the `with` block, or `release()`, gives control back. `lie_down()` returns normally although control ends with it; leaving the block afterward is silent, and standing up again needs a new `control()`.
- `control()` again on the same `Robot` gives a new `Control` and ends the old one; the robot settles first. When the holder has the same name and computer, the message of `HeldByOther` says "an earlier connection of this program".
- **`stop()` returns when the guard has latched the stop, not when the robot is at rest.** Without that answer within 1 s it raises `ConnectionLost`: the robot may still be moving. That holds also when the connection was lost before and the guard takes up no new one. `drive()` raises `ConnectionLost` when no answer comes within 0.5 s.
- After `ControlLost` or `ConnectionLost` the package never takes control again by itself. After `ConnectionLost` a `Robot` is finished; make a new one.
- `control()` raises `Refused` with code `busy` while the robot settles or lies down, as it does a minute after a program that left it standing. The message says which.
- One movement at a time: a second call from another thread raises `RobotError` with code `busy`. `stop()` works from every thread and without control. One `Robot` may be read from several threads at once.
- A speed above the limit is reduced, keeping its direction; `drive` waits for the guard's answer and returns the accepted speed. `walk` returns it as `speed`, and `description.max_speed` tells it before. A joint, height, roll or pitch outside its range raises `OutOfLimits` and nothing moves. `gripper()` returns when the robot is at rest, with the value of `gripped`. A leg joint is refused with `not_supported` and a pointer to level 3.
- `frame()`, `scan()` and `read()` return the first item taken after the call. `raw=True` asks for color and depth without JPEG and PNG; gray is never compressed.
- The data classes are frozen dataclasses. They can be made from stored values, for replay and tests.
- The root link of the URDF is `base_link`, and its joints have the names of `description.joints`.
- **`Scan.nearest` leaves out the robot itself**: legs and arm that stand in the plane of the lidar. `scan.own` marks these rays, and `scan.ranges` keeps what was measured. The rule is that of the page, worked out from the drawing and the joint angles of the moment: what lies less than 0.085 m from the middle line of a part is the robot. With 0.05 m, 41 to 74 % of the scans of a robot that stood or walked kept a hit on its own legs (measured, 10,722 scans of three sessions). The farthest hit on a leg lay 0.084 m from the middle line, so with 0.085 m none is kept, there and in 4,266 scans of a fourth session. In a fifth, 3 % of the scans keep near points, mostly 0.1 to 0.2 m from every part; what they are was not looked at. `tests/own_body.json` holds both to it. The assistant's `look_around` uses it too.
- **Nor does it take the floor for a thing.** With the body tilted by 8.5 degrees the lidar meets the floor 0.9 m away. `scan.floor` marks a ray that ends less than 30 mm over or under the plane through the feet, worked out from the measured and from the ordered angles of the legs: while the body moves the truth lies between. Not from the tilt sensor, which on one robot said 2.0 to 2.5 degrees where the legs said level. So a wall that the robot comes to with its front down is told from about 0.77 m, not where its foot meets that edge. Only while the robot stands on its feet; lying or lifted nothing is left out as floor. The page does the same, and its mark also stays on one thing until another is a tenth nearer, or half a second after the thing was seen last (`follow` in `page/src/robot/sensors.ts`). `Scan.nearest` remembers nothing: a program always gets the nearest point of this scan. Nothing else is built on the rule: no warning, no limit of the speed, and not the safety program.
- What is not known is nan or `None`. A sensor that stays silent for longer than `timeout` raises Python's own `TimeoutError`.
- `RobotError.code` is always the code of the web interface. An unknown code becomes `Refused`.
- **On the robot the groups `hexodus-ros` and `hexodus-sensors` give the right, not a key**; the error for an account without them names both. `HEXODUS_RUN` names the folder of another robot, such as a simulated one. What only the web server has, `media`, `take_picture`, `record_video`, `end_video`, `download`, `meters`, `computer` and `display`, needs web server and key there too; all else goes on without.
- With an address the key is required, the web server's local socket and the SSH tunnel included. It comes from the argument, else from `HEXODUS_KEY`, else from `~/.config/hexodus/key`, readable by the owner only; without one the package raises `NotSignedIn`.
- A loop that calls `drive` without a pause is slowed down to what the guard takes, 7 messages a round.
- Words of a state that a later robot may send are read as `not_known`, and unknown messages and fields are left out, also while a movement goes on.
- **A program that stood still itself keeps its `Robot`**, for example while it loaded a model and no thread of it ran. What the robot sent meanwhile is read first, and only who then sends nothing counts as silent. Control has ended by then, with the reason `silent`.
- **For `https` the package trusts only the robot's certificate**, read from `~/.config/hexodus/certificate.pem`, or from the file named in `HEXODUS_CERTIFICATE`. Without it the connection fails and the message says where to get the file. There is no switch to turn the check off. `http://` is accepted only for this computer (the SSH tunnel and the simulator).

**`hexodus.aio` is the same library for programs with an event loop**, [`docs/interfaces/hexodus/aio.pyi`](docs/interfaces/hexodus/aio.pyi): `from hexodus.aio import Robot`, then `async with Robot() as robot, await robot.control("first walk") as c: await c.arm()`. Names and arguments are the same, and a test compares them. There is one implementation: the waiting `Robot` is a cover that runs this form in its background thread, and both move the robot with `moving.py`, as the ROS bridge does. Canceling a call does what Ctrl-C does. A loop that something blocks for half a second stops the robot. Sensors, and what only the web server has, are still read in threads.

A transform function is left out; it can be added without breaking anything (`description.urdf` serves any kinematics library).

**Programs for `client/examples/`**, each run in every build: first ten lines; keep distance; notebook, cell by cell; stream arm targets; walk and move the arm; record joints, IMU and pictures on one time line; color and depth of one exposure; record pictures; own GPU code on gray pictures; tell
somebody when the robot stops; read a sensor without a class; center every joint of any robot; react to errors; log what was accepted, for learning; own gait. 

### 12.3 Web interface

HTTP under `/api/v1` for reading, settings and Stop; everything else that can lead to motion goes over the WebSocket `live`. A generated OpenAPI file describes HTTP; JSON Schemas beside it describe `live` and `sensors`. A browser signs in with the password and gets a cookie; a program sends its application key. Every changing request from a browser must come from the page's own address.

| Request | Does | Needs |
|---|---|---|
| `GET session` | name of the robot, whether this browser is signed in, and `setup` while the robot has no password; if it is, also its own name, and whether an assistant's key exists | nothing |
| `POST login`, `POST logout` | sign in and out on this browser | password; page |
| `GET setup` | the code of the robot's own Wi-Fi, the networks in reach, and why the last one could not be joined | the robot's own Wi-Fi, no password yet |
| `POST setup` | sets the first password (13.4), over a network with `code`, on the robot's own Wi-Fi with `network` and `wifi_password` | no password yet |
| `GET wifi`, `POST wifi` | the Wi-Fi networks in reach; joins one, answered when the robot is in it or not | page; joining with all motors off |
| `POST wifi/forget` | takes a known Wi-Fi away: `network`, and `confirmed` with the code of a first refusal, `wifi_in_use` or `wifi_last` (13.4) | page |
| `POST computer-name` | changes the name under which the others see this browser's computer | page |
| `POST password` | changes the password, given the current one; signs out all other browsers | page |
| `GET application-keys` | the keys with which the owner's programs sign in: name, when each was made and last used, never the key | page |
| `POST application-keys`; `POST application-keys/{id}` | one more key, `{"name":"Laptop"}`; another key in the place of this one, which then stops working. The answer shows the key, once | page |
| `DELETE application-keys/{id}` | deletes a key | page |
| `GET state`, `GET stops` | state; last stops with reasons | page or key |
| `GET robot` | name, `round_seconds`, joints (limits in force, speed, group, direct; for a gripper also its closed and open angle), pose ranges, battery thresholds, largest tilt, actions (which of walk, pose, stand, lie_down, joints, gripper exist, derived from the robot file), named arm poses and their titles where the name does not serve, sensors with their kinds, release and interface version | page or key |
| `GET robot/urdf` | the drawing | page or key |
| `GET robot/model` | what the robot looks like, part by part, for the page; its form may change | page or key |
| `GET computer` | the board: temperature, load, memory, storage, time since its start, whether the clock is set, network with the strength of the Wi-Fi in dBm and in `bars` from 1 to 4 | page or key |
| `GET meters` | for finding a fault: processor with each core, clock, memory, GPU, temperatures with the points where the computer slows down and switches off, its supply, card, network, USB, rate, age and reconnects of the sensors, counters and lost answers of the guard, processor time, memory and restarts of our programs. What the computer cannot tell is absent. Measured when asked, at most once a second (8.5) | page or key; assistant |
| `POST display` | a text of up to 18 characters on the second line of the small display, for `seconds` in place of name and address; an empty one ends it | page or key |
| `POST stop` | Stop | page or key |
| `GET sensors/{name}/{kind}?as=...` | one item; the body is its bytes, the answer line of 11.6 stands in the header `Robot-Item` | page or key |
| `POST media/picture` | takes a picture and keeps it on the robot | page or key |
| `GET video`; `POST video`, `POST video/end` | whether a video is being recorded, for how long, and why the last one ended; begins one, for `{"seconds":30}` or until its end is asked for; ends it, answered when the file is finished | page or key |
| `GET recording`; `POST recording`, `POST recording/end` | the same for a recording of everything, with its size and the pictures it missed | page, program; the assistant only asks how it goes on |
| `GET replay`; `POST replay` | only for a recording that is played in place of a robot: where it is; pauses it, or goes to a place, `{"paused":true,"at":42}` | page or key |
| `GET media`; `GET media/{name}`, `GET media/{name}/cover` | the pictures and videos on the robot and the space for more; one file, or a part of it with `Range`; a picture for a list | page or application key |
| `DELETE media/{name}` | deletes it | page |
| `GET settings` | settings with their origin, secrets left out; the line and reason of a mistake | page |
| `GET chimes`; `POST chimes` | when the robot is heard, with which notes, and the chimes to choose from; another one for a situation, `{"situation":"ready","chime":"C6:0.2 G6:0.4"}` or `"off"`. Counts at once | page |
| `POST chimes/check`, `POST chimes/play` | the notes of a chime or what is wrong with it; lets the robot play it once, `busy` while it plays one of its own | page |
| `POST settings/battery-warning` | below which charge the robot warns, `{"percent":10}`; counts from the next start | page |
| `POST settings/lie-down-after` | how long the robot stands with nobody in control, `{"seconds":60}`; counts at once | page |
| `GET check`, `GET logs` | system check, run now; log lines of the robot's programs and the last stops as one file, without secrets. It begins with release, own build or not, board, kernel, result of the system check, effective settings and calibration, and the path of the newest set-aside recording | page |
| `GET logs/lines` | some of the same log lines, newest first, each with its time, its part of the robot and, for a line of the system check, the result. `lines` up to 500, `before` a time that an earlier answer gave, `part` one of `camera`, `lidar`, `walking`, `safety`, `website`, `recorder`, `wifi`, `system`. `needs_host` from a host that does not know the request | page |
| `POST calibration` | stores the tilt sensor's rest values; refused unless stopped with motors off | page |
| `GET self-check`; `POST self-check`, `self-check/end`, `self-check/undo` | how the check of the servos goes on, or what the last one found and set; start it (nobody in control; a robot that stands lies down first); end it in order; take back what it had set by itself (motors off, 10.5) | page |
| `GET update`; `POST update/check`, `install`, `go-back`, `restart` | state of releases; look for a new one; the actions of section 15.1 | page |
| `POST update/power-off` | shuts the computer down (15.1). Answers `within`: who still answers after so many seconds did not shut down. Refused while anybody is in control, and by the guard's lock while a servo holds, so also after a Stop of a standing robot | page, program; the assistant only within 10 s after it had control and laid the robot down |
| WebSocket `live` | In: the messages of `web.sock` (11.4) and three of its own (below): take with optional `from_other`, release, allow_assistant, arm, keep, wish, stand, lie_down, motors_off, clear_stop, stop. Out: hello, round, state, event, result | page or key; who may send what is in 10.1 |
| WebSocket `sensors/{name}` | the request line of 11.6; the answer is one text message with the line and one binary message per part | page or key |

- **`live`.** The client's `hello` may give `name` (programs) and `rate`, the states it wants per second: 0 to 30, default 10; with 0 it gets `round` alone. The robot's `hello` adds `kind`, `name` and `interface` to that of 11.4. The browser's `Origin` is checked when the connection opens. A joint path or a gripper command has no message of its own: it is a row of wishes.
- **Three messages exist on `live` only and are handled by `web`.** `ask` (assistant only, with a reason): `web` shows it on every page as the event `asked`, with the assistant's `client` number, and answers after `allow_assistant`, `not_now` or 60 s; the event `ask_ended` takes the question off all pages. `not_now` (page): the answer
  is `not_allowed`, as when no page is visible. `visible` (page, true or false): sent at the start, at each change, and at least once a second while the page sends nothing else. A page that has sent nothing for 3 s no longer counts as visible, because it may have vanished without closing.
- **Bodies.** `src/hexodus_robot/messages/http.py` holds the JSON body of every request and answer. `GET state` answers with the `state` of 11.4, `GET update` with the `status` of 15.1, and `POST update/...` with its `result`. The rest of the POST requests answer 204 without a body, but for the two that make an application key. `POST stop` may carry `{"reason":"..."}`.
- **Connections.** With the application keys together at most 4 `live` and 4 `sensors` connections are open at a time, with the assistant's key 2 and 1; more are refused with `busy`. A `GET sensors/...` counts as a `sensors` connection until it is answered. So of the 16 places at the guard (11.4) 9 always remain for `live` connections of pages; the tenth is refused with `busy`. A client that no longer answers is let go within 15 s, which frees its place.
- **A WebSocket that must be refused or ended is told why**, because a browser cannot read the HTTP answer of a refused one. `web` accepts it, sends one last line and closes it. On `live` that is a `result` with `ok: false` and the code (`not_signed_in`, `busy`, `guard_silent`), on `sensors` the error line of 11.6. After a new password, and after an application key was replaced or deleted, the open connections that were made with the old one get `not_signed_in` with the reason `new_key`. Only a wrong `Origin` is refused with 403.
- **When the guard ends, `web` ends every `live` connection** with `guard_silent`; the clients connect again. So a `live` connection has one guard, one `client` number and one `hello`.
- **How slow the connection is**, a page measures with the answer to a message that has an `id`: `keep` or `wish` while it is in control, otherwise `visible`.
- **Turning off the motors takes two messages.** The first result returns what will happen and a code, valid for 60 s and only while the robot's state is the same; `motors_off` with the code turns them off.
- **The page sends Stop on `live` and as `POST stop` at the same time**; the second one changes nothing, and the list of stops shows one entry until the stop is cleared or somebody else stops the robot too. On `live` a Stop overtakes all waiting messages of its client. Stops over HTTP that the same client sends within 0.05 s are joined into one. One that the guard does not confirm is answered with `guard_silent`, and `web` sends it once more as soon as it reaches the guard again. The page sends `keep` ten times a second while it is in control and visible. After an arrow is let go it repeats the zero wish until the robot is at rest.
- **Sensors.** Names are those of `[[sensor]]` in the robot file; others are refused. `as=raw` gives unaltered pictures to an owner's program; `web` passes the bytes on without reading them. Asking for `gray` costs a third of the bytes of raw color.
- **Slow work never runs in the loop that carries wishes and Stop.**
- **Pictures and videos.** A name that is not of the form in section 6 is refused, so none leads out of the folder. The content type follows from the ending. A video goes on without the client that began it; anybody signed in can see and end it.
- Every page is sent with `Content-Security-Policy: default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; frame-ancestors 'none'`.

"Page" is a browser that is signed in; "key" is a program with an application key, sent as `Authorization: Bearer KEY` with every request and WebSocket. The assistant's key opens what section 12.4 lists and nothing else.

```json
{"error":{"code":"held_by_other","message":"The desktop is in control since 14:02.","holder":{"kind":"page","name":"Desktop"}}}
```

Error codes are part of the interface: `bad_message`, `not_signed_in`, `not_allowed`, `no_lease`, `held_by_other`, `not_armed`, `stopped`, `locked_hot`, `locked_battery`, `supply_off`, `outside_limits`, `too_old`, `newer_stop`, `board_not_known`, `busy`, `not_supported`, `settings_refused`, `tilted`, `joint_silent`, `joint_moving`, `on_trial`, `wrong_posture`, `not_stopped`, `part_missing`, `motion_missing`, `motors_on`, `recorder_missing`, `not_found`, `wifi_wrong_password`, `wifi_not_found`, `wifi_no_address`, `wifi_failed`, `replay`. The full table, with the codes of sensors and updates, is in `contracts/errors.json`; `message` is its sentence, or a more exact one. `no_lease` carries `reason`
(for example `silent`; `idle`: 5 minutes without a command; `taken_over`, `lay_down`, `new_key`, `permission_ended`, `robot_restarted`) and `by`. A test compares these codes with those the Python package knows.

**The page** follows its design, [`docs/page-design.md`](docs/page-design.md). Home is built around the robot's body. It works in current Chrome, Edge, Firefox and Safari on a computer, in a window at
least 1024 pixels wide, with mouse and keyboard. One large Stop sits at the top right on every screen; it always reads "STOP" and acts on press, not on release.
Driving is by arrow buttons or keys that must be held; letting go, a window that loses focus and a hidden page all end the walk. Who is in control is shown when it is not this computer.
A value older than 3 periods is marked, older than 10 is replaced by "no data". Joints, limits and sensors come from `GET robot`, so another robot needs no other page. The page shows an action as possible unless `cannot` in the state names it, so it never repeats the guard's rules. Pictures have a connection of their own and never delay a wish. If the
robot does not confirm a Stop, a red banner says "Robot may still be moving". The page says "Stopped" only after the robot has confirmed it. "Shut down", the last entry of the menu, asks once, lays a standing robot down, and then a page of its own counts the seconds that the robot named, then sends the person to the robot's display, because silence does not show that the computer is off, or says that the robot did not shut down.

### 12.4 Assistant tools (MCP)

The assistant connects over SSH with a key that can do nothing else: `restrict,command="nc -N -U /run/hexodus/mcp.sock"` in the key file of an SSH account of its own. `restrict` switches off port forwarding and terminal [S4]. The command runs through the account's
shell, so this account has a plain one, but its key can start nothing else. Only this account may open `mcp.sock`. systemd starts one `hexodus-mcp@.service` per connection (`Accept=yes`) inside the release, under another account, which holds the assistant's key for `web`
and has the same restrictions as every program. The socket unit has `MaxConnections=2` and the service `MemoryMax=128M` (it used 73 MB of its own on a laptop; not measured on the Nano), because systemd's own default is 64 connections [S1]. The setup file names the assistant's SSH key. The tools are a thin layer over the Python client
(record [0015](docs/decisions/0015-assistant-over-ssh-with-permission.md)).

| Tool | Does | Refused when |
|---|---|---|
| `get_state` | State, who drives, battery, warnings, last stop in one sentence | -- |
| `take_picture` | One color picture with its age | camera absent |
| `save_picture`, `record_video(seconds)`, `end_video` | Keep a picture or a video on the robot for the owner. The assistant gets a name, not the file. While a video is recorded every page shows it | camera absent, storage nearly full, a video is being recorded already |
| `get_meters` | How computer, sensors and programs are doing, one value a line, by the names of `GET meters` | -- |
| `look_around` | Nearest distances in eight directions, without the robot's own parts; backward "not known" | lidar absent |
| `request_control(reason)` | Asks on every open page; waits up to 60 s | the owner does not allow it, or no page is open |
| `move(forward, left, turn, seconds or meters or degrees or steps)` | Sound, then at most 10 s of walking; speeds in meters and degrees a second. What would take longer is refused before it begins; at most 12 steps. Says when the robot was slowed down to its limit; reports the distance as calculated, not measured, also after an early end | no permission, not armed, stopped |
| `posture("stand" or "lie_down")` | As named | the same |
| `shut_down` | Lays the robot down and shuts its computer down. For when a person asks; its answer says that only somebody at the robot can turn it on again | no permission, stopped, it does not get to lie |
| `release_control` | Gives control back | -- |
| `stop(reason)` | Stop | never |

No tool arms, clears a stop, turns off the motors, changes a setting or gives permission. The guard would refuse it as well.

---

## 13. Settings and secrets

A robot gets its password and its Wi-Fi in a browser (13.4), or from the **setup file**, which the owner edits on the card. The **settings file** says how the robot behaves.

### 13.1 The setup file on the card

A small partition of the card, `ROBOT-SETUP`, can be opened on any computer (FAT format). Nobody needs to change its file `setup.toml` for a first start, but the file must be there and without a mistake. It is for several robots alike, for SSH keys, and for a forgotten password: edited with the card in a computer, or over SSH, and the robot restarted. The partition is an ordinary data partition; as an "EFI system partition" Windows and some Linux desktops hide it.

```toml
format = 1
name = ""                            # empty: robot- and four characters made at the first start
sign_in_password = ""                # at least 15 characters; erased once applied. Empty: chosen in the browser
web_server = true                    # false: no page and no setup in a browser
ssh_keys = ["ssh-ed25519 AAAA... laptop"]
assistant_key = ""                   # public key; empty: no assistant

[wifi]
network = "home"
password = ""                        # erased once applied
country = ""                         # two letters; empty: only channels allowed everywhere
```

The setup service reads it at every start, before the network and our programs:

1. **Check all of it, then apply all of it or nothing.** A mistake, an unknown name or a damaged file changes nothing: what was applied before stays in use. On a first start that means that nothing opens: no page, no setup in a browser, no Wi-Fi of the robot's own, no name. The display and `result.txt` name line and reason, and the owner corrects the file and starts the robot again. A missing file is refused in the same way, and a partition that is not found counts as one. The Wi-Fi comes first, because the network tool may still refuse it. After that only a full or broken card can stop the applying in the middle: the result then says "only in part", and every start tries again.
2. **Apply.** The password is kept as a hash; the certificate and the assistant's key for `web` are made here; SSH keys and Wi-Fi go to the host. An empty password or a missing line changes nothing. A listed key is let in, and a key taken off the list is not. A new password signs out every browser.
3. **Erase.** First the results are safely on the card. Then both passwords are overwritten, the file is written again without them, and other files a text editor left on this partition are deleted. A power cut at any point leads to the same steps again at the next start. What the file had to become is noted before, because FAT can lose a file whose place is being taken.
4. **Tell.** `result.txt` beside the file, the robot's display and the system log say "applied" or name line and reason, never the text of the line. A Wi-Fi that could not be joined is told in `result.txt` and on the display, with the reason. `result.txt` also holds the robot's name and the certificate's fingerprint; the certificate lies beside it. The display shows the name too.

- **`forget` in `[wifi]`** takes known Wi-Fis away, each name once as long as it stands there: one that is joined again later stays. Without `only_cable = true` one that the robot knew before has to be left: a network that the same file names may be mistyped, and is not tried first.
- **Old names.** `page_password` is read as `sign_in_password` and `page` as `web_server`; `result.txt` says what to write now.
- **Who can read it.** On the robot only the administrator: the partition is mounted for that account alone, and `web` cannot reach it. Outside the robot anybody who holds the card. Only the partition of the card the robot started from is read, never a USB stick.
- **What erasing cannot do.** A memory card keeps old blocks that a laboratory may still read, and a refused file keeps its passwords until it is corrected; the result says so. The Wi-Fi password must stay on the robot in readable form, in the host's network file, for the administrator only.
- **Holding the card is holding the robot.** The card is not encrypted. Someone who has it can add a key or set a new password; that is also the way back in for the owner.
- The owner's SSH account has no password and may act as administrator without one. So the owner's SSH key is the key to everything, and a program started from that account is not held back by the rules of section 10.

### 13.2 The settings file

One model in Python (Pydantic) defines every setting with type, range, unit and a sentence of explanation. The check and the reference page come from it (record [0013](docs/decisions/0013-one-settings-file-tighten-only.md)).

```toml
# /etc/hexodus/robot.toml
format = 1
robot = "rospider"
board = "jetson-nano"
power = "lipo-3s"                    # thresholds of the battery; or "bench-supply"
lie_down_after = 60                  # seconds that it stands with nobody in control: 10 to 600
battery_warning = 10                 # percent of charge below which it warns: 5 to 50

[chimes]                             # another chime for a situation, or "off"; what is left out stays as delivered
sleep = "C7:0.12 G6:0.15 E6:0.21 C6:0.42"   # note and octave, then seconds; -:0.2 is a rest
battery_low = "off"

[limits]                             # may be tighter than the robot file, never looser
walk_speed = 0.10
joints = { lf_hip = [-0.40, 0.40] }

[ros]
enabled = true
transport = "fastdds"

[motion]
program = "legged"                   # ours, or the name of a folder in /etc/hexodus/gaits/

[camera]
mode = "auto"                        # auto, off
[recorder]
keep_gib = 4
```

`walk_speed` caps forward and sideways speed alike; there is also `turn_speed`. A limit that leaves no room for a stored motion, such as standing up, is a mistake too.

**Two kinds of mistake are forgiven: chimes, and entries of the calibration (10.5).** A text in `[chimes]` that cannot be played counts as if it were not there; the page and `python -m hexodus_robot.settings` name the line, and the robot moves. A name in `[chimes]` that does not exist is an ordinary mistake.

**What the programs read** is one file, `/run/hexodus/settings/settings.json`, written by `python -m hexodus_robot.settings join`: `owner` (the settings above with their defaults), `speed` (x, y, turn in force), `joint` (for each joint `limits` in force, `zero`, `offset`, `calibrated`), `tilt`, `origins` (which file set what), `chimes` (the notes of each: when, hertz, seconds), `ignored` (the chimes and the entries of the calibration that cannot be used), and `refused`, the list of mistakes. With a mistake the other fields hold the last good settings,
kept in `/var/lib/hexodus/settings/settings-good.json`, and the guard does not arm while `refused` is not empty. `join` begins by putting the values of the release in the place of the old file, with one entry in `refused`: when it cannot finish, those hold, the page says so, and the guard does not arm. While a release is on trial the file `/run/hexodus/on-trial` exists, and the guard does not arm either.

**What this robot is** stands beside it in `about.json`, readable by every account: `robot` (the answer of `GET robot`, which the web program takes from here), `urdf` (the drawing) and `sockets` (the socket of each sensor, 11.6). So a program needs no web server to know joints, limits and drawing. Only the web program adds what it alone knows: `own_build`, and a `lie_down_after` set on the page since. Format: `contracts/schemas/about.json`.

```toml
# /var/lib/hexodus/web/calibration.toml
format = 1
[joint.lf_hip]
range = [-0.52, 0.55]                # radians, corrected by zero
zero = 0.01                          # what the uncorrected joint shows in the drawn zero pose; subtracted from every reading
offset = -5                          # stored in the servo at that time
[tilt]                               # means at rest on level ground, body axes
acceleration = [0.1, 0.0, 9.8]
turn = [0.0, 0.01, 0.0]
```

Later layers win over earlier ones, except that limits can only get tighter:

| Layer | Where | Written by |
|---|---|---|
| Defaults | in the settings model | release |
| Board file, robot file | in the release | release |
| Calibration (10.5) | `/var/lib/hexodus/web/calibration.toml` | `web`: the tilt sensor, and what the self-check finds about the legs; joints also by hand, on a terminal. `calibration-before.toml` beside it: the joints before the first change by the self-check |
| Owner's file | `/etc/hexodus/robot.toml` | owner |
| Set on the page | `/var/lib/hexodus/web/page.toml`: only `battery_warning`, `lie_down_after` and `[chimes]`, each only while it differs from the owner's file. A damaged one is ignored | `web` |
| Secrets | `/etc/hexodus/secrets/`, one file per use | setup service; `web` for password, application keys and sign-in cookies |

- A mistake is refused with file, line, reason and allowed range. Unknown names are mistakes. Nothing is guessed. The last good settings stay in use, as a whole, so that page and sensors work; page and system log name the line. **The guard refuses to arm until it is corrected**, because the refused file may hold a limit the owner has just tightened.
  **So a limit that was meant to become tighter is not tighter yet**, and the page shows a Caution.
- **Limits are checked twice, by different code**: when the layers are joined (Python) and when the guard starts (C++, against the limits built into the release). If they disagree, the guard watches and does not arm.
- No limit is a ROS parameter, a web request or a tool argument. The page stores the rest values of the tilt sensor, below which charge the robot warns, and its chimes, nothing else. Settings are read at start; what the page stores of the chimes and of `lie_down_after` counts at once. After another change the owner presses "Restart programs" on the page, which works only while every motor is off, or the servo supply is off, or restarts the programs over SSH, with the robot lying down.
- **Secrets** are the hashes of the password, the application keys and the sign-in cookies, the assistant's key, the certificate key and the SSH keys. Without an assistant's key there is no assistant. They are never in the release, the repository, logs, recordings, state messages or downloaded logs. All but the owner's password and public keys are made on the robot.
- **SSH and network** settings belong to the host. SSH is not on the page: `sshd -t` tests a configuration before use. The page can add a Wi-Fi (13.4), which is kept once the page was opened through it, and take one away, and nothing else of the network; for the rest, `netplan try` returns to the old network unless it is confirmed within 2 minutes. A new Wi-Fi is added
  beside the earlier ones, so a mistyped one takes nothing away.

### 13.3 Files between host and release

**Every program makes files only in folders of its own**, which the host makes for its account; nobody else can write there. The folders above them, with what the host tells, belong to the administrator. So no program can take a name that another one needs, not even while it is free. A new sensor program gets its folder the same way.

| Account | Folders |
|---|---|
| administrator | `/run/hexodus/`: `setup.json`, `network.json`, `network.sock`, `on-trial`, `host-update`, `update.sock`, `mcp.sock`, and `release/`, where the release is mounted |
| guard | `/run/hexodus/guard/`: its sockets and notes |
| settings | `/run/hexodus/settings/`, `/var/lib/hexodus/settings/` |
| web | `/run/hexodus/web/`: `api.sock`; `/var/lib/hexodus/web/`: calibration, what was set on the page, and list of stops; `/etc/hexodus/secrets/web/` |
| camera, lidar | `/run/hexodus/sensors/camera/`, `/run/hexodus/sensors/lidar/` |
| recorder | `/run/hexodus/recorder/`: `recorder.sock`, made by systemd for this unit; `/var/lib/hexodus/recordings/`, with `media/` for pictures and videos |

The setup service (host) and `web`, `mcp` and `guard` (release) meet in these files. Names and content belong to the host's number (15.1).

`/run/hexodus/setup.json` is written by the setup service at every start, before our programs:

```json
{"format":1,"page":true,"ok":false,"message":"setup.toml, line 4: the password has fewer than 15 characters"}
```

`page` is what holds now, also after a refused file; `short`, if there, is the reason in at most 18 characters. `web` opens its port only when `page` is true; without this file it stays closed. The robot's name is the computer's host name. `web` shows on the display, in turn, name and address, or `Web page: off`; after a mistake `Setup file line 4` and the reason; during the first setup what 13.4 says.

| File in `/etc/hexodus/secrets/` | Content | Written by | Read by |
|---|---|---|---|
| `web/password` | the only sign that the robot has a password. One line, `scrypt$16384$8$5$SALT$HASH`, the last two in base64: 16 and 32 bytes | setup service, network service, `web` | `web` |
| `web/keys.json` | for each application key its name, its SHA-256, and when it was made and last used. The keys are random, so a slow hash is not needed. The last use is written at most once an hour, to spare the card | `web` | `web` |
| `web/program-key` | SHA-256 of the one key of a release before this one. It goes on working, as the key "Programs", until it is replaced or deleted; then the file is deleted too | an older release | `web` |
| `web/assistant-key` | the same for the assistant's key | setup service | `web` |
| `web/sessions.json` | signed-in browsers; its layout is known to `web` alone. The setup service deletes it with a new password | `web` | `web` |
| `web/certificate.pem`, `web/certificate-key.pem` | certificate of the robot and its key | setup service | `web` |
| `mcp/assistant-key` | the assistant's key itself, for the variable `HEXODUS_KEY` of `hexodus-mcp@.service` | setup service | `mcp` |

Two more files of the host are not in `setup.json`, because older releases refuse a field that they do not know. The empty file `/run/hexodus/short-address` says that the page is reached without a port (section 14). `/run/hexodus/name-in-network` holds what avahi answers to `GetHostName`, asked every minute: when another computer had the name first, avahi puts a number behind ours, and display and system check tell it.

The host makes the empty file `/run/hexodus/host-update` when a newer host system waits for the next start; the system check tells it.

The folder `web/` belongs to the account of `web`, `mcp/` to that of `mcp`; nobody else may read them. A missing file means "none": no sign-in, no programs, no assistant.

### 13.4 First setup in a browser

While `web/password` is missing, `web` answers nothing but the setup: no state, no camera, no control, no assistant, no application key. The **network service**, a host program as administrator, runs from every start until nothing is left to do, and again when something is asked on `network.sock`. It moves nothing.

- **Two codes** exist only while there is no password, for an hour after the start, and are new at each start: 8 signs for the page, 12 for the robot's own Wi-Fi, from the system's random source and an alphabet of 25 signs without look-alikes. They stand in `/run/hexodus/network.json`, which only `web` can read, and on the display. On a computer
  without the display the console shows them, never the log. `web` compares in constant time and counts a wrong code like a wrong password: 10 a minute per address.
- **With a network** the setup is on the HTTPS port, behind the 8 signs. It takes the password alone; the browser is signed in at once.
- **Without one**, 30 s after the last address went away, the robot opens **its own Wi-Fi** on `wlan0`: WPA2 with the 12 signs, on channel 1, 6 or 11, the quietest, allowed in every country. It is the same `wpa_supplicant` with a small file in memory, and `systemd-networkd` hands out addresses from 192.168.7.1, without a router or a name server. On this
  interface the firewall lets in only that and port 80, which leads to port 8081. There `web` serves the one plain page, bound to the interface, for the host and origin `http://192.168.7.1` only: password and home Wi-Fi in one step. It closes as soon as a cable brings an address. If `wpa_supplicant` dies, everything is taken back and opened again 10 s later.
- **Joining.** The robot has one radio, so it leaves its own Wi-Fi before it tries the other. The Wi-Fi is tried from memory: a file in `/run/netplan` hides the one of the same name in `/etc/netplan`. When the robot has an address, password and Wi-Fi go into a note on the card, `first-wifi.json`, and then the password to its place; the Wi-Fi stays in memory. When a request of a signed-in page arrives at the robot's address in it, `web` says `keep`, and the Wi-Fi is stored. At a start that
  finds the note, nobody may have signed in: then nobody reached the robot there, and the password goes. The robot is new again and opens its own Wi-Fi. If somebody did sign in, by cable, or the power went before `keep`, the password stays. The Wi-Fi is tried from memory once more and never stored without `keep`; a Wi-Fi that the robot knows for good, or another one that was tried on the page, takes its place. A Wi-Fi that the robot knew from a setup file needs no password and no note. So a power cut, and a Wi-Fi in which the owner cannot reach the robot, leave it either new or set up. If it cannot join, its own Wi-Fi comes back with the same code, and the page says why. The password is then kept in memory as a hash.
- **Later**, a signed-in page can have the robot join another Wi-Fi, with all motors off. The update service's lock at the guard (15.1) holds meanwhile, so nobody can make it stand up. When it cannot join, the earlier network returns. When it can, its owner may still not reach it there, as in a guest network that keeps its devices apart. So the new Wi-Fi stays in memory, in the file in `/run/netplan`, until a request of a signed-in page arrives at the robot's address in it; then `web` says `keep` and it is stored beside the earlier ones. Until then a start of the robot brings back the earlier one.
- **Taking one away.** `networks` lists the known Wi-Fis, and which one the robot is in. `forget` takes one away. One in use is refused with `wifi_in_use`, and the last one with `wifi_last`, because a robot that has a password never opens its own Wi-Fi again and is then reached by cable only. The page shows that text and sends the request again with the code in `confirmed`. The one in use needs all motors off, as joining does.

`network.sock` is the only door from `web` to this. It takes six requests, `networks`, `set_up`, `try`, `keep`, `forget` and `join`, one per connection, and no other field than the setup file could hold; the same code checks both. `set_up` is refused once there is a password, `try`, `join` and `forget` before. `join` stores at once: it is what a release asks that does not know `try`, and what a newer release asks of a host that does not. `web` lets at most 4 requests wait for the network service and refuses more with `busy`.

```json
{"t":"set_up","password":"four long words here","network":"Home","wifi_password":"only an example"}
{"t":"result","ok":false,"error":"not_allowed","message":"This robot has a password now. Sign in with it."}
```

An older host has no `network.json`: `web` then has nothing to set up, and says "not supported" to a request for a Wi-Fi. One that cannot take a Wi-Fi away leaves out `known`, and the page then offers nothing.

---

## 14. Security

| Matter | Rule |
|---|---|
| Open on a fresh system | The page's HTTPS address with the locked setup screen (13.4), the answer to `robot-7f3a.local` (UDP 5353), and SSH, with a key only; no password login, no root login. A firewall drops the rest, as a second barrier. With `web_server = false` SSH alone |
| First setup | Needs a code that only the display shows, or the Wi-Fi whose password only the display shows. For an hour after a start, and never again once there is a password. What remains is listed in [SECURITY.md](SECURITY.md#who-could-disturb-the-first-setup) |
| Page | The page and the name are answered: `https://robot-7f3a.local`, see below, unless the setup file says `web_server = false`. Then `web` listens only on a local socket file; programs on another computer can reach it through SSH: `ssh -L 8080:/run/hexodus/web/api.sock robot` |
| Address of the page | `https://robot-7f3a.local`, without a port. `web` has no right to a port under 1024, so the firewall sends 443 to its 8443, and 80 to its 8080. A browser that comes to 80 gets one short page, whatever it asks for: why the next screen warns, and "Continue" to `https://` and the robot's own name, or its number for who came by that number, because the name may not work there; never the name that the request gave. It tells the steps of the browser that asks (its `User-Agent` header; all of them when that is not clear), and offers who came by name the number too: on a Mac, Safari opened this page by name and hung on `https://` with the same name, while the number worked (2026-12-31, cause not found). A browser that trusts or has accepted the certificate goes on by itself. A request to `/api` is sent to `https://` without the page. A browser that asks for the page at `robot-7f3a.local:8443` is sent to the short address, so that one robot is one app; `/api` answers there too, for programs. By number both stay open. With an older host system the page is at `:8443` as before, and the robot shows that |
| Certificate | Made on the robot for its name. The browser warns at the first visit. The owner copies the certificate over SSH, or from the card, and installs it, and the warning does not return; or compares the fingerprint the browser shows with the one read over SSH or in `result.txt`. The key that signed it is deleted at once, so it can sign nothing else. It is valid for 825 days, the most Apple's systems accept, counted from the release's date if the clock is behind it. The system check tells 60 days before the end; a start in the last 30 days, or with a new name, makes a new one, and the browser warns once more |
| Plain HTTP over the network | Only the one setup page on the robot's own, encrypted Wi-Fi, whose password was on the display. Not offered anywhere else (record [0010](docs/decisions/0010-web-access.md)) |
| Password | One, for the owner; no user names, no roles. None until the owner chooses it (13.4), and without one nothing can be signed in to; at least 15 characters; the first setup and the setup file also refuse what everybody would try first: one text repeated, a row of keys, the examples of our guide, the robot's own name and code; stored as a slow salted hash: `scrypt` from Python's standard library with N=2^14, r=8, p=5, which needs 16 MiB [S9]. One check at a time for the whole robot, in a thread of its own, in the order in which they came; for somebody who has gone nothing is checked. 10 checks a minute per address, for IPv6 from outside the robot's own networks per /64. **This does not hold back a device in the home network that takes many addresses**: it can try as fast as the robot checks, about 0.1 s of work each, and only the length of the password protects against that. A limit for all together would let any guest keep the owner out, so there is none; during such a flood a sign-in waits its turn. All this concerns new sign-ins only, never a browser that is signed in, so nobody can take Stop away |
| Many connections | `web` keeps at most 200 open, and of these at most 120 that have not signed in, because each of those can make it hold half a MB. When one more comes, one that has not signed in is closed: the oldest one of the address with the most, where addresses with up to 6, as many as a browser opens, count alike and an IPv6 /64 is one address; then one of a program. A signed-in page is never closed for that |
| Signed-in browsers | A random value in a cookie (`HttpOnly`, `Secure`, `SameSite=Strict`), stored on the robot as a hash with the computer's name. It ends 90 days after its last use and never while its page is open. A sign-in works also when the cookie cannot be stored, for example on a full card; it then lasts until `web` restarts |
| What the page leaves in a browser | A manifest, so that it can be installed, and a service worker that keeps no file. When the robot does not answer within 5 s, the worker shows a page of its own that says so and goes on when the robot is back. The page itself always comes from the robot, so an old one cannot drive a newer robot. A tab that was kept open or frozen compares its own script with the one the robot serves now, and loads itself anew before it takes control. The manifest is answered by `web` with the robot's name. The rule `default-src 'self'` covers both files. [How to take the worker away](docs/how-to/release.md#take-away-the-program-that-the-page-leaves-in-browsers) |
| New or forgotten password | Changed in the page's settings, which signs out all other browsers; or set with the setup file, which signs out every browser. The page closes those connections at once; if one of them was in control, the robot settles as after a lost connection. It does not change the application keys or the assistant's key |
| Lost laptop | From another computer, over SSH or with the card in it: in the setup file take out the laptop's keys (the owner's and the assistant's), set a new password, restart. Then delete the laptop's application key on the page |
| Programs | On the robot itself two groups of the system, `hexodus-ros` and `hexodus-sensors`, in place of a key (12.2); only an administrator puts an account into them. Everywhere else one application key for each of the owner's programs or computers, or one for all, 20 at most, stored as hashes. A key cannot clear a stop, turn off the motors, take over, allow the assistant or change the password. Asked for on the local socket and through the SSH tunnel too. Made on the page and shown once. A key that is replaced or deleted ends its connections at once, those of no other key; if one was in control, the robot settles. That does not end programs on the robot that use the two groups |
| ROS 2 | Private network with loopback only. Not a safety barrier: limits lie below it |
| System accounts on the computer | One per program of ours; no shell; no administrator rights; read-only release. The one account with a shell beside the owner's is the SSH account for the assistant, whose key can start only the connection to its socket (12.4) |
| Updates | GitHub's signature is checked before unpacking: our repository by its number, our workflow, the tag of this version. Unsigned software comes only over SSH, and is shown as such. `web` can only ask; section 15.1 |

**Three limits of this.** Whoever breaks into `web` can drive, but only within the limits, and K1 still stops the robot; can install any signed release that is not older than the highest this robot had, which is every one on a robot that only ever had own builds, or go back one, which may be an unsigned one that the owner put there, but nothing else on the computer. Whoever has the owner's SSH key has the robot. An assistant that can read an application key of the owner or the SSH key has that key's rights, not the assistant's; keep both out of its reach.

---

## 15. Updates and versions

### 15.1 Updating the release

- Releases lie side by side, at most three: good, previous, on trial. One line on the card names the good one, another the one on trial. Files are replaced in one step.
- A release on trial starts **once**. Only the self-check marks it good: guard watching, web answers on its socket, every sensor present before is present now, and every joint answers or the supply is off, if that was so before. So a robot whose control board has no power can be updated too. The self-check needs no internet and moves nothing. If the self-check itself, or the update service in the middle of a change, crashes, is killed or hangs, systemd starts the way back. Until it is marked good, the release refuses to arm, with `on_trial`. A power cut
  during the trial therefore leads back by itself (record [0017](docs/decisions/0017-updates-with-a-trial-start.md)).
- A release never rewrites a file of the owner; older formats are converted in memory at each start. When the calibration needs a newer format, the older file stays beside it.

**What a release may expect of the host.** Each release carries its own unit files. When the setup service mounts a release, or the update service for an installation, it links them into `/run/systemd/system` before starting them [S1], so programs and units change and return together. These belong to the host: accounts with fixed numbers, device rules, the
messages of `update.sock` and `service.sock`, names of secret files, the attach folders for GPU libraries and for the camera library with its adapter, and the setup and update services. The host has one number for this set, `host = 2`. The signed list names the number the release needs. The update service refuses a release that
needs a newer one and says: run the host script ([how](docs/how-to/own-release.md#a-release-that-needs-a-newer-host)).

**The update service** is a small program on the host, outside every release, so that a bad release cannot break the way back. It runs as administrator, is started by a request on `update.sock`, and only the account of `web` may connect. A request is one line of JSON, at most 200 bytes. It accepts these seven and
refuses everything else, unknown fields included:

| Request | Does | Refused when |
|---|---|---|
| `{"t":"status"}` | tells the running, the previous and the newest known release, the host's number and the last result | never |
| `{"t":"check"}` | asks the project's release page, whose address stands on the host, for the newest release | no internet |
| `{"t":"install","version":"1.3.0"}` | fetches, checks and tries this release | not three numbers; the one that runs; lower than the highest signed release that was ever good here; not signed by our workflow; needs a newer host; not locked |
| `{"t":"go_back"}` | first checks today's settings with the checker of the older release, as for an install, and names a line it would refuse; then tries the previous good release, already on the card | there is none; a setting would be refused; not locked |
| `{"t":"restart"}` | restarts our programs, after a change of settings or a calibration | not locked |
| `{"t":"power_off"}` | shuts the computer down. At the very end systemd runs `/usr/lib/systemd/system-shutdown/hexodus-display`, which writes "Safe to switch off" on the display | not locked |
| `{"t":"logs"}` | sends the last 7 days of our programs' log lines, at most 50 MB | never |
| `{"t":"logs","lines":"200"}`, with optional `"before":"1798674752123456"` and `"part":"camera"` | sends the newest so many of the same lines, 500 at most, one JSON object each with `time`, `part` and `text`; when all of these were written at one time, all of that time, however many; those before a time in microseconds since 1970; those of one part | never |

- **Answers.** One request, one answer, then the connection is closed. An action is answered as soon as it is accepted or refused, `{"t":"result","ok":true}`; how it goes on is asked with `status`, which gives `running`, `good`, `previous`, `trial`, `newest`, `host`, `doing`, `step` and `last`, and with `origin` and `previous_origin` who built the releases. The answer to `logs` gives `bytes`, and the text follows. An older host answers `logs` with `lines` with `bad_message`. These messages have no `v`: the host's number covers them.
- **Lock.** The service asks the guard itself, never the page. The guard grants a lock only when every servo is known to be limp, or the servo supply is off, as on the bench; it then refuses to arm until it is restarted or the service's connection closes. So nobody can make the robot stand up between question and restart. For `power_off` the service keeps the lock after the computer took the order, until the guard has ended; `Before=hexodus-guard.service` makes systemd end the guard first. If the shutdown does not begin within 60 s, it gives the lock back, and `last` says so. A guard that does not answer counts as "no".
- **Signature** (record [0025](docs/decisions/0025-releases-signed-by-github.md)). What is signed is a short list: name, version, board type, host number, size and SHA-256 of the file. GitHub signs it when `.github/workflows/release.yml` builds a version tag, and the signature lies beside the list as `NAME.list.sigstore.json`. The project keeps no key.
  - The host checks it with GitHub's own program `gh`, with the network cut off. Asked for are: our workflow, the tag of exactly this version, a computer of GitHub, an entry in the public log. `gh` compares repositories only by name, which somebody else could take one day, so the host itself compares the **number** of the repository. All of that must stand in one and the same record.
  - The rule is `/usr/lib/hexodus-host/trusted-build.json`. Every `host/install` replaces it. A fork has another number: its release is refused, with its name in the answer.
  - `trusted-root.jsonl` beside it holds the public keys of Sigstore, which signs for GitHub, and only of its public part. Before each look for an update `gh` fetches newer ones as the account that downloads, checked against a root of its own. If that fails, the last ones stay in use. They count only until a newer host brings other keys, so running `host/install` again cures a robot that could not fetch any for long.
  - An account without rights downloads into `/var/lib/hexodus-fetch/`, the only place it can write; the service copies the finished file into a folder only it can write, checks it *there*, and only then mounts it. Name, version and board type must be the ones asked for.
- **No older ones.** The line `highest` in the notes names the highest signed release that was ever good on this robot. The page installs none below it, so nobody can bring back a repaired hole, also after the robot went back by one. A release from before origins were recorded counts like a signed one. An own build sets no limit, so that signed software can always return: a robot that never had a signed release takes any. Only going back itself may lead to an older one, or to an own build.
- **Own builds** come over SSH and need the word `--unsigned` ([how](docs/how-to/own-release.md)); without it a missing or wrong signature is refused, for the administrator too. The robot calls such a build `1.3.0-own.3f2a91c0`, with the beginning of its checksum, so it never passes for the signed 1.3.0. The page cannot bring one: a release brings its own system services, so whoever may install any release has all rights.
- **Origin.** Beside each release lies who built it: repository, commit, run at GitHub and time; or who put it there, as the command said. A system that is built with a release names nobody, because it may go to others. **Settings**, **System** shows it, and so does `python3 -m hexodus_host status` over SSH, which an unsigned release with a page of its own cannot change.
- One request at a time. Nothing in a request becomes a file name, an address or a command, except the checked version number.
- If the page itself is broken, SSH remains: the good release is one line in `/var/lib/hexodus-host/release`, and [a how-to](docs/how-to/own-release.md) says how to change it, also to a release the owner built.
- **What belongs to the host lies apart**: in `/var/lib/hexodus-host/` and `/etc/hexodus-host/`, which only the administrator can write. No account of our programs can change which release starts.

### 15.2 Updating the host

- **The Nano's system is replaced as a whole** (record [0020](docs/decisions/0020-the-card-described-by-files.md)). Files in `boards/jetson-nano/` describe it. A newer one, with a later package date or kernel, is built and written to the second system partition and tried once. GitHub builds and signs one with each release, packed in one file. The running system checks it as it checks a release, before anything is erased, and a list signed for a release does not count for a system, nor the other way around. Without a signature it needs `--unsigned`. `system` in the answer to `status` tells where it is from; a system that came with the card says nothing, because nobody on the robot could check it. If it is not healthy after one minute, the next start uses the old one. Nothing is installed
  into the running system. The points on automatic updates below are for boards whose maker supplies the system.
- Security updates of such a host are installed automatically, **except kernel and GPU driver**. Those are held, because they are what breaks a Jetson. The update job runs at the lowest processor and card priority. The restart helper is set to list only, and the computer is never restarted by itself, so nothing restarts during a walk. Updates take effect at the next start.
- Once a month a maintainer decides about kernel and driver in one line of `boards/<name>/README.md`. The monthly rebuild of the release, which brings fixes in Ubuntu, ROS and Python packages, is automatic and tested in simulation. It is published as a patch release only when a fix concerns something reachable from the network, or
  the guard. A patch release runs `tests/board/` only; the full list of section 17 is for minor releases.
- **Kernel of the Nano.** It follows one long-term series: 7.3, supported to October 2028 [S10]. The GPU driver builds and runs on it (20.3). The next choice would be 6.18, supported to December 2028. If neither works, the README says so, and the Nano belongs behind a home router like the fallback.
- **What is the owner's** has a partition of its own on a newly written Nano card, `robot-data`: recordings with pictures and videos, `/home` and `/srv`. Both systems show it in the same places, and `put-on-spare` leaves it alone. A system that cannot open it starts all the same; it waits 30 s for it, which begin after the check of the system's own partition, however long that takes. A card without it works as before: then `put-on-spare` copies all of that but the recordings. In both cases it lists, before it writes anything, what will not be carried over: packages, and files and links in `/etc`, `/usr/local`, `/opt`, `/root`, the tables of cron and `/home` that are newer than the system.
- **A cut of the power at any moment** must leave a Nano that starts. Its running system is opened read-only, checked and repaired, and then opened for writing. The first partition, which the old kernel in the built-in memory opens for writing, is written only for moments. A system that the starter cannot open it repairs, with `e2fsck` on that first partition, and only when that does not help it takes the other one: on a new card there is none. The reason is the first block of an ext4 partition. Its checksum stands in another sector than most of what changes, and the kernel tests it before it reads the journal, so a write of it that was cut off closes the whole partition. The first partition itself nobody could repair. On a newly written card it has no such checksums, and half a block does no harm. A repair that is cut off begins again at the next start. So that it has little to lose, `make-image` has put the large folders in order, which the first repair would do otherwise. For ten minutes after a start, once a minute, a new system asks whether it is healthy: no failed unit, a network, and guard and web program that answer.
- **Only the Nano's host has an automatic way back.** On other boards a second memory card is the way back. This is a known gap: automatic host rollback on four kinds of board is more than two people can keep alive (judgment).
- On the fallback the 4.9 kernel gets no security fixes. Such a robot belongs behind a home router and nowhere else.

### 15.3 What carries a version

| Interface | Marked by | Rule |
|---|---|---|
| Release | `1.4.2`, semantic versioning | Major: something public was removed. Minor: added. Patch: repaired. Versions start at 0.1.0; before 1.0 a minor release may change a public interface |
| ROS names and types, web `/api/v1` with the JSON Schemas of `live` and `sensors`, those of `ros.sock` and `about.json` for programs on the robot, Python package, tool names, setting names, error codes; experimental until 1.0: `Body`, `Observation`, `Wish` and `Plan`, compute interface | stored contract files: `contracts/`, `docs/interfaces/`, `docs/reference/settings.md`, `ros/hexodus_msgs/`, `compute/hexodus_compute.h` | The build stops when code and stored files differ. `tests/test_public.py` compares the stored files with those of the last release: each name that is new, changed or gone must be named in `CHANGELOG.md` (this stays: what others build on cannot be repaired after it is published, and nobody sees such a change by eye), and from 1.0 on what goes must have been marked "to be removed" in the release before. Web operations that only a signed-in page may use belong to the release, as the page does, and may change with it |
| Settings, robot and board files | `format = 1` | Old formats are read for one major version |
| Recordings | `format` in the metadata `hexodus` of each file; stored in `contracts/recording.json` | New fields come without a new number. A new number is a change that a reader of the old files cannot read |
| Local sockets, plan message | `"v":1` | Internal; both ends are in one release, but for `ros.sock` and the sensor sockets, where programs of others keep the library they were installed with. `update.sock` and `service.sock` belong to the host and are covered by its number (15.1). The exception is the bridge on a laptop: it must be the robot's version, and says so |

**Clients and robots of different versions understand each other.** This must hold from the first published client on, because installed clients cannot be repaired.

- Answers may gain fields and lists of codes may gain entries in a minor release. Clients ignore unknown fields and treat an unknown error code as `Refused` and an unknown state as not known.
- Requests are the opposite: the robot refuses unknown fields by name, but never a `stop` (11.4).
- `hello` and `GET robot` tell release and interface version; the Python package refuses only another major version.

### 15.4 Supported systems

| | First release | Checked how |
|---|---|---|
| Release content | Ubuntu 26.04, ROS 2 Lyrical (supported to May 2031), Python 3.14 | every build |
| Python package on its own | Python 3.12, 3.13, 3.14; Linux on arm64 and x86 | every build |
| Hosts | Jetson Nano with the chosen base | every release, by hand |
| | Orin, Raspberry Pi | "reported" until the project owns one |
| ROS transports | Fast DDS | every build |
| | Zenoh | once before a release |

Python 3.14 ends in October 2030, before Lyrical. A ROS release after Lyrical changes `ros/` and the Dockerfile.

---

## 16. Repository

One public repository, one version number.

```text
README.md  ARCHITECTURE.md  SAFETY.md  SECURITY.md  CONTRIBUTING.md  CHANGELOG.md  LICENSE
guard/             C++: door, authority, rules, player, limiter, health; tests beside the code
  drivers/rospider_board/        packets, wire plan
src/hexodus_robot/         one Python package
  messages/        the messages that only our own programs use, and those of HTTP
  robotfile/       model of robot.toml, compiler to robot.json, typed description
  settings/        settings model, calibration and board file, what the self-check stores, joining, reference page
  transport/       the listening ends of our sockets, systemd messages
  tomlfile.py  paths.py
  motion/          Body, legged, leg geometry, Limb, check, program loop
  lidar/  recorder/  mcp/
  selfcheck/       the robot tries its own servos: course, what their ends and the floor say about the legs
  web/             FastAPI server, system check
  sim/             simulated board, servo model, body in MuJoCo, faults
client/            hexodus, the library, published on its own; examples/
  src/hexodus/local.py, remote.py  the two ways to the robot: its own sockets, or its web server
  src/hexodus/codes.py           every error, reason, warning and event code with its sentence
  src/hexodus/wire/              messages of safety program, live and sensors: the only definition; the connection to the safety program; lines over sockets; clock
camera/            C++ program; sources/aurora930, sources/recorded, sources/simulated; hexodus-video
compute/           C header, CPU version, cuda/, Python wrapper, stored pictures
page/              TypeScript, React, Vite
ros/               hexodus_msgs, hexodus_bridge, launch files. The only folder with ROS in it
robots/rospider/   robot.toml; made from it: robot.json, model.json (what the page draws), robot.urdf (boxes round those parts)
boards/jetson-nano/  jetson-orin/  raspberry-pi/  laptop/
host/              setup service, network service, update service
deploy/            Dockerfile, systemd units of the release, release scripts
contracts/         made from both folders messages/ and from codes.py: schemas/, errors.json, errors.hpp; written by hand: examples/
docs/              tutorials/, how-to/, reference/, decisions/, interfaces/ (Python); README.md lists the pages
brand/             the logo: files for every use, the colors, and README.md, the guide to using them; made by page/tools/brand.ts
tests/             tests of the shared parts; whole-system scenarios, named after section 19; board/ and robot/, run on a robot;
                   robots/small/, a made-up robot
tools/             setup, dev, check, wheels, reference.py (writes docs/reference/); sandbox/ with Ubuntu 26.04 and ROS 2 for tests without root
third_party/       two C++ headers from others: JSON reader and test framework
```

**Why one repository.** Guard, Python programs, page and ROS bridge share message formats. In one repository a change to a format, both its sides and its tests are one change, and there is never a question which versions fit together. The parts stay separate
through the import rules of section 5, not through repositories. `client/` and `compute/` are published as packages of their own from here. A folder moves to its own repository only when somebody else releases it on its own schedule.

**The same source gives the same system.**

- Everything from outside is pinned: Python with `uv.lock`, the page with its npm lock file, Ubuntu and ROS packages by a dated snapshot, base image, compilers, downloads and the tools that build the Python packages by checksum. The sandbox for the checks with ROS 2 is made from the same base and the same day (`deploy/pins.env`) as the release.
- One command builds the release, on a laptop and in the automatic build alike. Every release lists what is in it.
- `boards/jetson-nano/` holds the kernel's version, patches, settings and build script, and `card/`, the description from which `mkosi` makes the complete system (record [0020](docs/decisions/0020-the-card-described-by-files.md)). The kernel's source is downloaded, not copied into the repository. NVIDIA's files are downloaded from NVIDIA by whoever builds the card. The system on the release page has those that may be passed on, with their licenses: the driver for the GPU and the firmware for USB inside the kernel. It has no CUDA, and `put-on-spare` carries the owner's over.
- No robot is set up by hand. Test: a card made from nothing by the script starts and passes `tests/board/`.

**Taken from others:** systemd, OpenSSH, ROS 2 with its standard messages, `robot_state_publisher`, FastAPI, uvicorn (which also does HTTPS), Pydantic, numpy, the MCP Python package, `mcap` (recording format), MuJoCo, `libvpx` (video encoder, BSD license), `gh` (GitHub's program, checks signatures; MIT license), React, Babylon.js (the model of the robot on the page; Apache-2.0, Copyright 2023 The Babylon.js team), the heights and distances of the page's buttons and rows from `@graphty/compact-mantine` (MIT, no code of it), one C++ JSON header, scikit-build-core, Playwright.
**Written here:** what section 6 lists. Counted at the first release, without tests, data and contract files: about 26,000 lines including the simulator, and 10,000 for the page.

**Not used, and why:** `ros2_control` (record [0001](docs/decisions/0001-guard-outside-ros.md)); the two public lidar drivers (record [0018](docs/decisions/0018-own-lidar-reader.md)); a message broker, a database, a web proxy, a container engine on the robot: nothing needs them.

**Licenses.** `LICENSE` covers what is written here. Files from others and the kernel patches (GPL-2.0) lie in folders of their own with license text and a line on their origin. A card image with CUDA is not published. The one from GitHub has of NVIDIA the libraries and firmware of the driver and, inside the kernel, the firmware for USB. Their licenses are in `/usr/share/doc/nvidia-l4t` and `/usr/share/doc/linux-nano/copyright`, and the build stops when one is missing. GitHub makes it only after the owner has said yes.
The two GPU driver trees are fetched from the account of the volunteer project that ported them, pinned by commit. The pin does not help if that account goes away (section 22, question 4).

---

## 17. Tests

| Level | What | Where |
|---|---|---|
| Libraries | Gait: random wishes, 1,000,000 plans, each passing the guard's own checks; three feet always down; every ending has all feet down. Leg geometry forward and back. Settings: every kind of mistake | every change, seconds |
| Guard alone | Every line of the state table and of section 10.4 with artificial time; a gait that says `done` while its targets change; K1 pressed during another stop; random bytes into sockets and packet reader, under memory checkers | every change |
| **Guard against the simulated board** | The real program, real packets over a pseudo serial port, true wire timing. Faults: silent servo, damaged and lost packet, silent board, heat, low battery, short voltage dip, blocked joint, servo supply off, board reset, port that disappears and returns | every change |
| Every door | 1,000,000 random commands through web, Python, ROS, assistant and sockets. Two clients interleaved. Stop in mid-movement, clear, let another client walk: the arm stays. Take over during a ROS path, take control again from ROS: nothing moves. Late, reordered and bundled wishes | every night; a small part on every change |
| Killing, freezing, shutting down | Each program at random moments of a walk, 1,000 times; the guard while it plays the stored ending; an orderly shutdown while walking and while stopped; a computer restart while standing; walking at 25 rounds a second | every night |
| Whole system simulated | Newcomer's tutorial, example programs, page in Chromium, Firefox and WebKit, ROS with Fast DDS. Grip an object, then walk 10 s without a stop. A flood of sign-ins and a log download during a walk: no wish and no Stop is late. The last published client against the new server | every change; ROS with Zenoh once before a release |
| Another robot | `tests/robots/small/robot.toml`: other joint names and number, no arm, camera or lidar. Guard, `web`, Python package, page and bridge start with it on the simulated board; it stands up, lies down, stops and lists its joints. No walking | every change |
| Compute | CPU against stored results; CUDA against CPU | CPU always; CUDA on the board |
| Contracts, layers, secrets | Section 15.3; the stand-in for the guard in the tests of the page gives its answers (`tests/guard_answers.json`); library, assistant and ROS bridge are tested with the guard itself, on the simulator without physics; the import table of section 5, a search for secrets and private names in release and repository | every change |
| Setup file | Every kind of mistake, Windows line ends and byte order mark, a damaged file, program cut off at each step; no password found afterward in any file or log | every change |
| First setup | With a stand-in for `wpa_supplicant` and real `networkd` and firewall in a network namespace: own Wi-Fi opened, closed, died; wrong password, no network, no address; cut off at each step. Forged host name, form sent by another page, second computer, many codes, `network.sock` with a password present; nothing but the setup answers. The screens in three browsers, with the keyboard only | every change; with a real radio by hand |
| Update | The real `gh` with a real signature of GitHub, and what differs in one point from it; a fork, no signature, wrong board, older release, own build and back, malformed requests, robot standing, failing self-check, program cut off at each step; newest release on the oldest supported host; install, mark good, calibrate, go back, arm | every change; on the board per release |
| Power cut | Section 17.1: what a cut leaves on the card itself | `tools/check power`: after a change of what is written, and before a release |
| Computer, no motion | Port scan with page off and on, 30 minutes of full load, memory exhaustion 20 times, hung kernel | per release |
| Robot, by hand | On a stand, by [Check a new version](docs/how-to/check-on-the-robot.md): all joints with the robot's programs stopped (`tests/robot/joint_check.py`); then through the guard, stand up, walk in the air and lie down (`tests/robot/key_to_servo.py`), and by hand Stop and **Clear stop**. Then on soft floor | per release that touches `guard/` or `motion/` |

**One rule makes every test a safety test:** the simulated board fails the run whenever a target breaks a limit, or a target arrives while the robot should be limp, whatever the test is about.

**The simulated board has two bodies.** A servo model alone, for speed: 25 ms before anything moves, 20 ms lag, 3.3 rad/s at most, and a stop 0 to 3 counts short of the target. All but the speed was fitted to a robot with its feet in the air. And MuJoCo, with lidar and camera, for walking. Its answers are compared with recordings of the real board from trial 1. A simulator proves
timing and logic; it does not prove that the real robot stands.

**No test there passes or fails by how fast the computer is** ([how](CONTRIBUTING.md#tests-do-not-measure-the-computer)); `tests/test_steady.py` refuses tests that could. The tests in Python, with the real programs on the simulated board, have a clock of their own ([how](tests/simulated_time/README.md)): it stands still while any program works, and jumps to the next moment when all wait. So every deadline of the guard is judged in full, and no failure is excused or repeated. The released programs know nothing of it. In real time run only the C++ tests, the page in a browser and the ROS bridge against the robot without physics; on the whole simulated robot the bridge has its clock. Times that the robot must keep are measured on the robot: `tests/board/check.py` and `tests/robot/key_to_servo.py`.

Expected time for "every change": 15 minutes.

### 17.1 Cutting the power

Killing a program between two steps does not show what never reached the card. `tests/power/` does. It makes a card with the partitions of `card/repart.d`, the starter, Ubuntu with our host, and a small release whose programs only answer. QEMU starts it, without an administrator.

- **The same answer on any computer.** The clock of the emulated computer follows the instructions it has executed, 1 ns for each (`-icount shift=0`), about as fast as the Nano. So every time limit of the real programs and of systemd holds there as on the robot, however slow the computer below is. Only while all its processors wait, for the disk or for a time to pass, does its clock go with the real one: only an answer of the real disk that takes as long as a time limit of those programs could still disturb it. When it has reported, it switches itself off. KVM could do none of this, so it is not used.

- **Four stories, with the real code:** the first start with a filled-in setup file; password, Wi-Fi and settings stored while the recorder writes and the camera takes pictures and videos; a release installed as from the page, left again, and tried once more by hand; `put-on-spare`, the first start of the new system with the files of the owner, its trial and its mark.
- **The cut.** QEMU keeps a log of every write and flush of the disk. A cut is a place in this log: the disk gets all that was flushed before it, and of the later writes none, some, some broken off after a sector, or all. In one of five cuts the last write is to the first block of a file system and breaks off in its middle. A computer that has started four times without coming up counts as lost. So one story gives thousands of cuts. Another seed takes other ones; the same seed and log (`--again`) give the same disks.
- **What the programs had been told** stands in the same log, on a partition of its own. So the test knows what had been called stored when the power went.
- **A check that takes long.** Once the check of the system's own partition takes 100 s, as on a worn card. The owner's data must be there all the same: the 30 s in which its partition must appear begin after that check.
- **After each cut** the computer starts from this disk. It must come up without a failed unit, on a system that may run then, with one of the two noted as good. SSH, setup file, password with Wi-Fi, settings and release are the old or the new ones, and what was called stored is there. The recorder repairs its files without a gap, and no half-written file is left lying. A new system that is still on trial is cut once more, and the good one must come back, unless the new one had been marked good by then.
- **The new system** of the last story is a packed one with a signature, for the stand-in of `gh`. One whose file was changed is refused first. Files that the owner fetched from NVIDIA come along.
- **Without cuts**, one more run brings an own build over the real SSH service and `sudo` with `deploy/side-load`, also with a connection that ends in the middle.
- **Proof that a cut loses something:** each run also writes a file with a flush and one without. After the cut the first is whole and the second is not.

**Only the real card can show:** a card that breaks its promise to have stored something, or damages other places when its power fails; the kernel 4.9 in the built-in memory opening the first partition after a cut, and the repair of a system under it; the kernel of the Nano, its handover and its watchdog; how long a repair takes there; servos and sensors. The real camera and guard programs do not run here either.

---

## 18. Documentation

[docs/README.md](docs/README.md) lists every page. A test fails when a page is missing there.

| Document | For whom | Kept true by |
|---|---|---|
| `README.md` | Anyone: what it is, a picture, the simulator in a few commands, the state of each board | `tests/package.py` takes the same steps on every Python |
| `SAFETY.md` | Everyone who switches a robot on. Starts with section 10.6 | a test: each code in it exists, each reason to stop or lie down is in it, the numbers are those of the robot file |
| `ARCHITECTURE.md` | Engineers | read at each release |
| `docs/tutorials/`: simulator, Python, ROS 2, own gait | Newcomers | their programs run in `tests/test_docs.py` and `ros/simulated.py`. The clicks of the first one are covered by the tests of the page |
| `docs/how-to/` | Owners, contributors, maintainers | code and unit files on them are run or checked by `tests/test_docs.py` and `tests/host/`. What needs a robot says on the page whether anybody has tried it |
| `docs/reference/`: settings, setup file, ROS, web interface, assistant tools, codes | Users | **made from the code**: `tools/reference.py`, settings by `hexodus_robot.settings`. `tools/check docs` and a test compare |
| `docs/interfaces/` | Authors of Python programs and gaits | compared with the code by a test |
| `docs/decisions/` | Maintainers | never rewritten; replaced by a newer record |
| `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md` | As usual | `tests/test_public.py` asks for each changed public name in the change log |

**Some pages take the place of features**, because systemd or an existing program already does the work: [start your own program, or a changed file of ours](docs/how-to/own-program.md),
[change the release by hand and run the host script](docs/how-to/own-release.md), [replace a servo and recover on a new card](docs/how-to/repair.md). An own program has `Restart=no`, because a restarted program would walk again by itself.

**Convention.** A block of code with a name behind its language, as in `python walk.py`, is taken from the page by a test. `sh` are commands to run, `console` shows commands with their answers.

The rule for changes: what changes behavior changes its document too. The ROSpider's hardware facts stay in their own published specification and are linked, not copied.

---

## 19. Scenarios and result

Each scenario of the requirements was walked through this design before it was built, so the best possible result here is "met on paper".

- **Paper**: the design contains what is needed, and no unproven fact stands in the way.
- **Trial**: met on paper, but rests on a fact that must be measured; the number is that of section 20.2.
- **Change**: the requirement as written cannot or should not be met; a new wording is proposed.
- **Gap**: not met.

| # | Scenario, in short | How the design answers | Result |
|---|---|---|---|
| Q1 | Driving client disappears: stop begins within 0.5 s, feet down at 1.0 s, nothing resumes, lie down after 60 s | Wish expires by round number (9.3). Feet down 0.5 + about 0.6 s at the latest step phase, so 1.0 s is tight | Trial 4. Change "at rest 0.15 s later" to 0.2 s and "feet down 1.0 s" to 1.1 s |
| Q2 | Commands outside the limits: none reaches the board in 1,000,000 | Check of whole plans, then of single targets; only the limiter makes `SafeTargets` | Paper |
| Q3 | A program goes to low-level topics or the port | No such topic exists; port belongs to one account; lease is checked in the guard | Paper |
| Q4 | A servo heats up: temperatures at most 5 s old; warn; lie down before it lets go | All 48 values every 1.6 s; the guard lies down with a stored pose list, also when walking code is dead | Trials 1, 3. Seconds on the robot: `tests/board/check.py` |
| Q5 | Battery falls; short dips do not count | Judged over 10 s; stored thresholds per power source | Paper |
| Q6 | Guard crashes: at most 100 ms of motion per target; reading again in 5 s; joints move at most 3 counts | Targets are for one round. Restart about 1 s. The restart moves nothing, but the finishing step (9.6) does, on purpose | Change: allow the announced finishing step |
| Q7 | Computer hangs: back in 120 s. Computer without power | Hardware watchdog. Without power nothing helps | Trial 10. **Gap** for lost power, named in `SAFETY.md` |
| Q8 | Control board silent: seen in 0.25 s, "not known" | Own state; latched; opened again when the port appears | Paper; trial 2 for reopening |
| Q9 | A joint does not follow or is silent | Sum over a step cycle; silent three times is named | Change: "5 degrees for 1 s" would miss a blocked leg while walking |
| Q10 | Board on USB power only | The driver reports the supply off within 3 s; arming refused | Paper |
| Q11 | The owner's second computer wants to drive | Refused, with the name of the computer in control; "Take control" settles first; lease name in every wish, one connection for each client | Paper |
| Q12 | Stop is pressed on any page: at rest in 150 ms | Sent at once: braking within 65 ms, at rest about 165 ms | Change: braking begins within 100 ms, at rest within 200 ms. 150 ms would come too near to tipping. Trial 4 |
| Q13 | Assistant asks to walk | Permission by the owner; 10 s a call; no tool for more; own account | Paper |
| Q14 | Nano to Orin or Raspberry Pi: no change in walking, safety, web, tools, Python; two days | Only `boards/<name>/` | Trial 6; Orin and Pi untested |
| Q15 | Another robot, legs or wheels | Legs: robot folder, perhaps other leg geometry. Page and client read joints and actions from the description. The made-up robot in `tests/robots/small/` is run at every change | Paper for legs. **Gap** for wheels: the interface has room, but limiter and player must be extended once |
| Q16 | Another control board or servo family | Driver, its simulation, robot file. Wire timing is inside the driver | Paper |
| Q17 | New Ubuntu or Python | Dockerfile and test list; `tools/check package` installs and walks on 3.12, 3.13 and 3.14 | Tested for Python; a new Ubuntu is paper |
| Q18 | New ROS release or transport | `ros/` and Dockerfile; Fast DDS tested always, Zenoh before a release | Paper; trial 11 for loopback only |
| Q19 | No GPU, or it fails | CPU version is always there; an error costs one call. A *hang* costs a restart of the camera program, up to 30 s | Paper |
| Q20 | A comfort program is killed | systemd restarts it alone; web and bridge loss count as lost client. A client that needs scans must stop when they end; the Python example shows it | Paper. Seconds on the robot: `tests/board/check.py --kill` |
| Q21 | Full load for 30 minutes; rounds on time | Own core, real-time priority; one late plan is bridged by the second target | Trial 7. Counted on the robot by `tests/board/check.py --minutes 30` |
| Q22 | Memory: 1.5 GiB free; exhaustion never ends the guard | Ceilings per program; guard locked and exempt. The reserve is 8 MiB (8.4) | Trial 7 |
| Q23 | Nobody watches the camera | Nothing is converted without a request; library stopped after 30 s | Paper; trial 5 |
| Q24 | One slow viewer | Pictures are pulled; one JPEG for all | Paper. The simulated run compares a good viewer with a weak one. That the good one loses less than 10 % is measured in trial 7 |
| Q25 | Driving from the page: press to serial port 100 ms, picture 300 ms, old data marked | 86 ms worst case (9.1); every value has its time | Trial 7. On the robot: `tests/robot/key_to_servo.py`, and the age of a picture in `tests/board/check.py` |
| Q26 | Newcomer drives the simulator in 30 minutes | `pip install`, `python -m hexodus_robot.sim`; no container, no ROS. Linux only; Windows through its Linux subsystem | Tested by a program: installed in seconds, ready in 2 s; no new person has tried it yet |
| Q27 | Safety code tested without a robot, with faults, in 15 minutes | Real guard and packets against the simulated board | Tested; `tests/sim`, `tests/guard` and `guard/tests` hold every fault of the list |
| Q28 | A new sensor | New program with the sensor socket, one entry in the robot file; for a new kind one converter and one panel | Paper |
| Q29 | Port scan: only SSH | Web on a socket file, name not answered while the page is off, ROS in a private network, firewall | Paper; checked by the board test |
| Q30 | Guessing passwords; a foreign page calls the robot | No password until set; 10 a minute; origin check | Paper |
| Q31 | Release, log or recording leaks | No secret is in them; the setup file is erased after use (13.1); a search in every build | Paper |
| Q32 | Mistake in the settings; bad network setting | Refused with line and range, last good settings stay, no motion until corrected; `netplan try` returns after 2 minutes | Paper |
| Q33 | Loosening a limit | Refused twice, by two programs; hard limits are inside the release | Paper |
| Q34 | A failed update returns by itself, power cut included | One trial start; no mark, no stay | Paper for the release. **Gap** for the host: second memory card |
| Q35 | Release in half a day, 4 hours of upkeep a month | One command; about 49 hours a year estimated against 48 | At the limit; section 20.1 |
| Q36 | A public interface changes | Stored contracts of all six kinds are compared in every build | Tested with made-up changes of every kind; no release yet to compare with |
| Q37 | Why did it stop? | The page's log and the system log: last stops with client and values; last 10 minutes set aside after a fault, with the wish in force and refused plans | Paper |

**Sum of 37:** 21 are met on paper; 8 rest on a trial; 4 need a changed wording; 3 have a stated gap (lost power, wheels, return of the host system); upkeep is at its limit.

**Proposed changes to the requirements**, in one place: Q1 and Q12, rest within 200 ms of the start of a stop, feet down 1.1 s after the last wish; Q6, the announced finishing step is allowed; Q9, position error judged over a step cycle; F21, small data streams are recorded in a ring while a servo holds, and camera pictures by an example program.

---

## 20. Risks and trials

### 20.1 Risks

| Risk | What it would cost | Answer |
|---|---|---|
| A reading takes longer than 3.5 ms, or answers do not prove that moves were carried out | Slower rounds or another brake | Trial 1 before any walking code depends on it. The numbers live in one driver |
| Python motion is late on a busy Nano | Visible stutter | Own core, second target, locked memory. Then: the same library in C++ behind the same socket |
| The closed camera library mixes with our JPEG library. (That it runs under Ubuntu 26.04 is measured, see 20.3) | No depth camera | Load with private names; own small program; another camera behind the same socket |
| `RootDirectory=` behaves differently on some host | Deployment | Same build as a container |
| The patched kernel of the Nano has no maintainer but one volunteer project, and a long-term series ends too: 7.3 in October 2028 [S10] | No security fixes; GPU lost | Move the patches to the next series early, as was done from 7.2 to 7.3; fallback host; another board. The release does not change |
| Two safety programs of different language disagree about a plan | Refused plans, robot stops | Same examples tested on both sides |
| A legal plan makes the robot fall | Damage | Motion tests with balance margin in simulation; stand first; low speed first |
| Own sockets grow into a second ROS | Upkeep | Fixed cap: three kinds of socket with our messages. A fourth needs a decision record |
| The computer's supply dips when servos move | The computer switches off while standing | Trial 13 on battery before the first steps on the floor |
| Upkeep exceeds the time of two people | Project stalls | See below |
| ROS people miss their tuning tools, because `ros2_control` is absent | Fewer contributors | Complete standard topics and actions; own gait program |

**Upkeep, estimated for a year** (judgment): monthly rebuild and kernel decision 18 hours; two releases with robot tests 12; MCP, web and Python package changes 9; one failed board or host change 6; questions and small repairs 4: 49 hours. It was made before the code was written, for less than half of the lines there are now; most of it counts tasks and not lines, but the time for repairs may be too low. The first year will show. **Cut in this order** if it is too much:
second ROS transport, gamepad, settings and recordings in the page, hosts nobody owns.

### 20.2 Trials, in the order in which they can overturn something

| # | Trial | Decides |
|---|---|---|
| 1 | Record requests and answers of the real board: time of a reading, order, whether an answer proves earlier moves, one command to all servos; time from request to answer in the guard, idle and under load | Round rate, backlog brake, simulated board |
| 2 | Open the port 100 times, robot on a stand: does the board reset, do servos let go? | Restart of the guard |
| 3 | On the empty gripper: which command holds and which lets go; does a target wake a limp servo; where does it jump to; what does a limp servo report, and a servo just after power-on; which squeeze grips? | Arming, lying down, `holding`, gripper |
| 4 | Stop at every phase of a step with 2 to 5 way points: first simulated, then on soft floor. Time of an orderly lie-down. Is there a check of the resting posture that never refuses a good plan? | Shape of the ending, Q1, Q12; if such a check exists, it can be added as an optional list in the robot file |
| 5 | Camera library, through the adapter compiled on the robot, with private names beside another JPEG library; its load; stopping and starting it | One or two camera programs |
| 6 | Release under systemd on both Nano hosts: ready signal, log, priority, GPU; linking unit files on each host; closing the assistant's SSH session ends its program; does the camera library need `AF_NETLINK`? | Deployment |
| 7 | Guard and Python motion for 30 minutes under full load and with memory exhausted; time from request to answer in the guard; total memory, because GPU memory may not count under the camera's ceiling. `tests/board/check.py --minutes 30` tells whether the times were kept | Language of motion, budgets |
| 8 | Gamepad switched off with the stick forward | Whether a gamepad may drive |
| 9 | First setup with the robot's own Wi-Fi: a computer joins, gets an address, sends the form, and the robot changes over; wrong password; power cut. The setup file: drive seen and filled in on Windows, macOS and Linux. Then the page in each of the four browsers with the installed certificate, secure WebSocket and robot name | First setup, web access |
| 10 | Hardware watchdog set to 16 s, under each kernel: from hang to the guard's first temperature reading | Q7 |
| 11 | Both ROS transports with loopback only | ROS network |
| 12 | Real range and zero point of every joint, by hand, motors off; writes `calibration.toml` | Narrower limits |
| 13 | On battery near 10.2 V, stand up and walk on the stand under full processor and GPU load, input voltage of the computer logged | Only if it dips near 4.5 V does the guard need to hear about it |

### 20.3 Measured on the Nano with the chosen base

Ubuntu 26.04.1 with the patched kernel 7.2.11, on the robot, 2026-12-29, on USB-C power with the servo supply off. The system was started from the maker's system by handing over
the running computer; a small starter program on the card's first partition can do that handover by itself: the built-in memory loads its old kernel, which runs
whatever is on the first partition of the card in the slot. Nothing in built-in memory changes, and the card in the slot decides which system runs. Tested twice with the starter as the first process, about 50 s
from restart to login; a start that was broken on purpose reset itself after 60 s; that time is now 180 s, for repairs of the file system. With the new card in the slot the robot starts the new system by itself, and an unattended restart brought it back in under a minute (2026-12-30).

| Question | Result |
|---|---|
| Does the base run? | Yes: starts in about 9 s, 163 MiB used at rest, Wi-Fi, Bluetooth, both card readers. Usable memory is 3472 MiB, not 3963: 400 MiB are held back while the start goes through the maker's system |
| GPU | CUDA 12.9 programs run and their answers are right; about 115 billion operations a second at the 614 MHz limit |
| ROS 2 Lyrical | C++ and Python programs exchange messages |
| Trial 5, camera library | Runs. Color, infrared and depth at 640 by 400, 10 sets a second, about 6 percent of a core. Color arrives as YUV, 384,000 B. Not yet tried: beside another JPEG library |
| Trial 6, release under systemd | Works on this host: read-only file, GPU, ROS 2, real-time priority, ready signal, a silent program is ended after its time. The release must already contain the empty folder where the GPU libraries are attached. ROS 2 needs about 5 s to its first message. The older host is not tried |
| Trial 10, watchdog | systemd uses the power chip's watchdog (64 s). A frozen kernel was restarted by it several times during bring-up |
| Kernel 7.3.11 | All 13 patches fit unchanged. GPU, camera, Wi-Fi, watchdog and power limits work (2026-12-30). The robot runs it now |
| Way back | A kernel broken on purpose was tried once; the board reset itself and was back on the good one after about two minutes |
| System built from files | Built twice on the robot, 2.5 minutes each: the same 199 packages, and 8 files differ: six SSH keys, a cache and a log. With kernel and GPU files added, the result was written to the second partition, started, found itself healthy and became the good one. The robot's identity number must be carried over, or the router gives it another address. A system that was restarted before its check was finished went back to the old one, as it should; once confirmed, it stays. No start-up step may wait for the clock to be set from the internet: that alone took 34 s |
| First use of the GPU | It must be switched on once at start through `/dev/nvhost-power-gpu`. If the first contact is opening `nvhost-ctrl-gpu`, the driver cannot load its firmware and crashes. The power limiter can control the GPU only after this first use |
| Wi-Fi delay | With the Wi-Fi's power saving, which is on by default, a message to the robot and back took 218 ms on average and up to 899 ms. With it off: 2 ms, at most 6 ms (60 messages each). A wish is valid for 0.5 s, so the Nano folder switches power saving off |
| Rhythm of a Python loop | 30 rounds a second at real-time priority, 40 s with processor, GPU, camera and card busy: at most 0.07 ms late. At ordinary priority up to 5.4 ms. One late wake of 48 ms occurred in the first round after the file cache had been emptied: programs must load and lock everything before the first round. This does not replace trial 7 |
| Power | At the kernel's own limits (processor 1555 MHz, GPU 921 MHz) the board reports over-current, and one run produced corrupted data. NVIDIA's limit for this board is 1479 MHz. The Nano folder must set the limits: processor 1479 MHz, GPU 614 MHz unless the owner names a strong supply. At these limits 20 minutes of full load gave no wrong answer from processor or GPU, at most 66 C and 8.7 W. The input averaged 4.92 V at rest and 4.78 V at 8.1 W (0.12 ohm in supply, cable and board together), just above NVIDIA's minimum of 4.75 V, with short dips to 4.52 V, and the over-current alarms went on. An upstream project measured the same kind of drop and reports that the board switches off a little below 4.5 V. So the Nano folder also watches the input voltage and slows down before that, with a program taken from that project (MIT license). Under full load for 40 s it lowered the GPU to 461 MHz and the processor to 1326 MHz at 4.72 to 4.74 V, no answer was wrong, and full speed returned afterwards |

---

## 21. Building it, in small steps

Every step runs in simulation first and leaves something that works. The first thing that can walk is also the first thing that can stop.

| Step | Result | Shown by |
|---|---|---|
| 0 | **Trials 1, 2, 3 and 12 on the robot, on a stand**, with one short script that writes every packet and its time to a file. It stays in `tests/robot/` and is a step of the [first start](docs/how-to/first-start.md) of a real robot | The files, which are the first test data of the simulated board |
| 1 | Simulated board with servo model and faults; settings model; robot file | A script moves a simulated servo with real packets; the recordings pass |
| 2 | Guard: driver, limiter, health, rules, pose lists, and the lease and sockets with take, keep, arm, stand, lie_down, clear_stop and stop. Stands up and lies down. No walking | Fault tests; killing the guard |
| 3 | The guard on the robot, on a stand; trials 1 to 3 repeated with it | Same recordings pass in simulation |
| 4 | Motion with one gait and endings; wishes; a bare Python client straight through a minimal `web` | Simulated robot walks, and stops on silence, on Stop, and with motion killed; the made-up robot stands up |
| 5 | Trial 13, then trial 4 in simulation, on the stand and on soft floor | The robot takes its first steps |
| 6 | Release, systemd units, host scripts, Nano folder with its board test, setup service. Trials 6, 7, 10. The automatic build also starts the release under systemd on an ordinary arm64 Ubuntu 24.04 machine with the simulated board | Port scan; power cut while the setup file is applied |
| 7 | Sign-in, application key, minimal page: state, arrows, Stop, system check, calibration; update service with `restart` and `power_off` only. Trial 9 | A stranger drives the simulator |
| 8 | Lidar program, recorder, log and its download | A fall can be explained |
| 9 | ROS bridge with state, `cmd_vel`, scan, arm actions; RViz from a laptop. Trial 11 | Nav2 and MoveIt messages accepted |
| 10 | Camera program, JPEG, compute library on the CPU, then CUDA. Trial 5. Load in `web` with gray and with raw color at 10 a second. Programs on the robot do not go through it: `hexodus` reads the camera's socket itself | Same features on CPU and GPU |
| 11 | Arm from the page, assistant tools; install, check and return of releases | Permission tests; power cut during an update |
| 12 | Second computer board | Files changed outside `boards/`: none |

Steps 7 to 10 each end with trial 7 repeated, because each adds a heavy program.

**State, December 2026.** Steps 1 to 4 and 6 to 11 are built and pass in the simulator. On the project's Nano, with the servo supply off, the release, the programs of steps 6 to 8 and the camera run (20.3).
With servos, on a stand, 2026-12-30: trials 1 and 2 are done, trials 3 and 12 in part; from the page the robot stood up, walked in the air, stopped and lay down. On 2026-12-31 it walked on tiles for two minutes in every direction, up to 0.15 m/s: legs gave way by less than 3 degrees, servos reached 47 C, the computer's supply never fell below 4.79 V. Open: the rest of step 0, trial 13 under full processor and GPU load, and trial 4. Step 12 has two folders that nobody has tried. What was put off is in [docs/later.md](docs/later.md).

**First release: steps 1 to 11.** Left out of it on purpose: editing the settings file in the page, downloading recordings in the page, driving by gamepad, video better than JPEG, microphones, wheels, graph search.

**Versions**: the first release is 0.1.0, because the steps that need moving servos are open. 1.0 follows when all 11 are done, on a robot too. Each release says what is missing.

---

## 22. Settled, and open questions for the owner

Settled: the license is Apache-2.0, and the name is `hexodus`, with `hexodus_robot` as Python package.

Work goes on with the recommendation until an answer comes.

1. **Is a robot that nobody can stop when its computer loses power acceptable?** Software cannot close this gap. *Recommendation:* yes for the first release, with a hand near the power switch and soft ground; then a small
   separate circuit on the servo supply, or new control board firmware with a time limit, as a project of its own.
2. **May Stop take 200 ms instead of 150 ms until rest?** The alternative is walking at 0.08 m/s or less when the arm is stretched out. *Recommendation:* yes.
3. **Shall the leg servos store narrower limits of their own, once the true joint ranges are measured?** They would be the only barrier that works without the computer. But they stay in the servo, and a wrong one stops a leg for good. *Recommendation:* yes, later,
   by a separate tool with the robot software stopped.
4. **Will the owner copy the two GPU driver trees into the project's account?** `boards/jetson-nano/versions.env` fetches them from somebody else's. *Recommendation:* yes, before the first release: fork both, and change the two addresses there; the commits stay.

---

## 23. Sources

**Opened on 2026-12-29 and 2026-12-30 for this document.** "Passage" means that the named part was read in the source text, not the whole.

- **S1** systemd 255, manual of `systemd.exec`: https://raw.githubusercontent.com/systemd/systemd/v255/man/systemd.exec.xml - passages on `RootDirectory=`, the notification socket, the journal sockets, `PrivateNetwork=`, `NetworkNamespacePath=`. In the same folder: `systemd.unit.xml` (`/run/systemd/system`), `systemd.socket.xml` (`Accept=`, `MaxConnections=`), `systemd.service.xml` (`WatchdogSignal=`), `systemd-timesyncd.service.xml` (time kept on disk) - passages.
- **S2** systemd 255, README: https://raw.githubusercontent.com/systemd/systemd/v255/README - passage on kernel versions.
- **S3** Linux manual, `unix(7)`: https://raw.githubusercontent.com/mkerrisk/man-pages/master/man7/unix.7 - passages on socket types and `SO_PEERCRED`.
- **S4** OpenSSH, `sshd(8)`: https://raw.githubusercontent.com/openssh/openssh-portable/master/sshd.8 - passages on `restrict`, `command=` and the login shell. `misc.c` and `channels.c` in the same repository - searched: forwarding to a socket file uses stream sockets.
- **S5** Zenoh for ROS 2, Lyrical: https://raw.githubusercontent.com/ros2/rmw_zenoh/lyrical/README.md - searched for the router, its listening addresses and discovery. Fast DDS for ROS 2, Lyrical: https://raw.githubusercontent.com/ros2/rmw_fastrtps/lyrical/README.md - passage on discovery.
- **S6** ROS 2 Lyrical package index: https://raw.githubusercontent.com/ros/rosdistro/master/lyrical/distribution.yaml - searched for names: `control_msgs`, `robot_state_publisher`, `diagnostics`, `teleop_twist_joy` and `ros2_control` are there, no `ldlidar`. Official images: https://raw.githubusercontent.com/docker-library/official-images/master/library/ros -
  Lyrical on Ubuntu 26.04 for amd64 and arm64. Gripper action: https://raw.githubusercontent.com/ros-controls/control_msgs/master/control_msgs/action/ParallelGripperCommand.action - full.
- **S7** uvicorn settings (socket file, certificates): https://raw.githubusercontent.com/encode/uvicorn/master/docs/settings.md - passages. MCAP format registry (JSON messages): https://raw.githubusercontent.com/foxglove/mcap/main/website/docs/spec/registry.md - passages. Package index, JSON pages: `mcp` 2.4.1 for Python 3.11 or newer, `scikit-build-core` 1.2.1, `mcap` 1.7.0.
- **S8** NVIDIA container toolkit, `generate.go`: https://raw.githubusercontent.com/NVIDIA/nvidia-container-toolkit/main/cmd/nvidia-ctk/cdi/generate/generate.go - searched only: it reads lists of files (CSV) for Tegra boards. Whether such lists fit our two Nano hosts was not checked.
- **S9** OWASP, password storage: https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html - passage on `scrypt`, which lists five settings as similar.
- **S10** Kernel releases: https://www.kernel.org/category/releases.html - the table of long-term series, opened on 2026-12-30.
- **S11** ROS 2 `JointState`: https://raw.githubusercontent.com/ros2/common_interfaces/rolling/sensor_msgs/msg/JointState.msg - full: all joints in one message have to be recorded at the same time.

**Hardware facts**: the published [ROSpider specification](https://github.com/apowers313/rospider-specs): `AGENTS.md` and `api/control-board-serial-protocol.md` in part, `api/servo-bus-protocol.md`, `api/lidar-serial-protocol.md` and `hardware/servos.md` by search.

**Method**: context, component and deployment pictures follow the C4 model; the order of chapters follows the arc42 template; decisions are kept as short records.
