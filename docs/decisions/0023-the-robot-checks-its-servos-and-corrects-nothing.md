# 23. The robot checks its servos by itself, and corrects nothing

Status: replaced by record [0028](0028-the-robot-measures-its-joints-and-stores-what-two-ends-prove.md), 2027-01-01. Accepted 2026-12-31. What it says about the arm and the floor still holds.

## Situation

The calibration by hand (record 0021) needs a stand that is high and firm, and 24 joints turned by hand. A robot that stands on the floor can move each servo by itself. The question was what it can learn from that, and whether it may store it.

## Decision

The page offers **Check servos**. The robot lies, raises its arm and turns each joint of it; then it stands up and lifts one leg after the other, moves its three joints, and lets the foot down until it meets the floor. It says for each servo whether it answers, follows, stays below its warning temperature and gets as much voltage as the others, and whether a leg servo sits a tooth off on its axis. It **stores no zero point**.

| Zero point of | What the robot can find by itself |
|---|---|
| upper leg, knee | one tooth (14.4 degrees), because then the feet do not lie in one plane. A knee shows less: every one is found on a smooth floor, half of them on one uneven by 3 mm, never on another servo (calculated). For its sake each foot is let down twice, the second time 6 cm nearer to the body. Two teeth look like another servo one tooth off, so only one is named; the next check finds the second. A leg that points too low is met earlier: it alone carries the robot, standing up ends with `joint_blocked` at a joint of that leg, and the check says so (tried in the simulator with three servos) |
| hip | nothing: it turns the foot along the floor. People see it: the middle legs point straight out |
| arm: turntable, shoulder, elbow, wrist, wrist turn, gripper | nothing. People see it: the folded arm points straight ahead |
| all | a stored correction of more than 30 steps, which the maker's own tool gives only to a horn on the wrong tooth |

## Rejected

| Alternative | Why not |
|---|---|
| Turn each joint of the arm against its end, and take the known angle of the end as the zero point | Most have no such end. On 2026-12-31 the arm of a real robot was turned until it went no farther. The elbow on both sides, wrist and wrist turn on one, and the gripper stopped within 4 steps of the limit **stored in the servo** while the target ran on. A servo stops at its own number however it is mounted, so this says nothing. The other side of wrist and wrist turn stopped 14 and 10 steps before the stored limit: perhaps real ends, seen once, on one robot, so nobody knows where they should be. The turntable was not tried; from the drawings nothing is in its way. The shoulder met the body |
| Take the shoulder's contact with the body | It gave where the arm rests to about 3 degrees, on one robot. A correction may be 1.15 degrees at most |
| Open the gripper to its end | Beyond 48 degrees its gears can part. The check stays between closed and the open angle of the robot file, which is 41 degrees |
| Store what the floor says about the legs | Play of the gears, a servo's rest short of its target and an ordinary floor make 1 to 2 mm at the foot, which is about 1 degree at the joint: as much as the largest correction allowed. It would exchange one error for another |
| Correct a horn that sits one tooth off | The limits of the joint would shift with it. The horn must be moved |
| Name a servo that warms more than the others | Good servos differ too much. While the first robot stood for 2.5 minutes, all six upper legs, one middle hip and the turntable warmed by 17 to 22 C, the other hips and the knees not at all (measured 2026-12-31) |
| Let the walking program do the check | Then it would have a second task and a second way to be driven. The check is a client of the guard like every other |

## Consequences

The guard's messages got one new part: a wish may name the three joints of one leg (ARCHITECTURE 11.4). No rule was loosened and no end is touched with force. An own gait may ignore that part; then the check says that the legs were not checked.

## Look at it again when

The camera is used for it: seen by the depth camera, the floor gives the sum of shoulder, elbow and wrist. Or when the body's tilt is recorded while the outstretched arm turns: that could give the turntable.
