# 20. The Nano's whole system is described by files and replaced as a whole

Status: accepted, 2026-12-30. Tried on the robot by hand; the update service does not do it yet.

## Situation

A Dockerfile describes programs in a container. It says nothing about kernel, partitions, start-up or drivers. A card that was set up by hand cannot be made again, and nobody can say what is on it.

## Decision

`boards/jetson-nano/` describes the whole card.

- `card/mkosi.conf` lists the packages, and folders beside it hold our settings files. `mkosi`, an image builder of the systemd project, makes the system from them.
- All Ubuntu packages come from the archive as it was on one named date. The kernel has a version, a checksum, a settings file and numbered patches.
- The card has two system partitions. A new system is written to the one that is not running and is tried **once**. After one minute in good health it writes its own name down as the good one. Otherwise the next start uses the old one.
- Network password, SSH keys, the robot's identity and the owner's settings are never in the image. They are carried over when it is written.

## Rejected

| Alternative | Why not |
|---|---|
| Dockerfile for everything | needs a second tool for kernel, partitions and start-up anyway. It stays the tool for the release (record 0009). |
| Yocto, NixOS, Buildroot | made for this, but they leave Ubuntu's packages and with them the ready-made ROS 2 packages (judgment). |
| A script of commands run on an installed Ubuntu | depends on what was there before. It stays the way for boards whose maker supplies the system. |

## Consequences

The robot can build its own next system in a few minutes. Whoever builds needs NVIDIA's files, which may not be passed on, so finished images are not published (since record 0025 one without these files can be). If NVIDIA or Ubuntu's dated archive takes files away, an old system can no longer be rebuilt: each maintainer keeps the downloads and the last good image.
