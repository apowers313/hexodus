# Safety

Read this before you switch on a real robot with this software. It is for the ROSpider: six legs and 24 servos strong enough to pinch.

**Nothing here is certified.** **One real robot has walked on the floor with this software, for a few minutes on two days**, with versions up to 0.1.9: on 2026-12-31 ahead, back, to both sides and turning, on tiles, up to 0.15 m/s, and on 2027-01-02 about four meters ahead in short walks. Nearly everything below was tried only with a simulated robot. The
software is given without any warranty ([license](LICENSE)). This is not a page of Hiwonder. Read the maker's own safety notes too, above all those on battery and charger.

## What stays unsafe, whatever the software does

- **Nobody can stop the robot when its computer loses power or hangs.** The servos then keep holding their last position until they get too hot or the
  battery is empty. Then the robot drops. The control board has no time limit of its own. The Jetson Nano restarts itself after a hang, which takes a minute or more. That was seen on the bench, never while the robot stood.
- **Stop is not an emergency stop.** The button on the page, the Esc and Space keys and button K1 on the board all ask a program to act. The only stop in hardware is the
  power switch, and it lets the robot fall.
- **The STOP button on the page has one use only; the keys have a second one.** Esc and Space stop the robot while it moves, and at any time while a program, the assistant or another
  computer is in control, also in a pause. When the robot rests and nobody else is in control, Esc closes what is open on the page, and Space does nothing.
- **Never hold button K2 on the control board.** On the robot we tried, the board then moved the legs by itself for 9 seconds. The software cannot switch that off. It now holds the legs against it, which was tried only in the simulator. The power switch ends it, and the robot drops.
- **The control board itself can hang.** Then only its reset button or the power switch brings it back.
- **After a Stop the servos hold with force.** A trapped finger stays trapped until somebody turns the motors off. On the page: **Details**, then **Turn off motors...**.
  Support the body first, because it drops.
