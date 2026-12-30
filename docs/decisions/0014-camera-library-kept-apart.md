# 14. The closed camera library runs in a program of its own

Status: accepted, 2026-12-29.

## Situation

The library is closed, brings private copies of JPEG, USB and thread libraries, may crash, and may not be passed on. It has C++ classes, so a caller needs the maker's headers. They say "All rights reserved" (read), so they cannot stand in the public repository or its automatic build.

## Decision

Only the camera program loads it, with private names (`dlopen` with `RTLD_LOCAL`). JPEG and compute run in the same program, so pictures are not copied. The owner downloads the library with its headers. The few lines that call it are a small file with a plain C interface of ours, compiled on the robot.

## Rejected

| Alternative | Why not |
|---|---|
| The maker's ROS node | ROS in the camera program; one slow subscriber slows all; about 94 percent of a core |
| Fetching program and computing program from the start | A copy and a further program without proof that they are needed. It is the way back |
| Writing an open driver | A project of its own |

## Consequences

Whether the private copies really stay apart is trial 5. Another camera means another file in `camera/sources/`. The camera works only after the owner has run the compiler script once.

## Look at it again when

Trial 5 fails, or the camera is exchanged.
