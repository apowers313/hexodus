# 25. GitHub signs the releases, and the robot compares the number of the repository

Status: accepted, 2026-12-31. It replaces the part of record 0017 on signatures and keys. The rest of that record stays. The check was tried on a real signature of GitHub, on a PC; no release of this project has been signed yet.

## Situation

The website of the robot installs programs that get full rights. The project had planned two keys of its own, kept at home, and never made them. The owner wants builds signed at GitHub, a robot that says where its software is from, and a way for unsigned software that is meant for developers.

## Decision

- `.github/workflows/release.yml` builds a version tag, and GitHub signs the lists with an artifact attestation. A person publishes the draft.
- The robot takes a release from the website only from our repository by its number, our workflow, the tag of this version and a computer of GitHub. It checks with GitHub's program `gh`, without a network.
- Nothing below the highest signed release that was ever good on this robot is installed from the website.
- The complete system of the Jetson Nano is built and signed by the same workflow. `card/put-on-spare` takes a packed one only with that signature, or with `--unsigned`. NVIDIA's driver libraries are in it with their license, as the owner of the project decided on 2026-12-31. With them go the driver's firmware and, inside the kernel, the firmware for USB. Their licenses allow passing them on unchanged, for an open operating system and with the text of the license. CUDA is not in it: its license keeps the compiler for internal use. Publishing cannot be undone, and the owner has not named the firmware, so GitHub makes the system only after one setting there says yes to all files of NVIDIA.
- Unsigned software comes only over SSH, with the word `--unsigned`. It works fully, is called an own build, and is shown as not signed.

## Rejected

| Alternative | Why not |
|---|---|
| Two keys of our own, one of them a spare offline | Something to keep, to lose and to replace. They do not say from which source a file was built |
| The name of the repository alone | Whoever makes a repository under a name that became free would sign for our robots |
| `cosign`, `sigstore` for Python, a checker of our own | 138 MB; 13 packages in a host part that has none; security code that two people would have to maintain |
| No updates on the website at all, only over SSH | It would save the update service, which is built and tested. But owners without a terminal would stay on old software with known holes. With the signature, the trial start and the way back, a bad or false release does little |
| An upload on the website, or a switch there that allows unsigned software | Whoever breaks into the web program would own the computer |

## Consequences

Whoever has a maintainer's login at GitHub can publish a release that robots accept. It stays visible in a public log. When the repository is lost, robots take no more updates from the website until each owner runs a newer `host/install`: a new repository has another number, also under the old name. After renaming the repository, never let the old name go to somebody else: robots look for updates under it.

## Look at it again when

A second maintainer joins, who could keep a spare repository or give a second signature. Or GitHub ends the service.
