# 24. The power switch is the ordinary way to switch the robot off

Status: accepted, 2026-12-31. It replaces one sentence of record 0021: a damaged calibration no longer keeps the robot from moving. Tried in tests, in the simulator and in an emulated computer whose power is cut (`tools/check power`), not on the robot.

## Situation

The owner turns the switch and shuts nothing down. The switch cuts battery, servos, control board and computer at once, in the middle of anything.

## Decision

Every part must be fit for a cut at any moment, and nobody is asked to shut down first. What is promised to owners:

- The robot starts again by itself, limp, and moves nothing.
- At most about 2 s of a recording and about 10 s of the system log are lost.
- What the page has called stored is stored.
- A release or system that was still on trial is given up, and the one before runs.

How that is kept:

- One way to write a small file, `hexodus_robot.files` in the release and `hexodus_host.files` on the host: new content to the card, then the name, then the folder.
- The file system of the Nano is opened read-only, checked, repaired and only then opened for writing. The first partition is open for writing only for the moment in which a note changes, and has no feature that the old kernel in the built-in memory does not know.
- When the starter cannot open a system, it repairs it. When it cannot be read all the same, it takes the other. (The repair came on 2027-01-02: in the emulated computer a cut during the first start of a new card, whose second system is empty, left one that never started again.)
- When all servos and the motion sensor fall silent together, the guard takes it that the servos let go. It sends no old target when they answer again.
- What only makes the robot better, such as a calibration, never keeps it from moving when its file is damaged, or when an entry in it is wrong: that entry is not used, and named.

Lying down first is advice, not a condition: a standing robot drops about 8 cm.

## Rejected

| Alternative | Why not |
|---|---|
| Ask the owner to shut down on the page first | Nobody does it each time, and a fall or an empty battery does not ask either |
| A read-only system with all data in memory | Recordings, photos and logs would be gone with every switch-off, just when they are wanted |
| A battery or capacitor for the computer | New hardware in every robot |
| Count starts that did not finish, and change the system after three | With the switch as the way off, three short starts in a row are ordinary |
| Write the log to the card at once | Wears the card for a few seconds of text |

## Consequences

A start takes a little longer, and minutes when there is much to repair; the starter waits 180 s in place of 60 s before it resets the board. A trial cannot tell a cut from a crash, so an update must be left alone for some minutes. A memory card that damages itself when its power fails cannot be helped by software; a second card can.

## Look at it again when

A robot does not start after it was switched off, or somebody measures what falling does to gears and arm.
