# 17. An update starts once on trial and returns by itself

Status: accepted, 2026-12-29.

## Situation

A failed update must not need a screen and keyboard, also after a power cut.

## Decision

Releases lie side by side. A new one starts once. Only a passed self-check marks it good; until then it refuses to arm. A release never rewrites a file of the owner, so the older one can still read them. Signatures are checked with `ssh-keygen -Y verify`, which every host has. The host knows two keys of the project: the one in use and a spare kept offline.

The owner starts an update on the page. A small host service with administrator rights does it. It accepts seven fixed requests, shutting down among them, from the page program and nothing else, installs only newer signed releases, goes back only to the one before, and acts only under the guard's lock: every servo limp, or the servo supply off.

## Rejected

| Alternative | Why not |
|---|---|
| Two system partitions with an update program (Mender, RAUC, OSTree) | Good for one board, and used for the Nano's host (record 0020). For releases on every board: each start-up differs, and four boards are too many for two people |
| Page program with the right to update | Whoever breaks into it would own the computer |
| Update service inside the release | A bad release could break the way back |
| `apt` packages | No clean way back |
| One signing key | If it is lost, no robot in the field can take another release from the page |
| Keys of owners, managed by the update service | The owner is administrator and can install an own build by hand |
| Pulling container images | Needs a container engine and a registry |

## Consequences

The update service itself is renewed only with the host's scripts; the number in record [0009](0009-one-release-run-by-systemd.md) says when. The Nano's host is replaced as a whole and returns by itself (record [0020](0020-the-card-described-by-files.md)). Other hosts have no automatic way back; a second memory card is the answer.

## Look at it again when

One board becomes the only one that matters.
