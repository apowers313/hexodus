# 4. Stop holds, feet come down, and heat always wins

Status: accepted, 2026-12-29.

## Situation

Cutting power drops the robot. Holding for ever overheats the servos until they let go. A person may press Stop because a hand is caught.

## Decision

Stop brings body and limb to rest, puts lifted feet down and holds, latched until it is cleared on a page, also a stop made with button K1. Lying down or turning off the motors does not clear it. Clearing moves nothing and gives control to the page that cleared. Heat or low battery lead to lying down from every state in which servos hold, after a sound, played by the guard from stored poses. Mere absence makes the robot lie down after 60 s, or what the owner has set,, but never after a person's Stop. After a restart in mid-step the stored ending is played once, after a sound. A robot found standing with its servos holding after a restart of the computer is treated as stopped by a person. An orderly shutdown lies the robot down first.

## Rejected

| Alternative | Why not |
|---|---|
| Freeze every joint at once | Three feet may be in the air; those three legs' loads rise from about 10 to 26 to 37 percent of the largest torque |
| Let go on Stop | The robot falls. Turning off the motors is an action of its own, with a confirmation |
| Shutting down a standing robot and leaving it so | Nobody would watch the heat |
| Clearing over SSH with a code from the display | A second way to do what the page does |
| A stop from button K1 is cleared only at the robot, by holding K2 | Was so until 2026-12-30. Holding K2 makes the control board move the legs by itself. K1 cannot be reached on a robot that moves, so it needs no rule of its own |
| Stay standing after a restart in mid-step | Heats the loaded legs until they let go |
| Draw in the feet over the floor before lying down | After a walk two opposite feet can catch and carry the whole robot. The guard lets them step instead, one at a time |
| At rest within 150 ms | From 0.15 m/s, after 65 ms of delay, it needs about 1.8 m/s2 of slowing on paper with nothing to spare; the robot can tip from 1.3 to 1.7 m/s2 when its center of mass is off. 200 ms is the honest number |

## Consequences

The robot can move by itself in five cases: finishing a step, lying down from heat, from low battery, from absence, and before the guard ends in a shutdown. All are announced and stand in `SAFETY.md`.

## Look at it again when

Stop has been tried at every phase of a step on the robot.