- **The robot does not see table edges, stairs, low things, or anything behind it.** It does not avoid obstacles by itself.
- **The robot may fall over.** The gait is tested not to, on a level floor in the simulator. Nobody checks the balance while it walks.
- **A damaged command can pass.** Commands to the servos carry a short checksum. About 1 in 256 damaged ones passes it, and is corrected about a thirtieth of a second later.
- **Shutting down the computer does not switch the robot off.** Only the power switch does. After **Shut down...** with the switch left on, the control board and the servos still have power and no safety program runs, so nothing holds the legs against button K2: turn the switch off. The software needs no shutdown first ([below](#switch-it-off)).

## Before the first movement

1. Put the body on a stand, with all feet in the air. The software does not ask for it.
2. Know where the power switch is, and keep a hand near it.
3. Know **STOP** on the page. That is the normal stop. Button **K1** on the control board stops too, with a short press, but it is small and sits inside the body:
   never reach for it while the robot moves. Nobody has tried a long press of it.
4. Clear the floor around it. Never let it walk on a table.
5. Keep fingers, hair and cables away from the joints. The arm moves too when the robot stands up or lies down. Take care of children and animals.
6. Let it stand up on the stand before it carries its own weight, and look whether all legs stand alike ([first start](docs/how-to/first-start.md)). Nothing in the software asks for this or notices a servo that sits wrongly on its axis.
7. Stay with the robot whenever its motors are on.

## The battery

The maker's own notes on battery and charger count. Those that matter most:

- **Unplug the charger before you switch the robot on.** The charger and the robot share one line in the control board, so the robot must never run while it is charged.
- **The charger belongs only into the charging socket of the control board**, on the side of the robot. Its plug may also fit the round power socket of the computer, which bears 5 V. The charger gives more than twice that, and can destroy the computer.
- Do not charge a battery that is swollen, damaged, wet or hot, or that reads below 9 V. Stay near while it charges, and unplug the charger when its light turns green.
- Charge at 10 V or earlier. The robot warns by itself, and lies down before the battery is harmed.

More, with pictures: [the public ROSpider specification](https://github.com/apowers313/rospider-specs/blob/main/hardware/power.md).

## Stop, lie down, turn off motors

| | What it does | Use it |
|---|---|---|
| **Stop** | The feet come down, then everything holds. The body is almost at rest after 0.2 s, in the simulator. It stays stopped until a person clears it | whenever something is not right |
| **Lie down** | After a walk the feet first step back under the body, one at a time. Then the belly goes to the floor and the motors let go. It takes up to 11 seconds, the longest when the arm was stretched out to the side. The robot plays a few notes first unless a page asked | to end, and when servos are hot |
| **Turn off motors** | Everything lets go at once, and the robot drops. Only possible after a Stop | when something is caught |

Whoever clears a stop looks first: somebody may have a hand under the robot. It is cleared on the page, also a stop from button K1.

## Switch it off

Let the robot lie down, then turn the power switch. That is the ordinary way, and nothing has to be shut down first. Who wants to can: **Shut down...** in **Menu** lays the robot down and shuts its computer down. Turn the switch when the robot's display says "Safe to switch off".
After a Stop it waits until somebody has looked and cleared it: lying down could press on a hand under the body.

- **Let the robot lie down before.** If it stands, it drops: by about 8 cm in the simulator, and the arm falls too. What many such drops do to the gears is not known.
- Keep your hands out from under body and arm.
- After it is switched on again, all motors are off and nothing moves until somebody asks for it. A Stop from before is forgotten.
- Between off and on, wait a few seconds. If the servos alone lose their power for a moment, the robot stays limp and says that control has ended (tried only in the simulator).

What a power cut can cost is in [first start](docs/how-to/first-start.md#5-switch-it-off).

## What the robot does by itself

These rules cannot be switched off. The names are those that programs and logs use; [all codes](docs/reference/codes.md).

| When | It |
|---|---|
| nobody has been in control for 60 seconds (`nobody`; the settings can say 10 to 600) | lies down, after a chime |
| the program or page in control sends nothing for half a second (`silent`) | sets its feet down and stands. A page stays in control for 3 seconds and moves the robot again with a new press; then the rule above |
| a joint does not go where it should (`joint_blocked`) while the robot moves | stops |
| something pushes a joint away while the robot stands still (`joint_pushed`) | lets it stay there, and brings it back before the next movement |
| a servo does not answer (`joint_silent`) | stops. About 30 seconds later it lies down once, for `no_temperature`: wait for that before you look at a cable |
| the body tilts by more than 35 degrees (`tilted`) | stops, and does nothing else until it is level |
| the walking program fails (`walking_silent`) | brings the feet down and stops |
| the walking program would bring arm and body together (`own_body`) | the same |
| the safety program finds a mistake of its own (`own_fault`) | stops |
| the control board falls silent (`board_silent`) | says that its state is not known. It cannot do more |
| the computer has restarted while the servos held (`restarted`) | stays stopped until a person looks |
| a leg servo reaches 70 C, one at the end of the arm 55 C (`servo_warm`) | does not start to walk |
| a leg servo reaches 80 C, one at the end of the arm 65 C (`hot`) | lies down, and waits until it has cooled |
| no temperature is known for 30 seconds (`no_temperature`) | lies down |
| the battery is under 10.0 V (`battery_low`) | does not start to walk |
| the battery is under 9.6 V (`battery`) | lies down, and waits for 11.1 V |
| the tilt sensor is silent (`no_tilt`) | does not start to walk |
| the settings hold a mistake (`settings_refused`) | does not move |
| its software is told to end (`shutting_down`) | lies down first |

Known gaps:

- A leg joint that is held while it swings by less than about 8 degrees may not be noticed, as the hips in a walk to the side. One that swings by little more, as the knee of a middle leg at full speed, may push for 6 seconds before the robot stops. Tried only in the simulator.
- Where each joint of the legs really ends has not been measured. The built-in ranges come from the maker's drawings, from calculation and from one robot.
- Without a calibration the 35 degrees are counted from what the tilt sensor reads, as it comes. On the robot we tried it read 2 degrees at rest on a box.
- A walk of an ordered distance is measured with the lidar. One that is wrong without anything contradicting it can make the walk half longer than ordered, at most 0.4 m. Leave that much room, above all at stairs.
- When every answer of the control board is lost, the robot moves on for a little more than a second before that is noticed.

Limits of joints and speeds are checked by the safety program for every command, whoever sends it: page, Python, ROS, assistant or an own gait. A settings file can
make them tighter, never looser. It also refuses what would bring the arm into a leg, the body or the lidar (`own_body`). It does not know the floor, nor what the gripper holds. How this works: [section 10 of the architecture](ARCHITECTURE.md#10-control-ownership-and-safety).

Before a movement that no page ordered, the robot plays a chime: [which one means what](docs/how-to/sounds.md). **The owner can turn each of
them off, and then the robot moves without a warning.** It still waits as long before it moves. Leave them on where others are near the robot.

## Tell us

If a robot did something this page does not say, please report it with the log: [CONTRIBUTING.md](CONTRIBUTING.md#report-a-fault).
