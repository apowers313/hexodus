# 12. GPU code is a C library with a CPU version that is the reference

Status: accepted, 2026-12-29.

## Situation

GPU work is custom computing. CUDA 13 dropped the Nano, compilers differ, and a Raspberry Pi has no CUDA.

## Decision

One function per computation, in plain C. The CPU version always exists. The CUDA version is a separate file, built per CUDA version, loaded when present. It runs inside the camera program, beside the picture. Every result is a table with named columns, so sensor protocol, web, ROS and Python need no change for a new one.

## Rejected

| Alternative | Why not |
|---|---|
| Frameworks for neural nets from Python | Not what is wanted; large; support for the Nano has ended |
| A general layer over GPUs (SYCL, Kokkos, Vulkan) | No other GPU maker is in sight; one more tool with its own versions |
| One general call with the computation's name as text | One computation exists; mistakes would show only at run time |
| Isaac ROS | Does not cover the Nano, and binds to certain ROS releases |
| Passing GPU memory between programs | Not usable on the Nano |

## Consequences

Each computation is written twice. The CPU version is the test for the other.

## Look at it again when

Three or more computations need to pass GPU data to each other.
