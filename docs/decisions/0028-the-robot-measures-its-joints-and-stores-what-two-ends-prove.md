# 28. The robot measures its joints at their own ends, and stores what two ends prove

Status: accepted, 2027-01-01. It replaces record 0023 and changes 0021. Tried in the simulator, not on the robot: no motor has pushed a knee or a hip against its own metal yet.

## Situation

**Check servos** turned each joint by a few degrees and stored nothing (record 0023). So a cable that holds a joint, or a horn that sits a few degrees off, stayed unnoticed, while the robot walked short and drifted to one side. The owner wants each servo turned through its whole range, and what can be set right by itself set right.

Most joints have no end of their own within what a servo can report. The drawing shows two kinds that do: a knee ends on both sides, a front or rear hip on the side away from the middle leg.

## Decision

Each joint turns through the whole range of the robot file, where nothing else is near. Knees and corner hips go on, slowly and past their limits, until they fall 3 degrees behind: that is their end. They go back at once, and three touches must agree within 1 degree. The safety program allows this for one joint at a time (`touch`, ARCHITECTURE 10.5).

| Found | Stored | Why |
|---|---|---|
| both ends of a knee lie off to the same side by the same amount (within 2 degrees), from 2 degrees to a whole tooth (14.4), what is stored already counted in | its zero point | neither a cable nor a thing in the way can imitate that |
| the same, and the outer end now lies beyond what the servo can report | its zero point, from the inner end | the knee must have run freely to where the servo's numbers end |
| something holds a joint of a leg inside its range, at the same place in two checks running | a narrower limit, 2 degrees before it. Not when a stored motion needs more | a chair leg stands elsewhere the next time |
| something holds a knee past its limit but before its end | nothing; it is said | its range is whole |
| one end alone is off, all knees are off alike, a hip or an upper leg is off, the arm is held | nothing; it is said | a horn and a cable look the same there, or the drawing is wrong |

An end is compared with the drawing, which is good to 3 degrees, and with the median of the like ends of at least three other legs.

What was stored counts after a restart of the programs, which the check asks for itself: the robot lies with its motors off. The page names every change. `calibration-before.toml` keeps the joints as they were before the first one, and **Undo** puts them back; what is level stays. When another servo sits in such a place, its entry is deleted, once the motors are off, and the page asks for a new check: a zero point that is a tooth wrong would be worse than none.

The floor still tells which upper leg sits a whole tooth off, and nothing of it is stored.

## Rejected

| Alternative | Why not |
|---|---|
| Move the limits of the robot file out to the metal | Every gait and program would get a limit beyond the metal. And once a narrower one is stored, no later check could reach that end again |
| Store what one end says | A cable that is too short looks just like a wrong horn |
| Ask before storing | The owner wants it set right by itself. It is shown, and can be undone |
| Turn the arm against its ends | It has none: its servos stop at numbers stored in them, however they are mounted. The shoulder meets the robot itself (record 0023) |
| Store what the floor says | Play of the gears and an ordinary floor make as much as the error that would be corrected (record 0023) |
| Write the correction into the servo | Record 0016 |

## Consequences

The check takes about fourteen minutes instead of three and a half, with a rest on the floor after every two legs. A knee presses on its own metal for about 0.6 s, with a target at most 6 degrees past it. Any other program that holds it there, 3 degrees or more past, is stopped after about a step cycle. The servos report no force, so nobody knows yet how hard that is; the order of the first trials is in [later.md](../later.md).

A knee whose horn sits one tooth off is reckoned with, and called so: its range is then a tooth shorter on one side until somebody mounts it anew.

## Look at it again when

The first knee of a real robot has met its end. Or when hips and upper legs can be measured well enough to store: two checks on two floors must agree within 1 degree first.
