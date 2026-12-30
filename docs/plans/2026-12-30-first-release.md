# rospider-os first release: implementation plan

> For agentic workers: each task below is owned by one worker. Tests first, then code. Tick nothing here; the git log is the record.

**Goal:** everything the architecture calls the first release (steps 1 to 11), running in simulation, installed on the Jetson Nano, and ready for the first test with servos.

**Architecture:** `ARCHITECTURE.md`, records in `docs/decisions/`, requirements in `docs/requirements.md`, page design in `docs/page-design.md`. These are the spec. Where this plan and the spec differ, the plan wins only for names and folders.

**Tech stack:** C++20, Python 3.14, TypeScript + React + Vite, ROS 2 Lyrical, systemd, mkosi, MuJoCo, CUDA 12.9.

## Global constraints

- **Names.** The spec's placeholder `robot` is replaced: distribution `rospider-os`, Python package `rospider_os` (`python -m rospider_os.sim`), client distribution `rospider-client`, package `rospider_client` (spec: `robot_client`), gait interface `rospider_os.motion` (spec: `robot.motion`), ROS packages `rospider_msgs`, `rospider_bridge`; accounts and units `rospider-guard`, `rospider-web`, ...; folders `/etc/rospider`, `/run/rospider`, `/var/lib/rospider`; devices `/dev/rospider/board`, `/dev/rospider/lidar`; variables `ROSPIDER_ADDRESS`, `ROSPIDER_KEY`; C prefix of compute as in the spec. General words stay: `robots/`, `robot.toml`, `boards/`. The product name on the page is "ROSpider OS". The software remains usable for other robots; no code outside `robots/rospider/`, `guard/drivers/rospider_board/`, the lidar and camera sources may assume this robot.
- **License** Apache-2.0; kernel patches GPL-2.0 and foreign files in folders of their own with their license.
- **ASCII only**, American spelling, in every file. No attribution lines. No names of persons, no private addresses, no references to other private projects.
- **Safety core.** The guard depends on Linux and one JSON reader only. Only the limiter creates `SafeTargets`. Nothing moves without arming. No firmware or servo settings are ever written.
- **Python:** `ruff check`, `ruff format`, `pyright` strict for our packages. **C++:** `-Wall -Wextra -Wpedantic -Werror`, tests also under address and undefined-behavior sanitizers. **Page:** `tsc --noEmit`, `eslint`, `vitest`. No suppressions to silence a checker.
- Tests never need the robot, root or the internet. Timing-sensitive tests run against a clock that the test controls, or have generous limits. A test proves behavior, not that a mock was called.
- Smallest design that meets the spec: standard library and existing dependencies first, no speculative options.
- User-facing errors say what happened and what to do, in ordinary words.
- Hardware facts come from the public ROSpider spec (https://github.com/apowers313/rospider-specs, local copy `~/Projects/rospider-spec`). Its facts may be used; no code of the maker is copied. A number not measured is marked `# not measured` beside the value.

## Tools on the build server

`tools/dev` puts cmake, ninja, clang-format, clang-tidy, uv and Python 3.14 from `.tools/` on the PATH. `.tools/sandbox/enter CMD` runs CMD in Ubuntu 26.04 with ROS 2 Lyrical, colcon, g++ 15, turbojpeg and systemd tools; the project is at `/src`. Needs no root. `.tools/` is ignored by git.

## Review focus (inputs the spec implies and tests easily forget)

1. A client that vanishes in mid-walk without closing its connection: the robot settles within 0.5 s plus the ending; control ends.
2. The USB cable of the control board pulled and put back while standing: no program restart, the page says what is wrong, nothing moves on return.
3. The clock of the computer jumps by years at start: no lease, session or age rule is affected.
4. Two clients press "take control" at the same moment; one gets it, the other learns who has it.
5. A settings file with one wrong line: the page still opens, says file and line, and the robot does not arm.

## Tasks

**1. Foundation** (first, alone). Owns: repository root files, `pyproject.toml`, `CMakeLists.txt`, `tools/`, `src/rospider_os/{settings,messages,robotfile,transport}`, `contracts/`, `robots/`, `docs/` moved in from the design.
Produces what all others use: the message models of every local socket and of `live` (Pydantic) with JSON Schemas in `contracts/`; `contracts/examples/*.json`, one valid and several invalid examples of every message, read by both the C++ and the Python tests; `robots/rospider/robot.toml` and `robots/small/robot.toml` with loader, checker and typed `RobotDescription`; settings model with "only tighter" joining; the JSON-lines socket helper for asyncio with size and rate limits; the sensor protocol (header line plus bytes) as server and client; error codes in one table; `tools/check` that runs all checks.

**2. Guard** (C++): `guard/`. Everything of sections 9 to 11.4: door, authority, rules, player, limiter, health, board driver, watchdog, `sd_notify` without a library. Tests: state table line by line, contract examples, fuzz input, faults. Its only entry points for tests are the serial path and the sockets, plus a clock interface.

**3. Simulator:** `src/rospider_os/sim/`. Board over a pseudo terminal speaking the real packets with servo model and faults; lidar bytes; MuJoCo body with URDF-derived model; recorded and rendered camera source; `python -m rospider_os.sim` starts the whole set on loopback and prints address and key; `--gait`, `--robot`, `--no-physics`.

**4. Motion:** `src/rospider_os/motion/`, robot geometry. `Body`, `Limb`, legged gaits with endings, stand and lie-down pose lists, gripper squeeze, `python -m rospider_os.motion.check`, program loop with locked memory.

**5. Web program:** `src/rospider_os/web/`. FastAPI: sign-in, keys, sessions, HTTP routes, `live`, sensors, system check, calibration, settings, log, certificates.

**6. Page:** `page/`. React page after the settled mock screens (`docs/page-design.md`, mocks given to the worker), every screen, with a recorded fake robot for development and tests in three browsers.

**7. Python client and assistant tools:** `client/`, `src/rospider_os/mcp/`. The published interface files are the contract. Example programs run in tests against the simulator.

**8. Camera and compute:** `camera/`, `compute/`. C++ program with recorded, simulated and Aurora 930 sources (adapter compiled on the robot), JPEG, gray, depth; compute C interface with CPU reference and CUDA version, Python wrapper.

**9. Lidar and recorder:** `src/rospider_os/{lidar,recorder}/`.

**10. ROS 2:** `ros/`. `rospider_msgs`, `rospider_bridge`, launch files, RViz and Nav2/MoveIt settings; tested in the sandbox against the simulator.

**11. Host, release, card:** `host/`, `deploy/`, `boards/`. Setup and update services, unit files, Dockerfile and `deploy/build-release`, signing, the Nano's card description (kernel, patches, mkosi, starter, two partitions), GitHub workflow files, folders for Orin, Raspberry Pi and laptop.

**12. Whole system:** `tests/`. All scenarios of section 19 that need no robot, the five review-focus cases, fault runs; start-up of every program from its unit file's command line.

**13. Reviews and repairs.** Independent reviewers per area against the spec, then repairs.

**14. On the robot.** Release built and installed; board tests; camera, lidar, GPU, ROS, web with servo supply off. Script `tests/robot/first_contact.py` for the servo measurements.

**15. Documentation:** tutorials, how-to, reference, SAFETY, CONTRIBUTING.

Tasks 2 to 11 run side by side after 1. A worker changes only its own folders; a needed change in another's folder or in `contracts/` is made small, announced in its report, and keeps all contract tests passing.
