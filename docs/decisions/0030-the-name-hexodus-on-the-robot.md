# 30. The names on the robot are Hexodus too

Status: accepted, 2027-01-02. It carries out what record 0026 left for the next system image.

## Situation

Record 0026 gave the project the name Hexodus, and left the old word in every name that the system installed on a robot and a release use for each other: a release with new names does not start on a system with old ones.

## Decision

With the system image of this version those names change too. The package of the robot's own programs, `rospider_os`, is `hexodus_robot`. Folders, accounts, groups, units and programs on the robot, and the files of a release, carry `hexodus` where they carried `rospider`. In the compute library `hexodus_compute_` takes the place of the prefix `rc_`. "rospider" stays where it means the robot that Hiwonder makes.

## Consequences

A robot takes this version only as a whole new system, which has a release with the new names built in. The host of an older system asks for the old names and refuses a release with the new ones, and `host/install` refuses a system that has the old names. `put-on-spare` still finds the owner's files under the old names on the card that it replaces, and the player still reads recordings with the old names. A release with the old names does not start in the new system, so the page does not offer to go back to it.
