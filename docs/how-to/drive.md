# Drive, pick something up, take photos

For a robot that has passed its [first start](first-start.md), or for [the simulator](../tutorials/simulator.md). Everything here is on **Home**, on a computer, a tablet or a phone.

![Home while the robot walks ahead. The camera picture fills the screen, and dashed lines show where the robot will walk. At the top are the temperature of the warmest servo, the connection, the battery and the red button STOP. Over the picture lie a map, a drawing of the robot, four joysticks, and a row of eight signs at the bottom.](../images/home.png)

*Home, with the made-up robot and room that the project uses for its tests.*

## Stop

**STOP** is at the top right of every screen. On a keyboard it is Esc or the space bar. The robot holds still with stiff legs, and refuses to move until somebody presses **Clear stop**. Look at the robot first.

If the website cannot reach the robot, it stops walking by itself after about half a second. If it does not, turn its power switch off; it drops. [All about stopping](../../SAFETY.md#stop-lie-down-turn-off-motors).

## Stand up, walk, lie down

1. If Home offers **Take control**, press it. Only one person or program is in control at a time.
2. Press the first sign of the row at the bottom, **Stand up**.
3. Push a joystick. It must leave its middle before anything moves. Farther is faster. Let go, and the robot puts its feet down and stands.
4. Press the first sign again, **Lie down**, when you are done.

| Joystick | Up, down | Left, right |
|---|---|---|
| **Walk** | ahead, back | a step to the side |
| **Turn, height** | raise, lower the body | turn |
| **Camera** | look up, down | turn the arm, and the camera with it |
| **Shoulder, elbow** | lean the arm forward, back | fold the elbow in, stretch it out |

The robot does not see table edges, stairs, low things, or anything behind it, and it does not avoid what it sees. The map shows what its lidar measures around it, and the nearest thing with its distance.

**With a keyboard:** W, A, S, D walk; Q and E turn; R and F raise and lower the body. The keys begin at the speed **Slow**; hold Shift for fast. Press **?** to see all keys. To have every key on a button,
choose **Keyboard** behind the three dots, the last sign of the row.

**Keep the website in front.** When you close it or look at another tab, nobody is in control, and after a minute the robot plays a few notes and lies down. Come back before that, and press **Keep standing**. **Settings**, **Robot** changes the minute.

## Pick something up from the floor

**This has worked only in the simulator so far.** Begin with something light and soft, a few centimeters wide, and keep your hands away from the gripper.

![Picking up. The camera looks down at the floor, where an orange block lies. Two yellow bars beside the block show where the gripper will close, a dotted line shows how far it reaches, and the wide yellow button reads Hold to grab.](../images/pick-up.png)

1. Walk up to the thing. Press **Pick up from the floor**, the third sign of the row. The camera looks at the floor. The dotted line shows how far the hand reaches.
2. Press on the thing in the picture. Two yellow bars show where the gripper will close. The round handle beside them turns them. Nothing moves yet.
3. Press **Hold to grab** and keep holding. The hand goes down, closes and lifts. Let go of the button, and everything stops; hold it again, and it goes on.
4. Wait for "Holding". "Nothing taken" means: press on the thing again. "Look whether it was taken" means that the robot cannot tell.
5. If the button says **Hold to step closer**, the thing is too far away. Hold it, then press on the thing again.

**To put it down,** press a place on the floor in the picture, and hold **Hold to put down**. To carry it somewhere first, press the third sign again: the camera looks ahead, and you can walk.

The second sign opens and closes the gripper. While the robot holds something that sign does nothing, so that it does not drop by a slip of the finger; the buttons of the panel **Arm and gripper** open it at any time.

## Photos and videos

- **Take photo** is the sign with the camera. **Record video** is the red dot; the same sign ends the video. Behind the three dots you choose how long a video may be.
- They stay on the robot. **Menu**, **Media** shows them, with **Download** and **Delete**.
- **Record everything** keeps pictures, depth, lidar, servos and events in one file, for your own programs or to find a fault. [How to read and play it](recordings.md#record-everything).

Photos, videos and recordings can show your home and the people in it. Everybody who has the robot's password can see them.

## More

- **Your own programs**: [first program in Python](../tutorials/python.md). They can do all of this, too.
- **An AI assistant** that sees through the camera, and asks before it moves: [connect it](assistant.md).
- **An icon on your computer**: [install the website as an app](setup-file.md#install-the-page-as-an-app).
- **Chimes**: [what the robot's notes mean](sounds.md).
