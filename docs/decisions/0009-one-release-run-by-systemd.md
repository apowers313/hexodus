# 9. One read-only release, started by the host's systemd

Status: accepted, 2026-12-29.

## Situation

ROS 2 Lyrical has ready packages for Ubuntu 26.04 only. Hosts run 26.04, 24.04 or a maker's system, with kernels from 4.9 on.

## Decision

The release holds a complete Ubuntu 26.04 file tree. systemd on the host starts each program inside it with `RootDirectory=`. Each release carries its own unit files, which the host links into `/run/systemd/system` when it mounts the release. One number names what a release may expect of the host. It is built from a Dockerfile, so it is also a container image. On laptops the same Python package is installed with `pip`.

## Rejected

| Alternative | Why not |
|---|---|
| Docker on the robot | A service that must live for ours to live; its group equals administrator rights; systemd would watch Docker's client, not our program |
| Podman | The second choice; used if trial 6 fails |
| Packages built for each host | Lyrical would have to be built from source for 24.04 |
| Unit files installed on the host | An update could not add or change a program, and going back would leave the new units behind |
| Yocto or another own system image | A system to maintain on each board |

## Consequences

Less common than Docker, so fewer answers on the web. A release that needs a newer host is refused until the owner runs the host script. Three things need care: the log sockets, equal account numbers inside and outside, and the GPU driver's libraries from the host.

## Look at it again when

Trial 6 fails on a host that matters.
