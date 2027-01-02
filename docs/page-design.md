# Design of the page the robot serves about itself

This document describes the web page that a small robot serves from its own computer on a home
network, in enough detail to draw and build its screens. With the page the owner sees the robot's
state and sensors, drives it, moves the arm, takes pictures and keeps recordings, changes
settings, sees faults, and stops it at once. The first robot is a six-legged walker: 18 leg
servos, an arm of 6 servos that carries a gripper and a depth camera, a lidar, a tilt sensor, a
battery, two buttons, a small display and a buzzer, on a Jetson Nano computer. The same interface
must later serve other robots and other computer boards without being rewritten. It is for current Chrome, Edge, Firefox
and Safari on computers, tablets and phones, with mouse and keyboard or with fingers.

How to read it:

- Facts come from the sources listed in section 19 and from the design of the software stack. "Confirmed"
  after a fact means that the source was opened twice and says what is stated here.
- "Judgment" marks a choice that no source makes for us.
- Every number proposed for this robot is a starting value to be tried on the robot.
- The real robot has been set to walk, stopped and watched with the page, up to version 0.1.9 of 2027-01-02. What came later, such as picking up, was
  tried only with made-up and simulated robots. Section 18 lists the tests that must come before the design is fixed.
- Names and numbers in examples (robot-7f3a, home-wifi, gait-test, 11.4 V, software 0.4.2, the
  poses, the walking speed) are made up. The thresholds in sections 3 and 12 are the stack's.
- "The stack" means the whole robot software this page belongs to. Two files describe it: the
  stack requirements ([`requirements.md`](requirements.md)) and the stack design
  ([`ARCHITECTURE.md`](../ARCHITECTURE.md)). The design is followed where they differ.
- "The owner" is the one person who owns and uses the robot. The page has no other kind of user.
- Decided: Home is built around what the robot sees, and Stop is at the top right.

## 1. The short version

1. **Home is the robot.** What its camera sees, a map, the robot as it stands, and every control for
   driving it. Screens are the robot's parts, never developer topics.
2. **One bar is on every screen**: the menu, the state in words, the warmest servo, the signal, the battery, and Stop. Who
   is in control, faults and a recording appear in it only when there is something to say.
3. **Stop sits at the top right on every screen and in every state.** It always reads "STOP" and
   looks the same. One press, never a question, from every signed-in page. The robot stands still
   and holds until the stop is cleared.
4. **What came of a press is said beside the button, not on it**: in the bar and in one banner
   under it. The page says "Stopped" only after the robot has confirmed it. Without an answer the
   banner turns red: "Robot may still be moving".
5. **One owner, one password.** No user names, no accounts, no roles. Every signed-in browser can
   do everything the page offers.
6. **One computer or program moves the robot at a time.** The page takes control as part of standing
   up. It names the one in control only when it is not this computer, and then offers "Take
   control", one click.
7. **The robot stops by itself** half a second after the last valid command, and lies down after
   60 s with nothing in control, counted down on every page. It does not lie down for absence after
   STOP was pressed in a browser. A returning connection starts nothing.
8. **Driving is one composed screen**: the camera picture fills it, and over it lie the map of the lidar, the robot in three
   dimensions and the controls. Four ways to walk: joysticks, buttons or keys that move the robot while pressed, dragging on the map, and steps.
9. **A button is one line: a verb, or a verb and a noun.** It never holds a status, a reason or a
   consequence. A fact is shown once, and only when it is not normal. Section 11.8 has the rules.
10. **Few alarms, in two levels**, Warning and Caution. Each says what happened and what to do. A
    value that is no longer fresh says so in words.
11. **An action that cannot be used now stays in its place, dimmed, and a press says why.** What this robot can never do is not shown. A value explains itself when clicked.
12. **Three layouts of Home, one of every other screen**, for computers, tablets and phones (9.1). Text at 200% and a page
    zoomed to 400% stay usable: the columns then follow each other.
13. **The page draws what the robot says it has.** One registry of object kinds drives the pages,
    the programming interface, the assistant's tools and the reference documentation.
14. **Technology**: React and TypeScript built with Vite into static files; its own small
    components with plain CSS and one theme; state on one WebSocket and pictures on another; one schema written
    as Pydantic models. Pictures are single JPEGs. HTTPS only on the network.

## 2. Who uses it and for what

The robot is for home, hobby and research and has one owner. The owner often has several computers
connected at once, and sometimes a program or an AI assistant as well.

| Who | Computer and place | Wants | May do |
|---|---|---|---|
| The owner | laptop or desktop, often with a terminal beside the page; at home, sometimes outdoors with no internet | see, drive, move the arm, take pictures, keep recordings, find out why something failed, stop | everything the page offers. Limits are changed only in the robot's settings file |
| The owner's program | connects with an application key | move the robot and read sensors in a few lines | take control when it is free, move within limits, Stop. Not: take control from another, clear a stop, turn off the motors |
| The AI assistant | connects with its own key | a few clear tools with honest answers | only while the owner allows it: stand up, walk, lie down. Pictures and Stop at any time. Not: move the arm, clear a stop, turn off the motors, change anything |
| Bystander | is called to the computer when something goes wrong, or stands at the robot | make it stop | Stop on a page that is signed in; the power switch otherwise, and the robot drops |

The page must also work with a keyboard alone, with a switch or head pointer, with a screen reader, with a tremor, for
eyes that cannot tell red from green, and with large text.

What follows from this (judgment):

- Some days the page is used for one minute, some days for four hours. Every screen must say what
  it is for, and nothing may cost a long session a lie-down for a glance at another window.
- The page is used while the eyes are on the robot. The few state changes that matter need sound
  as well as text.
- "Make it stop" is the first usability test, with a person who has never seen the page: Stop
  pressed within 2 seconds by five people out of five.
- The same pages serve driving and developing: each object ends with a "Developer details" section.

The jobs, in the order of how often they happen: check the robot's state; drive it; move the arm
and gripper; take a picture or keep a recording and fetch it later; look at what is around the
robot; deal with a fault and find its cause; change a value and try again; watch a program or the
assistant work; set the robot up; add a sensor. Stop is not a job among these; it is available
during all of them.

## 3. Fixed points taken from the stack

### 3.1 What the stack says

| Point | What the stack says | Effect here |
|---|---|---|
| Names of the stopping actions | Stop, Lie down, Turn off motors | button labels |
| What Stop does | Body and arm come to rest (about 0.2 s by calculation), lifted feet go down, all servos hold. From every signed-in page, always, no control needed, no confirmation. Latched until it is cleared on a page; clearing moves nothing and gives control to the page that cleared. Stop ends the present control | "Clear stop", one click |
| After a Stop on a page | The robot does not lie down merely because nothing is in control. Only heat or low battery may lie it down, after 5 s of warning sounds | Section 12.8: Stop is also how to leave the robot standing |
| The robot's own button | Stops the robot. It is small and out of reach on a robot that moves. A stop made with it is cleared like any other | "Stopped at the robot" |
| Lie down | Sounds unless a page asked, lowers the belly, rests the arm, lets go. From whatever is in control, or the robot itself; from any page when nothing is in control or after a Stop, which stays in force | Section 11.1 |
| Turn off motors | All motors, or those of one leg or the arm, let go at once; with all of them the robot drops. From a signed-in page only, after a confirmation, when the robot is stopped, at rest and level. Not a program or the assistant. The robot never chooses it while it stands | The banner after Stop |
| Lost client | A command is valid for 0.5 s. Then the robot stands still with all feet down, and nothing is latched. A program loses control at once, a page after 3 s without any message: after a shorter gap its next press moves the robot again. While the robot stands, control also ends after 3 s without any message, when its page is hidden, and 5 minutes after its last command. The page sends a small message ten times a second to hold control while the robot stands; while the robot stands up, 0.5 s without it halts the robot where it is. Nothing moves again by itself | Section 12.1 |
| Nothing in control | Motors on with nothing in control for 60 s (the owner can set 10 to 600), and no Stop from a page: a sound 2 s ahead, then lie down | A countdown on every page |
| Taking control | A page takes free control as part of standing up, "Keep standing" and "Clear stop", and may take it from anything else; the robot stands still first. Every client sees what is in control, since when, and why the last one lost it. The requirements ask that every page shows a change within 1 s | Sections 11.4 and 12.5 |
| Allowing motion | Holding control moves nothing by itself; a separate request (`arm`) allows motion. It reads all joints first and is refused, with the joint named, if one does not answer | The page never shows this word. It sends the request together with taking control when the robot stands, and with standing up when it lies (judgment). If it was refused when control was taken, for example because the connection was held up, the next press on a control that moves the robot sends it again: once for each press, never by itself, and not while a motor is off. The press then moves the robot, or a note says why not. "On a stand" travels with it (section 11.7) |
| Programs | Each program of the owner signs in with an application key. A program may take control when it is free, never from another; it may Stop; it may not clear a stop, turn off the motors or allow the assistant | Section 12.7 |
| Assistant | Connects with a key of its own that can do nothing else. Motion only after the owner has allowed it on a page, for 10 minutes. The permission ends on Stop, when a page takes control, when the robot has lain down, and 3 s after the last visible page is gone. Its tools: read the state and the meters, take a picture, keep a picture or video on the robot, read distances around, ask for control (the question waits up to 60 s), walk for at most 10 s after a sound, stand up or lie down, shut the robot down when a person asks for it, give control back, Stop. No tool moves the arm, clears a stop, turns off the motors or changes a setting | Section 12.6 |
| Handheld controller | In the stack's first release it is shown and does not drive | Never in control in this design |
| Rules the robot follows by itself | Section 12 lists them with their numbers: servo heat (70 and 80 C; 55 and 65 C for the four servos at the end of the arm), battery (10.0 and 9.6 V, judged over 10 s), a servo or the walking program gone silent, a joint that does not follow, tilt past 35 degrees. While it is tilted, the robot refuses to clear the stop, to lie down on request and to turn off the motors | Sections 11.3, 12.3 and 12.4 |
| Old data | A value older than 3 of its periods is marked; older than 10 it is replaced by "no data". The safety program's state reaches the page 10 times a second. A control board silent for 0.25 s gives the state "not known", never the last good state | Sections 11.6 and 12.1 |
| Pictures | Fetched one at a time on a connection of their own: the page asks for the next picture and gets the newest. All viewers share one JPEG. The camera is told to stop 30 s after the last request | Pictures can never delay state or Stop; a slow viewer delays nobody |
| Recorder | Records small data (state, joints, temperatures, voltage, tilt, scans; no pictures) while a servo holds and for one minute afterward, events always, in a ring of 4 GB, about 11 hours of standing and walking. After a fault the last 10 minutes are set aside. The last stops are kept with their source and reason | Section 9.9; "why did it stop" is in the log |
| Access | A fresh robot serves one locked screen, which takes the first password with the code on the robot's display. Without any network it opens a Wi-Fi of its own, and there one plain page takes password and home Wi-Fi. A setup file on the card can do the same. The page is one HTTPS port with a certificate the robot made; the browser warns until the owner installs it. Plain HTTP otherwise has only the page that prepares for the browser's warning and leads on to HTTPS. One password, no user names, no roles. A browser stays signed in for 90 days after its last use. Changing the password signs out all others; forgotten, it is set again with the setup file | Sections 9.12 to 9.14 |
| Settings | One file that the owner edits, read at start. A file with a mistake is refused, the last good settings stay in use, the robot does not move until it is corrected, and the page names the line. Limits can only be made tighter than the robot's own file, and no limit is changed by a web request | Limits are shown read-only, with where they are set; a mistake in the file is a Caution with its line |
| System check, logs, updates | The robot checks itself at every start and when the page asks. The page can fetch the logs, install a newer signed release, go back to the one before, restart the robot's programs, and shut the computer down; the last four only while every motor is off, or the servo supply is off | Section 9.12 |
| Joint ranges | Built into the release. Nobody sets a joint by hand | The page offers no calibration of joints. What **Check servos** sets by itself it shows, with **Undo** |
| The robot's own devices | Buzzer: sound before motion that no page commanded. Display: state and address | The address the owner types; section 3.2 asks for more |
| Lidar | Blind from 120 to 240 degrees, behind the robot. The robot does not see table edges, stairs or low things | The lidar picture shows the blind spot and says what it can't see |
| Servo supply | A board fed from USB alone is reported as "servo supply off", not as an empty battery | "Servo power off", a state of its own |

### 3.2 What the page needs from the stack

Each of these is judgment and needs the stack design's agreement. Until then the page shows
what the stack offers. Point 2 is met by `lie_down_in` in the state.

1. A sound before the first walk of a program, with a stated lead time (2 s as a start). The stack
   sounds before a program's stand-up, the assistant's motion and every motion the robot starts by itself. One sound for a run of the
   assistant's moves, not one before each. No sound when control moves between the owner's computers.
2. The seconds left before an automatic lie-down as part of the state the safety program sends.
3. Whether the robot lies down for absence after a stop made by a rule. After a stop for tilt it
   should not: the robot may be on an edge.
4. Whether the tilt rule runs while the motors are off, when somebody carries the robot. This
   design asks that it does not: it should raise no stop, no Warning and no buzzer.
5. For charts: the history of a value from the recorder's ring. For recordings: keep a stretch of
   the ring by request, list, describe, download and delete.
6. A list of the robot's programs with state, restarts and last log lines; a restart of one
   sensor's program.
7. Whether a few slow steps stay allowed below 10.0 V, so that a robot can be walked off a table
    or out of a doorway before it lies down.
8. What the Stop button on the robot can still do when the safety program itself is not running.
9. The display reading "Web page: off" until the page is switched on, never a bare address.
10. Motors on for the arm alone while the legs stay off, so that the camera can be aimed with the
    robot lying on a desk.
11. A bounded move ("walk 3 steps", at most 10 s) that the robot's web program carries out by
    itself, as the assistant's walking tool does, so that a step does not depend on the timing of
    the connection. Until then the page sends a step like any other command.

### 3.3 What ships when

The stack design's first release has a small page and leaves out, on purpose, editing the settings
file in the page, downloading recordings in the page, driving by a handheld controller, video better than
JPEG, and microphones. This document designs the whole interface so that the first screens are not
drawn twice, and marks each screen with its step.

| Step | Screens |
|---|---|
| 1, with the stack's first release | the frame (bar, Stop, banner); sign-in, Password and access; Home; Robot; Sensors; Logs; Settings |
| 2, built in part: pictures, videos and recordings are kept on the robot, and some settings can be changed | Pictures and recordings kept on the robot; changing settings; the list of programs. Charts read the robot's own record from this step on; in step 1 a chart shows what the page has received since it was opened, and says so |
| Later | section 16 |

## 4. Design principles, each with its evidence

**1. Stop is one control in one place: one press, never a question, and it is called "Stop".** ISO
13850:2015 requires that an emergency stop "shall be available and operational at all times" and
that pressing it does not "require the consideration of the resultant effects" (both quotes
confirmed). A page that can be closed, hidden or cut off cannot meet the first, so the control must
not be called an emergency stop. A stop that stands still and holds meets the second. Hello
Robot ("runstop ... not equivalent to an Emergency Stop") and Clearpath ("Motion Stop") avoid the
term (confirmed). Fluidd and Mainsail ship with stop confirmation switched off (confirmed in their
source). No study comparing a confirmed and an unconfirmed stop was found. "One place" is meant
literally: the right end of the top bar. No other control carries the word
"Stop", and the label of this one never changes.

**2. The page shows the robot's stop state, not the button's, and a failed stop cannot be taken for
a confirmed one.** Hello Robot's staff filed a bug, open since 2024-10, that the stop button of the
Stretch web interface "works probably less than half the time, and when it fails usually freezes the
robot" (confirmed; the report holds no diagnosis). So the page says "Stopped" only after the robot
has confirmed it. The button itself always reads "STOP", so that nobody has to read it to learn what
it does; the outcome is told right under it, in the bar and the banner. A failed stop begins with
other words ("Robot may still be moving"), and has a color, a shape and a sound of its own (judgment).

**3. Three stopping actions, because on a walking robot cutting power is a hazard and standing still
is not rest.** A servo without holding force turns freely, so the body drops and the arm falls with
the camera; servos warm while the robot only stands and let go by themselves at 85 C (70 C at the
end of the arm) (the maker's document, confirmed; never seen on this robot). Spot's tablet app has
two steps: the first STOP suspends motion, the button then reads CUT POWER (confirmed). Limit:
Spot's browser console has a single STOP that takes power from the motors, and none of the
products looked at shows three stop controls. Three is our design and must be tested with strangers. The one
action that drops the robot sits apart from the others and asks for confirmation, as the stack
design requires. Its name says what it does: "Turn off motors".

**4. The robot, not the page, stops on silence. A returning link starts nothing. Commands sent while
stopped are thrown away.** The wireless control standard IEC 62745, as quoted by the industry guide,
says the time without a valid signal "should not exceed 0,5 s"; ROS examples use the same 0.5 s
(confirmed). Published figures: a Husarion robot stops after 0.2 s without commands; Transitive
stops sending above 500 ms of lag; Viam stops what a vanished client was driving after about 2 s;
Spot sits and powers off after 9 s (all confirmed). Chrome checks the timers of a hidden page once a
second (confirmed; no Apple source for Safari was found), so a page cannot be trusted to send its
own stop. The Clearpath Jackal manual shows the trap: commands that keep arriving move the robot the
moment a stop is released (confirmed). Limit: Spot keeps running an autonomous mission through a
lost link for its supervision time, so "every serious product stops" is too strong.

**5. One computer or program moves the robot at a time, and it is named wherever it is not this one.
Every signed-in page can stop.** EU machinery law: with several control positions "the use of one of
them precludes the use of the others, except for stop controls and emergency stops" (confirmed).
Spot's lease has one owner, goes stale on silence, and a forced take "should only be used expressly
by a human who is aware of what they're taking control from" (confirmed). Orbit prints "bd is
driving" in its bar (screenshot seen). InOrbit's lock, DJI's two-pilot mode and Cockpit's check for
a second sender are worked-out forms, and Moonraker makes every client declare its kind, "agent"
among them (all confirmed). The open source robot consoles have none. No product shows an AI in
control and no guidance on it was found; that part is ours. Two pages of one owner, or a page and a
program, would otherwise mix commands on the same legs.

**6. The owner does not manage control; the page does. Pressing a drive control never takes it.**
InOrbit: "Teleoperation is disabled by default, to avoid accidental clicks" (confirmed). DJI: a
controller that reconnects gets nothing back (confirmed). The industry guide: "Only a deliberate and
conscious action shall allow mobile devices to control machinery." With one owner, taking control
from nothing would be a ceremony before every use. So the deliberate act is "Stand up",
"Keep standing" or "Clear stop", and control comes with it. Only when something else has control is
there a "Take control", one click: the robot comes to rest before control moves, so the click can only
make it safer. The page shows the one action that works now, never a list of what must come first
(judgment).

**7. Never confirm stopping. Confirm only what does harm.**
QGroundControl makes critical actions press-and-hold (current guide), and DJI's takeoff button works
that way. "Do not use confirmation dialogs for routine actions" (Nielsen 2018, confirmed). So
standing up and lying down are one button that shows the posture, and one press on it is enough (the owner's decision of 2027-01-02,
before it was a switch to slide). The one hold that is left starts "Check servos", and the one dialog is for turning off the motors. Clearing
a stop is a plain click, as on Spot's tablet: the standard for machine controls IEC 60204-1, as quoted
by a maker of controllers, asks only that a reset "shall not restart the machinery but only permit
restarting". The UK safety regulator's definitions of a bounded step and of slow motion while a
button is held are the pattern for joint nudging (confirmed). A stop made at the robot is cleared at
the robot, because somebody may have a hand under it (judgment).

**8. Two kinds of pressed control. Moving while pressed is the default way to command motion, and a
short press is one step on every motion control. Nobody is shut out by a hold.** In the only user study
found (Stretch web interface, 23 people), both groups preferred hold-to-move, nobody with a motor
impairment chose steps, one participant could not press and hold at all, and "no single interface
configuration" suited everyone (confirmed). Against it, from the same paper: "most errors occurred
when users selected either press-release or click-click as their preferred mode", and the study used
a mouse on a desktop, as this page does. Keep the
default only if tests show no more errors than steps. BlueOS, Valetudo and Cockpit
show how to build it: send repeatedly while pressed, send zero on release, keep only the newest
command, stop when the page is hidden (confirmed in their source). The second kind, the button of the posture
and "Hold to start" of Check servos, starts something that then runs by itself. The two kinds never share a look. A screen reader, a switch and a keyboard produce presses
without length, and the explanation of the accessibility rule on keyboards names a key that "must be
held down for an extended period" as not allowed (part read). So a plain click on a hold control opens a dialog with "Cancel".
Stored positions of the arm, the gripper and "Level" go to their end by themselves after one press: they have an end that
is known and drawn before, they are slow, and a second click, Esc, Space and everything that ends a hold ends them. Moving
only while pressed was tried first there, and a click that did nothing was taken for a broken button (one owner).

**9. Object-first is the skeleton, chosen for engineering reasons more than for user evidence, and
only things a user meets are objects.** The one experiment on object-first against action-first
order (64 people new to computers, 1995, abstract only) rejected the general claim; Microsoft's
controlled test with 88 novices found no difference (confirmed). What is supported is narrower: when
the object is chosen first, the interface can offer only the actions that fit it (Nielsen 1993).
Working examples: Home Assistant's tiles and detail sheets, Viam's card per part, BlueOS's vehicle
page, Valetudo's map (confirmed). The engineering reason: one registry of object kinds can drive the
pages, the programming interface, the assistant's tools and the documentation. The safety program,
what is in control, and a single movement are not objects a user meets; they live in the bar, on
Robot details and in one log.

**10. Add composed screens for work that needs several objects at once, and guided procedures for
rare work with a fixed order.** In a paper walk-through of ten everyday tasks, seven changed the
first object map, and stopping and driving failed as object actions. The inventor of the strictest
object-first method writes that a hand-made interface is needed for "safety-critical user interfaces
... highly graphical or spatial applications" (confirmed). One combined display against separate
video and map panels: 15% faster with 87% fewer collisions in simulation, 51% faster with 93% fewer
on a real robot (Nielsen, Goodrich and Ricks 2007, confirmed). The finding that operators stare at
the video and miss the rest rests on abstracts only.

**11. Every state is a word plus a shape. Color comes last. Red is for Stop, for Warnings and for
the action that drops the robot. Amber and red are fills, never colors of text.** WCAG 1.4.1; the
aviation alerting rule 14 CFR 25.1322 gives three levels and their colors (read in full); about one
man in twelve has a color vision deficiency; a 2026 study found pale colors need about 60% more
difference to be told apart in bright surroundings (confirmed). By the WCAG formula, a common amber
as text on white has a contrast of 1.65 to 1 against the 4.5 to 1 required, black text on the same
amber 12.7 to 1, white on a dark red 6.6 to 1, white on pure red 4.0 to 1 (computed for the colors
FFBF00 and B71C1C; the visual design must list its own).

**12. Few alarms, few sounds, each asking for an action. One cause, one alarm. A fault never
vanishes on a timer.** 88.8% of 12,671 checked hospital heart rhythm alarms were false (confirmed).
The W3C alert pattern says to avoid alerts that disappear by themselves. So a fault stands in the
banner as long as it lasts; a note that goes away by itself only answers the user's own act. Sounds
are kept for the six things in section 7.4.

**13. A value that is not fresh must not look like a reading.** ROS diagnostics have a level for old
data, STALE (confirmed). QGroundControl dims video after 2 s under "VIDEO FROZEN" (confirmed). Home
Assistant has the states "unavailable" and "unknown". The stack sets the marks at 3 and 10 periods.
An old value is the one that most needs reading, so it keeps full contrast and gets its age in
words, a clock mark and a dashed underline (judgment). Only when the connection is lost, and one
banner says so, is the whole page dimmed.

**14. A value explains itself when clicked. A button that would do nothing is not there; a control
with a fixed place is dimmed and says why.** The owner wants nothing hidden: what a value means,
what it uses and how old it is are one click away. A tooltip that needs a hovering pointer is out of
reach for some people, so the explanation is a pop-over, built once. "Disabled
buttons have poor contrast and can confuse some users, so avoid them if possible" (GOV.UK Design
System). Home Assistant keeps a blocked feature visible with its reason (confirmed); that is right
for a control that people look for in its place, such as a key of the walk on Home. Screen reader users "are
far less likely to discover disabled elements that are not focusable" (W3C keyboard guide, part
read), so such a control stays in the keyboard order and carries its reason as its description.

**15. Stop and the motion controls are large, with dead space between them, and zoom breaks
nothing.** WCAG's 24 pixels is a floor for every target; Stop is at least 64 and a motion control at
least 56. WCAG 1.4.10 asks that a page work at a width of 320 pixels, which is a window of 1280
zoomed to 400%. So the columns follow each other when the page is zoomed, although no small screen is
supported (judgment).

**16. One word has one meaning on every screen, in the programming interface, in the assistant's
tools and in the documentation.** Section 11.8 lists the words and the one thing each means.

**17. One password, set by the owner and kept on the robot. No shipped password, no cloud, no
accounts, and the browser never gets a raw ROS bridge.** Pi-hole works with one password and no
user, and Moonraker, the service behind Mainsail and Fluidd, works without users (documentation
read). Home Assistant and OctoPrint let the first visitor create the owner; Frigate and Pi-hole
print a random password where only the owner can read it (confirmed). TurtleBot 4 ships the same
passwords on every unit (confirmed). ETSI EN 303 645 requires passwords unique per device or set by
the user (confirmed). The common ROS browser bridge has no login, and the Foxglove bridge by default
listens on all addresses with publishing switched on (confirmed).

**18. The page draws what the robot says it has, and the robot says what can be done now.** Valetudo
draws only the capabilities the vacuum reports; Viam generates a card per part from configuration,
and its test panel shows a configured sensor's readings as "a table of named values" (extract read);
Home Assistant has a default sheet for kinds without a design of their own; Zigbee2MQTT generates
its settings screens from one schema that carries description, default and "requires restart"
(confirmed). The stack requirements ask for zero changed files in the web interface when the board
or the robot changes.

**19. Keep the interface thin and its parts slow to break.** Of 17 interfaces served by a device,
every one that uses a large styled component kit is one to three major versions behind, and three
close relatives are still on a framework that reached end of life in 2023 (nine package files read
again and confirmed).

**20. Test in all four browsers from the start, with the people the design must not shut out.** The
WebKit build used for automated tests is not Safari (confirmed). When the UK government tested 10
automatic accessibility tools on a page with 143 planted barriers, the best found 37 to 41% and 29%
were found by none (part read). So a screen reader, a switch, a keyboard alone, large text and
sunlight are tests by name.

## 5. Where the evidence disagreed, and what this design chose

| # | Question | Positions | Chosen here, and why |
|---|---|---|---|
| 1 | Plain HTTP or HTTPS | HTTPS by default; or plain HTTP as the base, because it is the only thing shown to work. The stack: no readable password on the network | HTTPS only, from a certificate the robot makes and the owner installs once per computer. To be tried: a secure WebSocket under such a certificate in each of the four browsers |
| 2 | Does a game controller need HTTPS | Yes; or no, the rule was dropped in 2024 | Not a reason for anything |
| 3 | Video in Safari | An endless MJPEG stream; or single pictures. The stream leaks a connection each time a camera is closed | Single JPEG pictures that the page asks for, as the stack design does |
| 4 | How many stopping actions, and their names | Two; or three, with different names | Three, named as in the stack |
| 5 | Silence before the robot stops | 0.3 s; or 0.5 s | 0.5 s, the stack's |
| 6 | What Spot does on a lost link | Sits after 3 s, motors off after 8 s (a 2019 guide); or halts, then sits and powers off after 9 s (current) | The current figure. Our 60 s is longer: the owner found 10 s too short, 2026-12-31 |
| 7 | One control right or two | One for walking and one for arm and gripper; or one | One, held whole |
| 8 | A lock switch on motion controls besides control itself | Both | No lock switch. Control comes with standing up (principle 6) |
| 9 | A "click to start, click to stop" mode | Offer it for people who cannot hold; or never offer it | Not offered for walking or for any motion without an end of its own. Steps, a bounded run of steps, and one click for the stored positions and the gripper serve a person who cannot hold. Reasons: in the Stretch interface a click-to-start command overrode the robot's contact protection, and most errors in the study came in the continuous modes |
| 10 | Limit the speed when the link is weak | Yes, from 150 to 200 ms; but the 170 ms figure is from a simulated car, and at a walking speed of 48 mm/s, 200 ms is 10 mm of travel | Show the delay when it is not normal. No speed limit from delay. Moving while pressed ends only when nothing came for 0.5 s, or when answers usually take longer, because the robot discards commands of that age anyway |
| 11 | Is an on-screen stick a poor input | The worst of four in one phone game study from 2013 with 12 players | Unproven. Buttons, keys and dragging on the lidar picture are all offered |
| 12 | Click a goal and let the robot walk there | Common in other products; but the numbers cited are for steering along a drawn arc, which needs no planner | Dragging to steer now. Click-to-go waits until obstacle avoidance exists |
| 13 | Arm: goals or joints first | Pick a goal in the picture (6.2 against 3.1 to 3.7 objects grasped); or named poses, then joints | Named positions, the hand (out, in, up, down) and single joints. Goal picking needs a motion planner |
| 14 | Component library | React Aria Components (unstyled); or Mantine | Neither: written here (section 14) |
| 15 | Where a setting lives | On its object; or on a settings page | Both: the value lives on its object, and a settings index lists every setting and opens it in place |
| 16 | Light or dark | Apple: no switch inside the app. QGroundControl and a usability study: let people choose | Follow the system; offer Auto, Light and Dark; one "More contrast" look that the system setting switches on and that a person in the sun can switch on by hand in Settings, This computer |
| 17 | Does the lidar cover the rear | It is blind behind, 120 to 240 degrees | The blind sector is drawn as "Blind spot", and walking backward is by steps or slow only |
| 18 | May a page turn off the motors at any time | One view: yes, for a caught finger. Another: only after Stop | Only after Stop, which is always one press away. On an edge the robot refuses it, because it would fall |
| 19 | The Esc key | Esc as Stop (safety practice; Spot's keyboard example); or Esc closes what is open (the W3C dialog pattern: "Closes the dialog"). NVDA uses Esc to change its mode | Motion and control decide. While the robot moves, or anybody but this page is in control, Esc is Stop: a program may pause and go on at any moment. At rest it closes what is open; with nothing open it is Stop on the page in control. Stop is also the first stop of the Tab order |
| 20 | A page that is hidden | Keep control while the tab is in the background, for long sessions; or give it up, as Spot does for a backgrounded app and BlueOS and Cockpit do out of focus | A hidden page lets go of every motion control and gives up control. The cost to long sessions is taken away in other ways (section 12.8) |
| 21 | Where a chart's data comes from | Kept in the browser; or read from the robot | From the recorder's ring on the robot first, then live, so the rise that caused a fault is on the chart when it is opened |
| 22 | Deleted recordings | A trash kept 30 days; or none, because deleting must free space | No trash. "Deleted" with "Undo" stays until the next action or until the page is left; then the space is free |

## 6. The object map

All of section 6 is judgment.

### 6.1 Plain names

Things with a page of their own:

| Name shown on this robot | Generic kind in the registry | Note |
|---|---|---|
| Home | robot | the whole machine; its rules, software and check are under Settings |
| Legs | legged base | the six legs as the unit that carries the robot; on a wheeled robot the same kind is shown as "Wheels" |
| Leg: Left front, Left middle, Left rear, Right front, Right middle, Right rear | joint group | named by where it sits |
| Arm | manipulator | the six-servo arm on top |
| Gripper | gripper | one of the six servos of the arm, with its own facts on the screen Robot |
| Servo 7 (left front knee) | joint servo | always the number and the joint name together |
| Camera | camera | |
| Lidar | range scanner | |
| Tilt sensor | inertial sensor | "IMU" appears in Developer details |
| Battery | power source | |
| Computer | computer | the board; "Jetson Nano" is an attribute of it |
| Network | network | |
| Program | program | one of the robot's own programs, or one that connects with an application key; step 2 |
| Microphone | microphone | only if fitted; later |

Stored things, each with a row in a list and a short sheet: Picture, Recording, Fault, and Log
entry (one movement, one change of control, one stop, one event).

Not objects, though the interface speaks of them:

| Thing | Where it lives |
|---|---|
| The safety program | Settings, Safety |
| Who is in control | the bar, and the card with "Take control", only when it is not this computer |
| A movement | a line in the log. It cannot be repeated from there |
| Password, application keys, assistant | Settings, Security |
| Buzzer, light, display | rows of Settings, Robot |

Leg and joint names are examples; the real ones come from the robot's description (section 15).

Words that never appear as a title, a label or a state: topic, node, parameter, frame, torque,
idle, ready, standby, arm, disarm, lease, emergency stop, E-stop, kill. Topic and program names
are shown in the "Developer details" section of the object that owns them.

### 6.2 Objects, states and main actions

A hardware part shows a mark only when something is wrong: **Caution**, **Warning** or **No data**.
Caution and Warning are the level of the part's worst active fault. A part that is well shows its
value and no mark.

| Object | How many here | Own states | Main actions |
|---|---|---|---|
| Robot | 1 | the state in the bar, section 11.2 | Stand up, Lie down, Walk, Take control, Restart programs, Shut down |
| Legs | 1 | Motors off, Standing, Walking | Stand up, Lie down, Set body height, Tilt the body, Level, Change walking style. Walking itself is on Home only |
| Leg | 6 | Motors off | Turn off motors, this leg only (while stopped) |
| Arm | 1 | Motors off, a named pose, Moving | Go to a pose, Move a joint; Turn off motors, the arm only (while stopped) |
| Gripper | 1 | Open, Closed, Holding something, Moving | Open, Close, Set opening |
| Servo | 24 | Motor off | arm and gripper only: Move by a step within limits; all of them: Check servos (guided by the robot itself, in Settings) |
| Camera | 1 | Live, Paused, No video | Take photo, Record video, Stop recording, Restart camera |
| Lidar | 1 | Live, Paused, No data | none |
| Tilt sensor | 1 | none | Calibrate IMU, in Settings, for repairs |
| Battery | 1 | Low, Empty | none; its alarm levels are limits |
| Computer | 1 | Hot, Storage almost full, Updating | Check system, Download logs, Update (guided), Go back |
| Network | 1 | Strong, Weak | Join another Wi-Fi, in Settings |
| Program | several | Running, Restarting, Not running | read-only at first; Restart for one sensor's program |
| Picture | many | -- | View, Download, Rename, Delete |
| Recording | many | Recording, Saved, Failed | Start recording, Save last 10 minutes, End recording, Add marker, Download, Rename, Delete |
| Fault | many | Active, Ended | View the part, View data |
| Log entry | many | for a movement: Finished, Canceled, Refused, Failed | none |

Stop is not in this table. It is on the bar, not on objects, and always means the whole robot.

### 6.3 Attributes, most important first

The first attribute is what a row shows. Every attribute carries an explanation: what it is, what
data it uses, how it is calculated, and how old it is.

| Object | Attributes |
|---|---|
| Robot | state; battery; connection; active faults; who is in control; the last stop with its source and reason; recording; name; address; model; software version; time since start |
| Legs | temperature of the warmest servo; standing or lying; body height; speed now and speed limit; walking style |
| Leg | place on the body; temperature of its warmest servo; foot position |
| Arm | pose or joint angles; its warmest servo; what the gripper holds |
| Gripper | opening in percent and millimeters; its limit |
| Servo | number; joint; temperature, its limit and its age; voltage; position, labeled commanded or measured; joint limits; motor on or off |
| Camera | frames per second, measured; live picture; which pictures it offers; age of the last picture; where it points |
| Lidar | nearest object, distance and direction; turns per second, measured; what it cannot see |
| Tilt sensor | tilt forward and sideways; heading; turn rate |
| Battery | voltage as the safety program judges it (over 10 s); the two levels it is judged against; charge in percent, about; charger plugged in or not |
| Computer | temperature; processor load; memory; free storage, also as hours of recording; board model |
| Network | signal; network name; address |
| Program | state; since when; restarts today; memory; what it holds or serves; last lines of its log |
| Picture | time; camera; picture kind; size; its source, if not the page |
| Video | time; length; size; while it is recorded: its length so far, and whether the camera is gone |
| Recording | name; start and duration; why it was kept, if the robot kept it; what it holds, by stream; size; markers |
| Fault | level; what; which part; since when; what the robot did; what to do; how often today |
| Log entry | time; what; its source, if not the page; result and reason |

Three attributes need care on this robot: joint positions are reported as commanded as well as
measured, so the label must say which; "motors off" must never be reached by an unlabeled control;
the camera's pictures are known to stop arriving after some minutes, so a stalled picture must
show at once.

### 6.4 Relationships

- The robot has legs, an arm, sensors, a battery, a computer, a network and programs.
- Legs has six legs; a leg has three servos. The arm has five joint servos and carries the
  gripper (one servo) and the camera. 18 and 6 servos make 24.
- The camera is mounted on the arm: moving the arm changes what the camera sees. Home has the picture and
  the arm's controls.
- A movement is commanded by the one in control, is checked by the safety program, and moves one
  or more of legs, arm and gripper.
- In control is one computer, one program, or the assistant; or nothing.
- A fault is about exactly one part, or about the robot as a whole; it may have ended one
  movement, and it links to the stretch of recording the robot set aside for it.
- A picture is taken by one camera. A recording holds one or more streams and is stored on the
  computer.
- State rolls upward, taking the worst: servo to leg to legs to robot. The explanation on the
  higher object names the lower one that caused it.
- Every relationship is a link in both directions.

### 6.5 What may do what

There is one owner and one password. Every signed-in page can do everything in the first column.

| Act | Page, signed in | Program, with its application key | Assistant, with its own key |
|---|---|---|---|
| See everything; take a picture, record a video | yes | yes | read the state, take a picture, record a video, read distances |
| Stop | yes | yes | yes |
| Take control when it is free | yes, as part of "Stand up", "Lie down", "Keep standing" and "Clear stop" | yes | only while the owner allows it |
| Take control from another | yes, one click; the robot stands still first | no | no |
| Stand up, walk | while in control | while in control | while in control; a walk lasts at most 10 s a call |
| Arm, gripper, body height and tilt | while in control | while in control | no |
| Lie down | while in control, when nothing is in control, and after a Stop | while in control | while in control |
| Shut down | yes, unless stopped or somebody else is in control | the same | while the owner allows it to move |
| Clear stop; turn off motors | yes | no | no |
| Allow the assistant | yes | no | no |
| Recordings, pictures and videos on the robot | yes | keep and download | keep only |
| Password, application keys, updates, system check, check of the servos, calibrating the IMU; settings in step 2 | yes, all but limits | no | no |

Pictures, recordings and clearing a stop need no control; only motion does.

### 6.6 What is the same for every object

Four views, designed once per kind and used everywhere:

- **Row**: name, one value, and a mark if something is wrong. Used in lists.
- **Tile**: the live view of an object at a small size, used where one object is shown beside
  another: the panels of Home.
- **Page**: the object's own page. Sections in this order, each shown only when it holds
  something:
  1. **Now**: the live view and the main values.
  2. **Actions**: the actions that work now, each a button labeled with a verb. One large main
     control, secondary controls below it.
  3. **Parts and related objects**, as rows or tiles.
  4. **Settings** of this object.
  5. **Log**: the lines of the one log that concern it.
  6. **Developer details**: names of data streams and programs, message types, measured rates.
- **Sheet**: the short page of a stored thing (a picture, a recording, a fault, a log entry).

Rules that hold on every screen:

- **A value explains itself; a name opens.** A click on a value, or Enter with the keyboard,
  shows its explanation: what it is, its limits, how old it is, and a button such as "Open
  Battery". A click on a name, or on the chevron at the end of a row, opens the page. Each is at
  least 24 pixels high and wide.
- **Choosing lights up.** Pointing at or focusing a part in a list marks it on the robot
  with a thick outline, and the reverse.
- **An action that cannot be used is not shown.** If the owner would look for it, one sentence says
  why it is missing. A control with a fixed place (an arrow, a mode) stays, is dimmed at readable
  contrast, stays in the keyboard order with its reason as its description, and shows a short note
  when clicked: "Shoulder is at its limit, 95 deg". Every kind of button can do this: a plain one, one
  that is held, a link, a switch and a choice.
- **The whole row of a switch turns it**, its name too.
- **What is compared stands in a table**: one frame, rows of one kind, the unit in the head in brackets, numbers and their
  heads at the right. Facts about one thing are labels with one value each. A missing value is a dash. A result is a sign
  and a word, so it reads the same without color.
- **What is dangerous has a red outline and stands at the far end of its row**, 24 or more from what is pressed every day:
  "Turn off motors...", "Delete...", "Shut down...".
- **Ending a run of steps is "Cancel"**, never "Stop". After Cancel the robot stands still and
  nothing has to be cleared.
- One kind has one design; the name of an object is the same word in the pages, the programming
  interface, the assistant's tools and the documentation.

## 7. What is always visible

### 7.1 The bar

One bar of 48 pixels, on every screen. It never scrolls away, and no dialog or sheet covers it.

| Item | Shown | Text | A click opens |
|---|---|---|---|
| Menu | always | "Menu" | the list of the screens, section 8 |
| State | always | a dot, filled while the motors are on, and the word: "Standing"; section 11.2 | its explanation |
| Who is in control, or the robot's name | always, where there is room | "Laptop in control"; while it is this computer or nobody, "robot-7f3a" | the same |
| Video | only while one is recorded | red dot and "2:14" | its explanation, with "Stop recording" |
| Faults | only when one is active | shape of the worst level, and the count | Logs, Faults |
| Warmest servo | while no fault is active | "Servo", the square of its color and "54 C" | its name and its limits |
| Signal | always | bars, none to four; in amber while it hampers driving | its strength, the latency, the network, and which of the two limits it |
| Battery | always | meter and "43%"; volts while no percentage is known | its explanation, with the volts |
| Stop | always | "STOP" | nothing; it acts |

Rules:

- **The warmest servo is the one nearest to its own limit**, not the one with the highest number: 54 C is more for the
  elbow, which rests at 55 C, than 60 C for a knee. With a fault active, the count stands in its place.
- **Signal is the worse of the strength of the Wi-Fi and of the latency** (section 11.5). The explanation says which.
- While the connection is lost no old reading stands in the bar: "-", and "Last contact 12 s ago" beside the state.
  The explanation gives the last reading and its age. An explanation or the menu ends above the second STOP of an upright phone.
- Every item is its own target. When the bar is too short, the names of the items go first, then the robot's name. Stop
  and the state word never shorten.

### 7.2 Stop

- **Top right, on every screen, in every state.** 112 by 48 pixels; 84 by 48 in a window under 480 wide. What stands
  within 16 pixels of it only tells something and never acts on the robot: an item of the bar, "Details", "Close". Solid red, white letters, one line: "STOP". The label, color and size never change; only
  a short pressed look answers the press. Not a red mushroom on yellow, which is the sign of a real
  emergency stop.
- **Every press sends Stop**, also while the robot is stopped, while the page is offline and while
  an earlier press is unconfirmed. Sending it twice is harmless.
- It acts on press, not on release, whatever other fingers do meanwhile: hold a control, rest or scroll. Moving the mouse from an arrow to Stop lets go of the arrow, so
  the walk has ended before the press; Esc is the shorter way. A press makes the page stop sending
  every motion command and the message that holds control at
  once, so that the robot's silence rule is a second road to the same stop.
- **What came of it** stands in the bar and in the banner (section 11.3), never on the button.
- Each press goes out twice at the same time: on the live connection and as a request of its own. The
  second to arrive changes nothing.
- **An unconfirmed Stop is sent again until the robot confirms it**, also after a reconnect. If the
  page is being hidden meanwhile, it sends it once more by a request that the browser completes
  after the page is gone.
- The page is a fixed frame whose inside scrolls; the document itself never scrolls. So the bar and
  Stop cannot leave the window, also at 400% zoom.
- Keyboard: Stop is the first stop of the Tab order on every screen, and a "Skip to content" link
  follows it. Esc and Space send Stop whenever the robot moves, whoever moves it, for a second after, and as long as the page does not
  know. They also do so whenever somebody else is in control (a program, the assistant, another computer), even while the robot pauses and
  while something is open: it may go on at any moment, and a Stop key must never seem to work and do nothing. At rest,
  with this page or nobody in control, Esc closes a pop-over or dialog
  that is open; with nothing open it sends Stop on the page in control, and on any page while a
  Stop is unconfirmed or the connection is lost. The tooltip reads "Stop (Esc)". Then Space
  does nothing.
- Stop is not shown before sign-in.

### 7.3 The banner

Under the bar there is room for one line, from edge to edge. **There is none while there is nothing to act on**, so
that people do not learn to ignore the place. It shows one thing, the highest of this order:

1. A Stop that is being sent, or that the robot has not confirmed.
2. Connection lost.
3. Stopped, or cooling down.
4. The assistant's request. It says as well in how many seconds the robot lies down.
5. "Lying down in 7 s", with "Keep standing".
6. An active Warning, then an active Caution. A count ("+1") stands for the others.

- Left is the one action that works now ("Clear stop", "Keep standing", "Retry", also while a STOP is unconfirmed: it is then sent again), then sign, text and time. At the right
  end "Details" opens what else there is to say and to do, under the line.
- A click on the text of a fault opens it under Logs.
- The details open by themselves when the robot stopped itself: somebody has to do something then. After STOP on this
  page they stay closed: whoever pressed it knows why.
- **While the robot is stopped "Clear stop" is on the line, on every screen**, after going to another screen and after
  a reload too. It stands at the left end, away from STOP, and is dimmed for the first second, so a hurried second
  press clears nothing. Where the stop cannot be cleared yet it stays dimmed, and a press says what to do first.
- While the robot stands up or lies down, only a Warning has a banner. Overheated or with an empty
  battery the robot lies down by itself, and the reason stays in sight. If it is stopped on the way,
  the reason and "Let the robot lie down." stand in the banner of the stop.
- On Home the controls stay at the bottom, so a banner makes the picture smaller and never moves
  a control. On other screens it pushes the content down.
- A fault never disappears on a timer. A **short note** (three seconds, at the bottom) is used only
  to answer the user's own act: "Stop cleared", "Reconnected", or the reason of a dimmed control.
  A stop ends it.

### 7.4 Announcements and sound

- Two regions for screen readers. An interrupting one for four things only: the outcome of a
  Stop with its reason, a lost connection, control lost while driving, a Warning. A polite one for
  other changes, a Caution among them. Each fault is said once.
  Routine numbers are not announced.
- Sounds in the page: Stop confirmed; Stop not confirmed, repeating until the robot answers;
  connection lost; control taken away while a motion control was pressed; a Caution; a Warning.
  Each plays once, except the second, which is clearly unlike the first.
- The first click or key of any kind, "Sign in" included, switches sound on. It is opened while the page loads:
  Firefox stands still for that long, and no press may wait for it. In a browser that cannot open it the page works
  without sound, and the switch stays off. Settings, This device,
  has a "Sound" switch; it silences nothing else. The chimes of the robot itself are under Settings, Robot.

## 8. Navigation

- **Home is the robot**, as it sees and as it stands. From a part, its related objects are one click away as rows.
- **Fixed entries**, in this order: Home, Robot, Media, Sensors, Logs, Settings. What the
  robot does not have has no entry. Camera and lidar have none: picture and map are on Home. Computer is a section of Sensors (9.16).
- **"Menu" opens the list.** On a window of 1000 pixels or more it stands as a column at the left, except on Home, which
  needs the whole width; "Menu" hides and shows it, and the browser remembers that. Everywhere else it lies over the
  screen, under the bar and the line, and goes away with a choice, a click beside it, Esc, or "Menu" again. STOP and "Clear stop" stay free. In a low window it has two columns, so that all entries are in sight.
- **"Shut down..." is the last entry**, apart from the others by a gap and a line, with a sign of its own, because it leads to no screen. It asks once; the same button is under Settings, System.
- An entry has the sign of a fault of its part, Home that of camera and lidar; Logs has the count of active faults; Settings says "Update available".
- **Every object has its own address**, such as `/robot/lf_lower` or `/logs/faults`, so the browser's
  back button works, a page can be bookmarked, and a fault can link to its part. Choosing one servo after
  the other, or one picture after the other in Media, is no step: Back leaves the screen. Back also closes an open pop-over and lets go of
  what is pressed.
- **An address of an earlier version leads to the screen that took its place**: `/drive`, `/camera`, `/lidar`, `/servos`, `/legs`, `/arm`, `/faults`, `/log` and what
  was under them. `page/src/ui/screens.ts` has the list.
- **An address that names nothing says so**, "Page not found" or "Servo not found", with a button to Home. It never shows another screen instead.
- **Nothing the page links to takes the user off the page.** Help and the guide open in a sheet
  inside the page; downloads start without leaving it. Leaving the page costs control (section
  12.8).
- **Guided procedures** (update) start from the
  object they change and show all their steps at once. The button of a later step is dimmed until
  the earlier one is done.
- **Changing screens never moves the robot and never gives or takes control.** Leaving Home while
  an arrow is pressed counts as letting go.
- **Every screen has its own browser title**, such as "Sounds - robot-7f3a - Hexodus", and one main heading. Where the screen
  shows none, because the navigation names it, the heading is only read out.
- **Landmarks and headings** mark the bar, the navigation and the content. 

## 9. The main screens

This section gives the rules for each screen and a text sketch of most, which says what is on the
screen and where, not how it looks. All of section 9 is judgment.

How to read a sketch: `[Label]` is a button. `{Label}` moves the robot only while it is pressed and
looks like the dark buttons on Home. `(o)` is the chosen one of a set. `>` opens that object. The bar,
the banner and the navigation are left out. A sketch shows the main pane first and the side pane
after it, or both side by side. "Step 2" marks a screen that comes after the stack's first release
(section 3.3).

### 9.0 The frame every screen shares

From top to bottom: the bar with Stop at its right end; the line, when there is one; below them the
menu at the left, where it stands beside the screen, and the screen's own content, which scrolls, in two columns or panes.

### 9.1 Home

Purpose: the one screen for driving: what the camera sees, and every control for walking, body, arm and gripper. The camera
picture lies behind everything and is never cropped. Over it lie two panels in the top corners, the map and the robot, and the
controls at the bottom. Nothing scrolls. `page/src/screens/home.tsx` builds it, `page/src/ui/deck.ts` chooses the layout.

| Layout | When | What |
|---|---|---|
| Over the picture | computers, tablets | joysticks, or the keys of walking, in the bottom corners, and the row between them |
| Phone held sideways | wider than tall, up to 500 high | the same, packed closer; while a panel is open the map and the robot wait, and the picture moves up so that its middle stays free: half of it on a phone 390 high, a third on the smallest |
| Upright | taller than wide | the picture, under it the row, the arm's joysticks, a second STOP over the whole width, the robot's joysticks |

While the robot can be driven, nothing lies over the middle of the picture.

**The panels.** Each can be closed, resized and moved to the other top corner; the computer keeps how they were left. Closed, a small
button stays in its corner; that of the map keeps the distance of the nearest thing.

- The title is a little lighter than the panel, as a thing to take hold of: dragged, it moves the panel, which never leaves the picture on the way, so it never lies over STOP. The lower inner corner resizes to any size
  between a smallest, 120 x 88 under a finger, and the room there is. Its stripes are 12 wide; what takes a finger is 44, a mouse 24. A cross closes. No other button stands there but the way to the screen Robot.
- Title and corner are reached with Tab and take the arrow keys, which drive nothing meanwhile; a screen reader calls them "Position of the map" and "Size of the map". Of two in one corner the one that was resized last gets its height, and the other what is left.
- When the other corner is taken and has no room for two, the panels change places, and the one that was moved stays in sight.
- On a phone both start closed, and upright one shows at a time. While a group is open on a phone held sideways they wait.
- A panel never shares a pixel with a joystick or its name, and ends 8 above whatever takes a touch.
- Without a connection both are dimmed, and their titles say how old they are. The last camera picture stays too, dark, with "Video paused. Last frame 3 s ago."

**The picture.** A stalled one never passes for a live one, and neither does a stalled lidar scan. There is no button that pauses it: a
photo gives a still to study. "Take photo" keeps the photo on the robot and says "Photo saved"; it is the first one in Media. "Record
video" begins at once and becomes "Stop recording"; the robot ends a video after 30 minutes at most. The depth picture is for
programs (`docs/reference/sensors.md`); no screen shows it.

**The map** has no text under it. A ring marks the nearest thing, with a line from the robot and its distance on a plate. It is never
the robot itself, nor the floor that a tilted lidar meets, and it stays on one thing until another is clearly nearer. The plate takes
the free place nearest to the ring and is never cut or covered (`nearMark` in `page/src/ui/map.tsx`); an arrow at the edge stands for a thing beyond what
is in view. The map's name says distance and direction to who does not see it. On a map of 200 or wider a drag walks, beginning 12 from where the
finger landed.

**The robot** is the model in three dimensions, as it stands now, every servo in the color of its temperature.

- Every visible part has its true size and place, from the `model.json` of the robot: sheets, boards, camera, lidar, gripper, and each
  servo as a part of its own. A robot without that file is drawn from the boxes, cylinders and spheres of `robot.urdf`.
- It moves by the *measured* angles, and the body leans as the tilt sensor says. A part is striped when a joint between it and the body is only ordered to be there: not measured, or
  not for 1.8 s. When the order is not known either, the part is left out.
- **Its view always fits the whole robot.** A drag beside the handle, with the mouse or one finger, turns it; the wheel and a second finger do
  nothing, so nothing can leave it enlarged. 10 s after the last touch it turns back to its first side by itself, and after a double press at
  once; with reduced motion it does not glide there. It does not turn back while somebody holds it or leads the hand. Turning it never moves the
  robot. While an arm reaches far out the view goes back, and when the robot comes to rest it fits again. The screen Robot, where "Open" in the
  title leads, also enlarges it.
- In a panel of 200 or wider the round handle leads the hand, as on the screen Robot. The view stands still as long as the finger is on the handle, also
  where the hand leaves the picture.
- Why the hand goes no farther lies over the upper edge of the drawing, so the robot keeps its size.
- But for that it never turns by itself. Its program is fetched when the panel is open, and it draws only when something changed. When the browser
  has no WebGL or the file does not arrive, one sentence says so in the panel.

- **The color of a temperature says how near its part is to its own highest temperature**: blue at half of it or
  colder, purple between, red at it. 60 C is cool for a computer that switches off at 102 C, and hot for a servo of the arm
  that bears 65 C. A small square of the color stands before the number, which keeps the ordinary ink; in a table the cell is filled. Lines
  over time and bars have the color too. Color alone never warns: a sign and a word come at the limit that acts. Each kind
  of part has its own scale, with its marks named.

**The next step** stands directly above the row, in the middle, in one short line where that fits, whenever the robot cannot be driven. The places of the joysticks stay
empty then: no button ever appears where a thumb was. Photo, video and the three dots work as long as there is a connection; the signs of body and
arm are dimmed and say why. Where only walking is barred, by a warm servo or a low battery, the joysticks stay, and only what walks is dimmed.

| The robot | The next step |
|---|---|
| lying or standing, this page not in control | "Take control", without a word; standing, the line has "Keep standing" |
| lying, in control | nothing: the first sign of the row stands it up |
| legs or arm out of place | that it first raises and folds its arm and draws in its legs, then stands up |
| stopped | nothing here: the line has "Clear stop" and "Details" |
| in control, but it may not walk | "Left front knee is warm. Walking resumes below 68 C." or "The battery is too low to walk. Charge it." |
| overheated | "The robot lay down to cool. Ready when the left front knee is at 65 C, in about 6 min.", "View servo" |
| another computer, the assistant or a program in control | "Laptop is in control.", "Take control" |
| connection lost, or a STOP that nobody confirms | what the robot does by itself, how to stop it now, "Retry" |
| connection too slow to drive | "Connection too slow to drive. Move closer to the robot or your Wi-Fi router." |
| standing, in control | nothing: the controls |

In a window too short for it, what the line and "Details" have too is left out. What stands nowhere else, such as how to stop a robot that
cannot be reached, never is: on Home that line has no "Details", because the card says it. While the panel of body or arm is open the card waits.

### 9.3 The controls of Home

**The joysticks** are shown first. The large pair moves the robot, the small pair above it the arm. One rule holds for both:
the left one moves ahead and aside or looks around, the right one does one of its two things at a time.

| Joystick | Up, down | Left, right |
|---|---|---|
| Walk | walk ahead, back | step left, right |
| Turn, height | raise, lower the body | turn left, right |
| Camera | the camera tilts up, down (`limb_wrist`) | the arm turns left, right (`limb_yaw`) |
| Shoulder, elbow | the shoulder leans forward, back (`limb_shoulder`) | the elbow folds in, stretches out until it is straight (`limb_elbow`) |

What each does stands in one table, `sticksOf` in `page/src/ui/controls.ts`. Each way of the small pair turns one servo and no other.
The hand as a whole, out and in, up and down, is led by the keys, by the buttons of the panel "Arm and gripper" and by its handle in the drawing.
While a small joystick is pushed straight to one side its name says what it does, such as "Camera up" or "Elbow: fold in".

- The middle is where the thumb lands, and the ring is drawn there. So a touch alone moves nothing, and within 11 pixels
  nothing does: a thumb rolls as it settles. Pushed farther is faster: very slow near
  the middle, the full speed at the rim and beyond it (`curve` in `page/src/ui/stick.tsx`). The chosen speed has no say in it; every walk still begins slowly.
  An amber band round the ring fills from the top with how fast it goes: half at most backward and with the hand near the floor, and empty at an end.
- The two at the right do one of their two things at a time: the way that the knob leaves the middle holds until it is back.
- Led down, the hand keeps its direction until the floor stops it. Turned by one servo, the arm moves the hand no faster than it is led: 0.12 m/s at the rim of a small joystick,
  so the farther the hand is from that servo the slower it turns, and never by more than 60 degrees a second.
- When the video pauses, a pushed small joystick ends, as walking does. Pushed anew meanwhile it gives one small step. The buttons of the arm work on.
- A finger stays with the joystick it began in, wherever it slides. Four fingers move four joysticks at once.
- Where four do not fit, as on a phone held sideways under a line of warning, the small pair gives way; the group "Arm"
  has all its buttons at every size. While a joystick is held nothing is laid out anew.
- While the robot cannot be driven the joysticks are away. One that is still held afterward does nothing until it is pushed anew.

**To take something from the floor**: "Pick up from the floor" (key P), the sign with two bars, makes the camera look at the floor ahead: from the near
edge of what the hand reaches, at the foot of the picture, to half a meter in front of the body. Where the hand must be for that is calculated from the lens and the
place of the camera (`page/src/ui/looking.ts`). Opening the view always leads there, wherever the hand was, and so does a hold that took nothing. The jaws
stay as they are on the way: something may be between them of which the robot does not say that it holds it. They open when the button is held to grab. The whole
picture stands above the row, the panels wait, and the row has one wide button that is held.

- A dotted line shows the edge of what the hand reaches. Until something is pressed there are no bars, and the button asks: "Press on the thing", or
  "Press where it goes". A press on the thing puts two amber bars where the jaws will come down; the round handle turns them. Neither moves the robot. Where the hand cannot come down a ring stands in place of the bars.
- **The held button** (key B) says what it will do: "Hold to grab", "Hold to put down", "Hold to step closer", or why it can do nothing.
  Held, it says "Let go". To grab, the hand goes over the place, straight down, closes, and lifts. To put down, it lifts first, comes
  from above, and opens on the floor, or 1 cm above what it touched before.
- Of a high thing the hand takes the upper part: the middle of the jaws goes no deeper than about its top, because the pads are below that, and the bars of the jaws and the palm
  would press on it, tip it, or stop the arm. Where the jaws close on nothing there, the same hold opens them and goes all the way down. What was taken is put down from the height it was taken at.
- All that the sign and the held button do is slow, whatever speed is chosen: the hand goes at most 4 cm/s, the legs at "Slow". Servos give way under the arm. So the hand
  stands still over the place for a moment, where nothing is touched, and the page measures how far each joint is from its order; it then leads the hand so much farther, and the
  hand itself comes to the height that is meant. The height of the body it takes from what the legs report, for they give way, too. Beside that sag the hand is led straight down at most 2 cm ahead
  of where the servos say it is, so it never presses harder than that on what it meets. That it has met something shows in an arm that comes no nearer to where it is led; a
  servo whose report goes to and fro does not count as coming nearer.
- Opening jaws that are let go of stop, and do not close again; closing ones stop where the robot has them, and do not loosen what they hold.
- Hand and legs stop when it is let go, and with a second finger anywhere, another tab or window, a video that pauses, a lost connection
  and STOP. Held again, it goes on from there.
- It claims only what the servos tell: "Holding", "Nothing taken", "Gripper opened. Check where it lies".
  Where something keeps the jaws open and the robot does not say that it holds, they close once more, and then it says "Look whether it was taken" and keeps them closed. When nothing was
  taken the same hold goes on up to where all of the floor is seen, to press on the thing again. After putting something down there are no bars, and the
  button says "Hold to look down": the hand leans, and points beside what it has just put down.
- Jaws that catch a thing by its corners turn it until it lies flat against them. So the hand lifts only when the jaws have stood still for a moment, and they close on
  whenever the robot no longer says that it holds.
- While something is held, the gripper sign in the row does not open the gripper; the panel of the arm does. The picking-up sign stands between it and
  the held button, so that a slip of the thumb drops nothing.
- A press anywhere on a thing means its middle. The page finds the thing by its color in the picture, and from its foot and the far edge of its top where it stands, how
  high it is and how it is turned (`page/src/ui/thing.ts`), and turns the bars across its narrow side. Of a thing longer than 6 cm it means the part that was pressed. The color counts
  without its brightness, and what is nearer to it than to the color of the floor belongs to the thing, so that sides in the shade do. Where
  the color does not tell the thing from the floor, the press means a place 2 cm high, as it does for the floor.
- The bars are drawn from the angles of the servos and the height of the body, and the bending of the
  lens is left out. What must be measured first at the real robot stands in [later.md](later.md).

**The row** at the bottom stays in every state and is one row at every size. Nothing else stands in the picture there. It has a sign for each
thing, all of one family, with a name for screen readers and a tip on hovering and on keyboard focus:

1. the posture: the robot as it is, lying or standing, and lit while it stands. One press stands it up or lays it down. Meanwhile it turns, and answers no
   press. Its name and tip are "Stand up" or "Lie down". What bars it is said in the short note.
2. with the keys only, the speed: three arrows, as many lit as the step that is chosen. A press goes one step on, after Fast comes Slow. A note names the step.
3. the gripper: open or close it. 4. picking up from the floor, as above; then the held button stands beside it.
5. photo, 6. video. While a video is recorded its sign is a red square that ends it.
7. the body and 8. the arm with the gripper and the stored positions: each opens its panel just above the row, one at a time. It stays open while it is
   used, and its sign, or the cross, closes it. It never lies over STOP or a joystick.
9. the three dots: Joysticks or Keyboard, the length of a video (until stopped, 1, 5 or 30 minutes), the speed as the robot measures it, the keyboard
   shortcuts, Install app as long as the browser offers it, and full screen. This computer keeps the first two. Where the row is too short for all, body and arm stand there, then photo
   and video too. While picking up on a narrow phone posture and speed wait.

Each is 44 under a finger and 36 with a mouse.  **Settings**, **This device** puts the walk
joystick at the right, or hides the arm's.

**The keys.** Each stands on its button. A key and its button are one control, and a key works only on a screen that shows
its button; on another screen it says where the button is. On Home all of them work, with the joysticks in sight too. "?" shows
them in four tables.

| Keys | Do |
|---|---|
| W A S D, Q E | walk ahead, left, back, right; turn left, right |
| R F, the four arrows | raise and lower the body; tilt it |
| Y H, I K, J L | hand up and down, out and in; turn the arm left and right |
| T G, U O | tilt the hand up and down; turn the wrist left and right |
| N M, X | open and close the gripper; level the body |
| P, B | look at the floor to pick up; held: grab, put down or step closer |
| 7 8 9 0 - = | the stored positions, in the order of the robot's description |
| Shift | fast while held |
| Esc, Space | STOP |

- **Moves while pressed**: the dark buttons with a sign. Several act together, the mouse's and the keys'. The page makes one
  wish of all of them and sends it 20 times a second. Each ends with its own release.
- **A short press is one small step**: at least 0.6 s of walking and 0.2 s of anything else, so that it can be seen. Every
  walk begins slowly. "Steps per tap", 1, 3 or 10, makes a click on a walking button a run of steps, with "Step 4 of 10" and
  "Cancel". Any other control ends the run and does its own; the same button pressed again within 0.6 s is a double click
  and changes nothing, later it ends the run. A short press whose mouse slides off the button is one step, never a run.
- **Goes there by itself after one press**, and begins with it, as its key does: the light buttons, for the stored positions, the gripper and "Level". Meanwhile the button
  reads "Cancel", and pressing it again cancels; the second click of a double one does not begin it anew. Pointing at a position draws the arm there, dashed. The way is slow (40 degrees a
  second) and is checked before it begins; where the straight way is barred the arm goes over its raised position. It is
  checked again on the way, and ends short of what has come nearer, such as the floor when the body is lowered.
- **Everything ends** with: STOP, a right click, a key with Ctrl, Cmd or Alt, another window in front, a hidden page, another screen,
  a phone that is turned (not a mere change of the window's height), an explanation or list that opens over the screen, a lost or slow connection, lost control. No release is needed for that, and nothing goes on by itself
  afterward. The next press of a key works at once. While the window has no focus, "Click here to use the keys" stands in the picture.
- **Space is STOP** while the robot moves or has moved within the last second, and whenever somebody else is in control. Else it does nothing. It never presses a
  button; Enter does. A click with the mouse leaves the keyboard on no button, and the page itself
  never puts it on one that moves the robot.
- **Other keyboards**: a letter counts as printed on the button; where the keys give other letters (Cyrillic, Greek), by its
  place. A key is let go by its place, so a changed layout or Shift never leaves it held. The digit block moves nothing.
- **The hand** (Y H I K T G) moves in the plane of the arm; the page finds the angles from the robot's description. It checks
  forearm, camera and gripper with their thickness, the jaws at every opening, against the floor, the body, the lidar and the
  legs, with room for the swing of a walking leg, and says what is in the way:
  "The hand would hit the left front leg". A joint at its limit is named, and the arm stops there. The robot's own limits come after that.
- **The arm never runs ahead**: its target is at most 0.35 s before the angles the robot reports. Else the arm would swing at full
  speed as soon as the feet are down.
- **With the hand close to the floor the robot walks slowly**, whatever speed is chosen, and says so. It does not walk
  while the body leans so strongly that a walk would level it a little and bring the hand to the floor or a leg: "Walking levels the
  body a little. Raise the hand first." The page judges that, because only it keeps the hand off the floor. Backward is always slow, and the camera picture then says "No rear
  view".
- **Dragging**: on the map it walks (length is speed, direction the curve), the round handle beside the gripper leads the hand.
  Letting go drops the rest of the way.
- **The camera picture** says where the camera looks when it is turned more than 15 degrees aside, with an arrow to the way ahead,
  or when the floor 1 m ahead is not in it. A button beside it brings the camera back. In a small window the
  note is one line, so that it covers less than half of the picture.
- It carries the predicted path on the floor and no figures while it is
  healthy. A stalled picture gets a plain dark overlay: "Video paused. Last frame 3 s ago." with "Trying
  again by itself..."; after 10 s "No video" with the reason. There is nothing to click: the page asks
  again every second, and takes a new connection when one stays silent for 3 s (section 12.2). What began with a live picture ends
  when it pauses; then a press on a walking control is one step, however long it lasts.
- **After a stop with something in the gripper**, or while it closed, the banner has a second button: "Clear stop and open
  gripper". N does the same, but not in the first half second: then it was meant for the time before the stop.
- **Until the feet have stood still once** since the page was opened, body and arm do not move and say so: the page does
  not know yet where the floor is.
- **When the robot cannot walk**, the next step says what to do (9.1). The controls never take control by themselves.
- **Speed** (Slow, Normal, Fast) is one button with three steps: a press goes one step on, when the finger is let go on it.
  It is a choice of the moment, not a stored setting, and holds for the keys and their buttons, for walking and for the arm. The joysticks have none. A higher one that is chosen during a walk counts from the next push on,
  so the robot never becomes faster by itself: "Fast from the next push". A lower one counts at once.
- At least 4 pixels of dead space lie between any two controls that move while pressed.
- When the safety program slows or refuses a command, a short note says why, with the limit.

### 9.5 Robot

One screen for all 24. Purpose: which servo is warm, slow or silent, and where it sits. Height and tilt of the body, walking and
the keys of the arm are on Home.

```
-------------------------------------------------------------------------------------------
 Robot    Warmest  Left front knee [] 71 C   Over limit  1
-------------------------------------------------------------------------------------------
 (the robot in three dimensions, every servo | (Temperature) Angle  Voltage  Timeouts
  in the color of its temperature, a round   | Legs, Temperature (C)   Hip  Upper leg  Knee
  handle beside the gripper)                 |  Left front              44      51     ! 71
                                             |  ...
                                             | Arm, Temperature (C)   Base turn ... Gripper
                                             |  Now                     50  45  52  47  54  49
                                             |  Walking stops           70  70  55  55  55  55
 why the arm goes no farther                 | Left front knee   Warm
      [Reset view][Top][Side][+][-][?]       |  Temperature 71 C       Servo number 1
 (the scales; Over first limit, Over max,    |  ...                    ...
  No reading)                                |  (last 10 min)
                                             |       [Turn off this leg's motors...]
```

- **The robot is the model** of 9.1. A servo without a reading is striped. The one under the mouse is outlined; a press chooses it, and
  one that others hide is seen through them. When the screen opens no servo is chosen: none is marked on the robot, so every color is
  seen. Chosen again, on the robot or in a table, it is chosen no more; so does a press beside the robot, and Esc where it is not STOP. The
  address names the chosen one. A servo with a fault has its sign in the table.
- **Nothing lies over the robot but the handle of its hand.** The buttons for the view stand under it. "?" tells what the picture leaves
  out. Under a finger, sideways turns the robot and up and down scrolls the screen.
- **The handle leads the hand.** The arm follows at its own speed by its own reckoning of the joints; a see-through arm shows where it
  goes, and two lines show where the open jaws would come down. Seen from the side the hand moves in an upright plane, from above
  in a level one. Letting go stops it. At a limit, near the
  robot's own body, or while the robot may not be moved, the sentence under the picture says why.
- **The tables show one kind of value at a time**, with its unit once, in the head. Every cell is a button. A temperature fills its cell
  with its color; a servo over a limit has a sign, too. Timeouts are the answers that did not come since the robot was switched on.
- **The facts of the chosen servo** are a label and a value each. Its temperature over the last 10 minutes has both limits as dashed lines.
  The load is not shown: these servos do not tell it.
- **A joint of the arm has two hold buttons** with the words of the robot's description. At its limit a button is dimmed and answers "At its
  limit, 95 deg". The joints of a leg move only by walking.
- "Turn off this leg's motors..." and "Turn off arm motors..." stand at the far end, dimmed until the robot is stopped, and concern that part
  only: a caught part comes free without dropping the whole robot.
- A joint that is blocked is named: "Elbow is blocked. Something may be pressing against it."
- On a phone, from the top: the robot, the chosen servo in one line that leads to its facts, the buttons for the view, the tables, the
  facts, the scales. No box is ever squeezed: where the window is low, the column scrolls.
- A robot without legs has one table of its servos. Without WebGL the tables and the facts are there, and a sentence in the robot's place.

### 9.9 Media

Purpose: photos and videos as things: look at, download, delete.

```
-----------------------------------------------------
 Media                             Storage 9.4 GB free
 [Grid|List] [Select all]                 [Delete 2...]
 +--------+ +--------+ +--------+ | (photo, or player)
 |[x]     | |[x]     | |[ ]     | | Kind         Video
 |        | | 1 min 32 s        | | Taken        18:40
 +--------+ +--------+ +--------+ | Length  1 min 32 s
  18:40      18:12      No date   | [Download] [Delete...]
```

- **Grid** has small pictures with their date: the time alone for today. **List** is a table with Kind, Taken, Length
  and Size. The browser remembers which.
- The chosen one stands beside them. In a window of 760 or narrower it opens over them, so that its facts and both
  buttons are in view at once; **Close**, Escape or a press beside it closes it.
- The address names the chosen one, so it is still there after a reload. Choosing one after the other is no step for Back.
- All lie on the robot, so every computer sees the same list, newest first. It renews itself every 5 seconds, and
  what is ticked stays ticked. The robot numbers them, so the order is right although its clock was not set.
- A video goes on when the page is closed. The bar shows it on every screen (section 7.1). Only one is
  recorded at a time. It can be played when it has ended. When the last one ended by itself for want of space or by a fault, one sentence says so here.
- Delete asks once, for one or for all that are ticked. There is no trash and no "Undo".
- A downloaded file has the robot's name and the time of this computer in its name. Videos are WebM
  files: every current browser plays them, some players of an operating system do not.
- Recordings of the robot's data are not in this list. They are for another reader and another program,
  most owners never need them, and among photos they would only be in the way.

**Recordings of the robot's data** get a screen of their own later (step 2). Until then a
[how-to](how-to/recordings.md) says how to copy them. The design for it:

```
-----------------------------------------------------
 Media
 [Start recording]     [Save last 10 minutes]
 Space for 11 h
-----------------------------------------------------
 ( ) Pictures   (o) Recordings     Search    Sort v
 [ ] 14:10  Recording, 02:14                       >
 [ ] 14:06  Servo 7 hot   11 min   (robot)         >
 [ ] 13:20  Gait test 3    6 min                   >
 [ ] Mon    12 min                 (program)       >
 with rows ticked:  [Download]  [Delete]
```

```
ONE RECORDING, OPENED (a sheet beside the list)
 Gait test 3   13:20, 6 min 12 s, 56 MB                     [Rename]
                    Messages    Rate     Longest gap
 State and joints   11,160      30 /s    0.07 s
 Lidar scans         3,720      10 /s    0.21 s
 Events                  14
 Timeline   walk 13:20:10 to 13:21:40 | Caution 13:22:05 | marker 13:23:00
 [Download]   [Delete]
```

- The robot records its small data while its motors are on and keeps about 11 hours of it. "Save last 10 minutes"
  keeps a stretch of that; a menu beside it offers 2 and 60 minutes.
- The explanation of "Recording" says what it is: sensor data for a computer, not a video. It opens
  in a viewer such as Lichtblick. Pictures are not in it yet.
- Recording is done on the robot, so a dropped browser loses nothing. A running recording shows
  in the bar on every screen. Its buttons are "End recording" and "Add marker"; no button but
  STOP and "Stop recording" carries the word "Stop".
- The robot keeps a stretch by itself at every Warning, every failed movement and every stop it
  made itself: the 10 minutes before and 1 minute after. The fault and the log entry link to it.
- One recording at a time. It ends by itself when a stated reserve of space is reached, with a
  Caution that says so.
- Delete frees the space; there is no trash. The answer is "Deleted" with "Undo", which stays until
  the next action or until the page is left.
- The sheet is a table of contents, not playback. It lets a person see
  whether a session holds what they need before they download it.
- When the robot lay down by itself during a recording, the recording gets a marker at that moment.
- An item made by a program, the assistant or the robot carries that mark. An item made on a page
  carries none.

### 9.10 Logs

One screen, one list. Purpose: what needs a person now, and what happened.

```
--------------------------------------------------------------------------------------------
 Logs  (Active faults 1)  Faults  Stops  Movements  All   Part [All v] [Download logs (7 days)]
--------------------------------------------------------------------------------------------
 Time      Kind         From    Event                       State | Left front knee overheated
 18:21:40  ! Warning    Robot   Left front knee overheated  Active| What the robot did
 18:08:51  > Movement   Laptop  Walked forward 1.2 m              |  The robot lay down to ...
 17:47:20  o Stop       Robot   Stopped: a joint was blocked      | Level            Warning
 17:47:02  i Lidar      Robot   lidar: no whole turn for 2 s      | Active since     18:21:40
                                                                  | ...     View servo >
--------------------------------------------------------------------------------------------
```

- It opens on Active faults when there is one, otherwise on All. The bar and the line under it lead to Active faults.
- **A fault is named by its level, Warning or Caution**, at every width; the other kinds are Stop, Movement and Event. From has a column
  where the list has room for it. On a phone an entry is two lines, its title is never cut, and the chosen entry stands under the list.
- The chosen entry tells what the robot did, what to do, its facts as a label and a value each, and the way to its part.
- One cause gives one entry: a pulled servo cable is one fault, not 24. Two presses on Stop are one line until the stop is cleared.
- A fault stays active while its cause lasts, then says until when. There is nothing to acknowledge. A Caution ends 5 C or 0.2 V past the
  value that raised it, so that it does not flicker.
- Faults and movements count from when the website was opened, and the last row says so. Stops and what the robot's programs wrote are older,
  and the logs that can be downloaded hold all of the last 7 days.
- **What the robot's programs wrote** stands among the rest under All, and alone under its part: Camera, Lidar, Walking, Safety program, Website,
  Recorder, Wi-Fi, System. The list Part chooses one. System has the lines of the system check, with OK, Failed or Not checked, and what
  belongs to no other part. A line is shown as the program wrote it. 200 come at once, **Show older** brings more. The page asks again every
  30 s, only while All or a part is open and in sight, and no more once older lines were asked for: nothing moves under a reader.
- None of this needs the control board. An older host system cannot give the lines; then the screen says so and the download goes on.
- A movement cannot be repeated from here. An old "Stopped" is not shown while a new Stop is on its way.

### 9.12 Settings

Purpose: what is chosen once, in six groups that say what they are about.

| Group | Address | What it holds |
|---|---|---|
| This device | `/settings/device` | Device name, Appearance, Increase contrast, Text size, Sound, Home controls, Walk joystick, Arm joysticks, Keep screen awake, Install as an app |
| Robot | `/settings/robot` | Battery warning, Lie down after, Display text; Sounds; the settings file, read only |
| Safety | `/settings/safety` | What the robot does by itself and at which limit, Max speed, Joint ranges, About STOP. Only to read |
| System | `/settings/system` | Software, Wi-Fi, Power |
| Security | `/settings/security` | Password, Application keys, Sign out |
| Maintenance | `/settings/maintenance` | System check, Check servos, Calibrate IMU |

- **From 760 wide the groups are tabs** under the title; `/settings` shows This device. In a window of 1280 or more each group has two
  columns of boxes; a box is never wider than 760, so that a name and its control stay together. **Narrower, Settings is a list of the
  six**, each with one line of its state ("0.9.3, update available, Wi-Fi home"), and a group has a back arrow in its title. There is no
  drop-down. Addresses of the earlier sections lead to their group (`leadsTo` in `page/src/ui/screens.ts`).
- **Nothing is folded away**: every box of a group is open, also the long ones, Joint ranges and the settings file.
- **A choice acts at once; a typed value has a button.** What is wrong stands at its field: "Enter a number from 10 to 600".
- **What cannot be done now stays in its place, dimmed, and a press says why**: "Lie down and turn off the motors first" for an update, a
  restart, shutting down and joining a Wi-Fi.
- **This device** concerns this browser only. Its name as delivered is "Mac", "Windows PC" or "Linux PC"; the second of a name
  gets a number. Large text is 16 instead of 13 with a mouse, and 18 instead of 15 with a finger. A text size set in the browser counts
  too: every size and every height that holds text is in rem. Without Keep screen awake a phone turns its screen off as usual, and the
  robot then loses who is in control. Install as an app is there only while the browser offers it, as Chrome and Edge do, and opens the
  question of the browser. Elsewhere nothing is said about it.
- **Battery warning** counts after the programs restart, and the page says so until then. Lie down after and the sounds count at once.
- **Sounds** is a table, and on a narrow screen three lines for each: the switch, the chime, "Play here", "Play on robot" and, once it was
  changed, "Reset". The list has every chime that fits into the time before the movement, and "Custom...": a field that says while one
  types what is wrong. Where turning one off means that the robot moves or lies down without a sound before it, one sentence says so.
  "Play here" plays a sound file made in the page, because an iPad in silent mode plays files but no tones of a page.
- **The settings file** is a table, one line a setting: name, value, unit, default, source. The pointer on a name shows what it is and its
  range. The limits of all joints are one line; Joint ranges under Safety has each. A mistake in the file blocks motion and stands above
  everything else of the group: "Using the last valid settings. The robot won't move."
- **Software** says what is installed and from where, the same of the operating system, what is available, and when it was looked for. Update and Go back take a few minutes; the page
  reconnects. While it runs there is a bar and "Don't turn off the robot." After a failure: "Update failed. ... 0.4.1 is running again."
- **Wi-Fi** lists the networks in reach, strongest first, with bars and a word, and a state: "Connected", "Needs a user name", "Open network,
  not supported". The last two cannot be chosen. "Other network..." is for one that hides its name. Join answers "Connected to "Home". You
  can unplug the cable.", or why not.
  Under it are the known networks, also those out of reach, each with "Forget...". It asks once: about the Wi-Fi the robot is in, and about
  the only one it knows, in the words of the robot, which say what follows.
- **Security** is everything there is to manage about access. There is no list of devices. Changing the password signs out every other
  browser at once. A new password has at least 15 characters and no other rules. Each program or computer of the owner has an application
  key of its own, with a name, when it was made and when it was last used. A new key is shown once, in a box that closes with "Done" alone
  and never covers STOP: the robot keeps only what it needs to check it. Deleting or replacing a key ends the connections made with it. The
  key of the assistant is only shown as set or not; it is made in the setup file. Sign out waits for the robot. When its card takes no more
  writes, the browser is signed out all the same, and the sign-in says what to do.
- **System check** lists every device, setting and version with "OK", "Warning", "Failed" or "Not checked", and a value where one was
  measured. What is wrong says what to do. The robot does the same check at every start.
- **Check servos** lists all servos from the start, leg by leg and then the arm, in two halves, each at a place that never changes. Beside
  each stands one of four words, which changes live: "Not checked", "In progress", "Passed", "Failed". The three servos of a leg are in
  progress together, because the foot that feels for the floor tries them all. A failed one says what was found and what to do. Before the start it
  says what will move; while it runs, one line: "Now: Elbow. About 2.5 min left." No progress bar: it told nothing (the owner, on the first
  real robot). Voltage and the height of the feet are compared at the end, so a servo that passed can still fail then. The page must stay
  in front: behind another tab the robot pauses, and goes on when the page is back within a minute. After every two legs it rests: "Now:
  Letting the servos cool down." A servo that was checked has its range in a column of its own, and one that was exchanged says why it is
  not checked. What the robot set by itself stands above the list, and "Undo..." takes it back after one question; the programs then restart.
- Later: a program that declares values of its own gets them listed here.

### 9.13 First use

Purpose: from a new card to a signed-in owner who knows what Stop is.

**The robot's display leads to the page.** With a cable it shows the address and "code k7m2-9xpw". Without a network it shows "Join the
Wi-Fi", the robot's name and the password of that Wi-Fi, and once a computer is in it, "Open in a browser: 192.168.7.1".

**"Set up robot-7f3a"** is the only thing a robot without a password shows, in up to three parts, with "Nothing moves during setup." at the top:

1. *With a cable* "Code on the robot's display", with one field. Capitals, spaces and hyphens do not matter. *On the robot's own Wi-Fi* "Is this your
   robot?": "Its display must show k7m2-9xpw-hd4c. If it shows another code, close this page."
2. "Password", shown as typed, with "Hide", "Suggest one" (four words) and the count "11 / 15". "Write it down. The robot has no reset button."
3. *On the robot's own Wi-Fi* "Wi-Fi", the list of Settings, System (section 9.12).

Each step has its number, which becomes a check mark when the step is filled.

Mistakes stand above the button "Set up", and what was typed stays: "That is not the code on the display.", "The password needs at least 15 characters",
"This robot has a password now. Sign in with it." (the sign-in screen says that one). With a cable the browser is signed in at once.

**"Watch the robot's display"** follows on the robot's own Wi-Fi, and stays when that Wi-Fi goes away. It says what to do when the display shows the
address, with a link, and when it shows "Wi-Fi failed". When the robot comes back, the page asks by itself, says why it failed ("The robot could not
join "Home": the password of the Wi-Fi seems to be wrong. Type it again."), and "Your password is saved."

**"Setup is closed"** after an hour: "Turn the robot off and on. Its display then shows a new code." The page goes on by itself when that is done.

**The browser warns at the first visit**, because the robot made its certificate itself. This is the
browser's own screen; the robot can put nothing on it. The guide shows, for each of the four
browsers, how to copy the certificate over SSH or from the card and install it, after which no warning
comes; and how to compare the fingerprint before going on without installing.

**Two pages follow.**

1. "Set up", or later "Sign in" (section 9.14).
2. "Before first use", once per robot, with the picture of the robot's own Stop button:

> **STOP halts the robot. It stays standing.** STOP needs a connection. It is not an emergency stop.
> If the page can't reach the robot, turn off the power switch. The robot drops. Keep hands away from
> the legs unless the page says "Motors off". The robot has a small stop button too. Don't reach for it
> while the robot moves.

"Press STOP now to try it" offers a practice press; it is not required. "Continue" opens the
page that was asked for, also while the robot is stopped.

- A servo supply that is off is named with the act that cures it, from the robot's description, for
  example "Switch on the battery switch at the rear" (the example is made up).

### 9.14 Sign in

One field, "Password", with "Show"; the button "Sign in"; and "Forgot password?": "The robot has no
reset button. To set a new password, edit the setup file on its SD card." A wrong password: "Wrong password." After too many tries: "Too many tries. Try again in 1
minute."

- Pasting and password managers work. A hidden user name field lets them save the entry properly.
- A browser stays signed in for 90 days after its last use, and never loses the sign-in while its
  page is open. So a laptop left on the bench still has Stop in the afternoon.
- Wrong tries slow down new sign-ins only, never a browser that is signed in. Otherwise somebody on
  the network could take Stop away from the owner.
- Nothing about the robot except its name is shown before sign-in, and Stop is not offered there.

### 9.15 After Stop

Not a page: the banner under the bar opens in place, on whatever screen the
user is on, and never covers the bar. Its details open by themselves only when the robot stopped itself. "Clear stop" does nothing in its first second, and the buttons of the details for half a second after they open, so a
nervous double click does nothing. Section 11.3 has every text.

- **"Clear stop"** is a plain click, the same on every page. It moves nothing, and it gives this page
  control in the same step, so that a waiting program cannot take it in between. The robot stays
  standing until this page moves it. A control that was held down must be let go and pressed again.
  STOP pressed while the stop is being cleared wins.
- **"Lie down"** works from a stop. The stop stays in force afterward.
- **"Turn off motors..."** is set apart, as red text. It opens a dialog: "Turn off motors? The robot
  will drop to the floor and the arm will fall. Use this only if something is caught." with "Cancel"
  and "Turn off motors". STOP stays reachable. The dialog closes if the robot's state changes, and
  its red button is dead for the first half second.
- **Only actions that work now are shown.** Only "Clear stop" always stands on the line: while the robot is tilted or
  stands on a failed leg it is dimmed, and a press says what to do first.
- **After a tilt** the page sees by itself when the robot has been level for 2 s. "Clear stop" then
  checks all servos first; if one fails, the robot stays stopped.
- Every stop says where it came from, unless it was this page.

### 9.16 Sensors, with the robot's computer

One screen. Purpose: what the robot measures of itself, whether its computer is well, and which part of it is not.

```
---------------------------------------------------------------------------------------------
 Sensors                                                     (narrow window: Computer v)
---------------------------------------------------------------------------------------------
 Battery      Charge, Voltage, Lowest   | Computer   Jetson Nano
 IMU tilt     Forward, Right            | [CPU 34%] [Memory 48%] [GPU 12%] [Temperature CPU 61 C]
 IMU motion   X, Y, Z                   |  bar and line; of the temperature its scale and its line
 Sensor data  Rate, Reconnects          | CPU        each core        Temperature by zone
 Gamepad                                | Programs   CPU, memory      Safety program   counters
                                        | System, Power               Network, Storage
---------------------------------------------------------------------------------------------
```

- **Computer is a section, not a tab and not an entry of the menu.** From 1000 wide it stands beside the sensors, its title on the line of theirs and the first cards of both at one height. Narrower it follows them,
  and "Computer" in the title row brings it to the top. `/computer` opens the screen there.
- All of its tables are always open. The lidar sends one scan a second meanwhile; the camera rests, and its row says "Not in use".
- Each of the four meters is a button, with the sign that says so: its explanation says what is normal. Its line shows the last
  5 minutes, as long as the screen was open, with both ends of its scale. They stand four in a row, two by two, or one under the other.
- **The temperature names its warmest zone**, as the table of zones has it. Its scale is its own, with a ring where the value stands and a
  mark where the computer slows down and where it switches off.
- What is odd says so in words with the sign for caution: "Throttled", "Almost full", "Too hot", "No data", "Not responding".
- What this computer cannot tell is absent. Without a GPU there are three meters.
- "Timeouts by servo" leads to Robot. Who sends a text to the small display does it under Settings, Robot.

## 10. Flows for twelve key tasks

Each step is what the owner does, then what the screen says.

**1. Set the robot up for the first time.**
1. Put the card in the robot and switch it on. The display says what to join and what to open.
2. "Set up" takes a password for the robot, and the Wi-Fi or the code. The display then shows the address.
3. "Before first use" says what STOP is and offers to try it.
4. Home opens: "Motors off". After setup by cable the Wi-Fi is chosen under Settings, System.

**2. See whether everything is all right.** Open the page. Home shows the state, the battery, every
part with its value, and a mark on whatever is wrong.

**3. Stop it at once** (a stranger is called to the computer).
1. One press on STOP, at the top right. It acts on press.
2. The banner reads "Sending stop...", then "Stopping...", then "Stopped". A sound plays.
3. The banner opens with "Clear stop", the button of the posture and, set apart, "Turn off motors...".
4. If the robot does not answer within 2 s, a red banner says "Robot may still be moving" and shows
   where the robot's own Stop button is. A different sound repeats.

**4. Drive it across the room and put it down.**
1. Home. Press "Stand up", the first sign of the row. "Standing up...", then "Standing". A short note, once: "Keep this page open. The robot
   lies down if you leave it."
2. Push the walk joystick, or hold W: "Walking forward", with the predicted path drawn. Let go: the robot stands still.
3. Press it again: "Lying down...", then "Motors off".

Two presses, plus the driving, without leaving the screen.

**5. Move the arm and pick something up.**
1. Home, robot standing. Walk up to the thing and press "Pick up from the floor": the camera shows the floor to half a meter ahead.
2. Press on the thing in the picture. If the button says "Hold to step closer", hold it, and press on the thing again.
3. Hold "Hold to grab" until it says "Holding".
4. Press where it shall lie, and hold "Hold to put down". Or press the sign again: the camera looks ahead, and the robot carries the thing.

**6. Take a picture, record a video, keep a recording, fetch them later** (recordings: step 2).
1. Home, "Take photo": "Photo saved". "Record video", walk about, "Stop recording".
2. Something odd just happened: Recordings, "Save last 10 minutes". Or, before a trial, "Start
   recording"; the time runs in the bar; "Add marker" when it matters; "End recording".
3. Later: Media, choose a picture or video, "Download".

**7. A servo runs hot.**
1. At 70 C an amber banner: "Left front knee is warm (71 C). Let it cool before walking." The leg
   and the Legs row are marked. Home offers "Lie down".
2. A click on the banner opens the leg, with the temperature of the last 10 minutes.
3. If nothing is done, at 80 C the robot sounds and lies down. The bar reads "Cooling down". The
   banner: "Left front knee overheated. The robot lay down to protect it. You can stand up again in
   about 6 minutes." with a progress bar, "71 C, ready at 65 C". While it still lies down: "The robot
   lies down to protect it."
4. When it has cooled, "Stand up" is there again. The fault links to the data around it.

**8. The connection drops while walking, and comes back.**
1. The robot stands still half a second after the last command it heard, and control ends.
2. After 1 s the page says "Connection lost. Reconnecting... To stop the robot, use the button on
   the robot. It should stop by itself, but this page can't confirm it." The page behind is dimmed.
3. After 60 s with nothing in control the robot sounds and, 2 s later, lies down.
4. The connection returns: "Reconnected". Nothing moves. Home shows the present state and, under
   "Recent activity", "Lay down automatically". A Stop that was never confirmed is sent again.

**9. Let the assistant work, watch it, take control back.**
1. The assistant asks. Every open page shows "Assistant wants to move the robot" with its reason,
   "Not now" and "Allow for 10 minutes". The first answer on any computer settles it.
2. The bar shows "Assistant"; the card reads "Assistant is in control until 14:30".
3. The robot sounds before the assistant's motion begins.
4. "Take control": the robot stands still first. Later commands of the assistant are refused.

**10. Change a value and try again** (step 2). Settings, Camera, "Pictures per second": type 15,
"Apply". Every motor must be off, or the servo supply, because its programs restart. "Show:
changed" lists what differs from the defaults. In step 1 the owner edits the file and presses "Restart
programs".

**11. Add a sensor.**
1. Add the sensor's program and one entry in the robot's description, and apply it.
2. Sensors: the entry is listed, or shows why it was not loaded.
3. The sensor appears on Home's list. Its page is the default page for a kind without a design of
   its own: each number with a chart, each picture as a live tile, a distance with a direction
   also drawn on the top-down picture.

**12. Look away for a few minutes and come back.** Press STOP. The robot stays standing. On return:
"Clear stop", one click, and drive on; the camera still points where it did. Without STOP the page
gives up control when it is hidden, and the robot lies down after 60 s.

## 11. Exact wording

These words are fixed. One word has one meaning on every screen, in the programming interface, in
the assistant's tools and in the documentation. Section 11.8 has the rules for every new text.

### 11.1 The three stopping actions, and Clear stop

| | Stop | Lie down | Turn off motors |
|---|---|---|---|
| Button | **STOP** | **Lie down** | **Turn off motors...** |
| The robot | body and arm come to rest; lifted feet are set down; then everything holds | lowers the belly to the floor, rests the arm, then switches the motors off | switches every motor off at once; the body drops and the arm falls |
| When to use | anything unexpected; before touching the robot; to leave it standing while looking away | end of a session; low battery; warm servo | something is caught |
| How | one press, never a question | one press; Stop interrupts it | only while stopped, at rest and level; one click and a dialog |
| From where | every signed-in page; a program; the assistant; the button on the robot | the page in control, any page when nothing is in control or after a stop; a program or the assistant in control; the robot by itself | a signed-in page; never a program or the assistant |

**Clear stop** allows motion again and moves nothing. It works on every signed-in page; never from a program, the assistant or a reconnect.

Which stops must be cleared: every Stop from a page, a program, the assistant or the button on the
robot, and every stop the safety program made for a fault (a blocked joint, a servo that does not
respond, a failed walking program, tilt). Not a stop: the robot standing still because the one in
control fell silent, let go, canceled or lost control. The texts then say "Standing".

### 11.2 The robot's state

The safety program owns the state. The page shows it in the bar and never works it out from other
values.

| Shown as | Shape | The robot | What can be done |
|---|---|---|---|
| "Motors off" | open ring | on its belly; all servos released; joints move freely | "Stand up" |
| "Folding legs...", "Standing up...", "Lying down..." | arrowhead | carrying out a stored motion. Lying down runs to its end; folding before standing up and standing up itself halt when the page is gone | Stop |
| "Standing" | filled dot | motors on, no motion | move it; "Lie down" |
| "Motors on" | filled dot | motors on, but not standing, as after a Stop while it stood up | "Stand up" or "Lie down" |
| "Walking forward", "Turning left", "Moving the arm" | arrowhead | carrying out a command | let go; Cancel a run of steps; Stop |
| "Sending stop...", "Stopping..." | spinner | not confirmed yet; coming to rest | wait a moment |
| "Stopped" | eight-sided sign | motors as they were; every motion refused | the banner, section 11.3 |
| "Cooling down" | clock | lying, motors off, after a servo overheated | wait |
| "Battery empty" | battery | lying, motors off | charge the battery |
| "Servo power off" | plug with a stroke | the control board runs, the servos have no power | the act the robot's description names |
| "Control board offline" | question mark | not known | the power switch; the robot drops |
| "No data" | question mark | not known, also when the safety program is silent | the banner |
| "Reconnecting...", "No connection" | spinner; crossed signal | the page cannot reach the robot | Retry; the power switch, and the robot drops |

- A click on the state says what it means in one sentence, such as "The robot lies on its belly, and its joints move freely."
- The word for a movement stays until the feet are down.
- The state reaches the page 10 times a second. Older than 1 s it is replaced by "No data", or by "No
  connection" if the page has lost the robot.
- How long the robot has stood and which servo is nearest its limit are in the explanations.
- A robot on wheels at rest reads "Motors off".
- The fault levels have shapes that no state uses: Warning a filled triangle with an exclamation
  mark, Caution an open diamond.

### 11.3 The banner after a press on Stop

| When | Banner | Body | Buttons |
|---|---|---|---|
| 0 to 0.5 s | "Sending stop..." | | |
| 0.5 to 2 s without an answer | "Still sending stop..." | | |
| no answer after 2 s; at once if the connection is already known to be lost | red, triangle: "Robot may still be moving" | "It didn't respond to Stop. If it moves, turn off its power switch. The robot will drop." Where the switch is. Then: "Still trying to reach the robot." | none; it cannot be closed |
| confirmed, feet still going down | "Stopping..." | | |
| stopped on this page | "Stopped: STOP pressed in this browser", with the time | "The motors hold the robot in place." or "Motors off." | Clear stop; the switch to "Lying"; Turn off motors... |
| stopped elsewhere | "Stopped from laptop"; "Stopped by assistant"; "Stopped by program gait-test" | the same | the same |
| the computer restarted while the robot stood with its motors on | "Stopped: robot restarted" | "It may have been stopped before the restart. Check the robot, then clear the stop." | Clear stop; the switch to "Lying"; Turn off motors... |
| the robot's own button | "Stopped at the robot" | "The motors hold the robot in place." or "Motors off." | Clear stop; the switch to "Lying"; Turn off motors... |
| tilted | red: "Stopped: robot is tilted" | "Support the body and set it on level ground." | none |
| level again | "Stopped: robot is level again" | "Make sure all six feet are on the ground, then clear the stop." | Clear stop; the switch to "Lying"; Turn off motors... |
| tilted before, and the tilt sensor fell silent | red: "Stopped: robot was tilted" | "The IMU is not responding. Check the robot. Clear the stop only when it stands level." | Clear stop; the switch to "Lying"; Turn off motors... |
| servo check failed | red: "Stopped: servo 7 not responding" | "The motors hold the robot in place. Check servo 7, then clear the stop." | Clear stop; View servo; the switch to "Lying"; Turn off motors... |
| a leg failed | red: "Stopped: right middle leg failed" | "The robot is standing on five legs and may fall." Once lying: "Check servo 8 before standing up." | the switch to "Lying". Once lying: Clear stop; View servo |
| a joint is blocked | red: "Stopped: right rear ankle is blocked" | "The motors hold the robot in place. Something may be pressing against servo 14. Free the robot, then clear the stop." | Clear stop; View servo; the switch to "Lying"; Turn off motors... |
| a servo is silent | red: "Stopped: left middle hip not responding" | "The motors hold the robot in place. Check the cable of servo 11." | the switch to "Lying"; View servo |

- The page says "Stopped" only after the robot has confirmed it. The red banner never contains that
  word, and differs in color, shape and sound.
- More presses while waiting do not put off the red banner.
- While clearing, the button reads "Clearing..." or, after a tilt, "Checking servos...". Then the
  banner closes and a short note says "Stop cleared". On failure, in the banner: "Couldn't clear the
  stop. Try again."
- If the robot's web program answers and its safety program does not, the body reads: "The robot's
  safety program isn't responding. Turn off the power switch. The robot will drop."

### 11.4 Who is in control

| In control | Bar | The next step on Home |
|---|---|---|
| this page | nothing | the action that works now |
| nothing | nothing | motors off: the button of the posture. Standing: the button of the posture, and the banner "Lying down in 7 s" with "Keep standing". On Robot the place of the controls says: "Nobody is in control. Press Keep standing to take control." |
| another computer | "Laptop" | "Laptop is in control."; "Take control" |
| another window on this computer | "Another window" | "Another window is in control"; "Take control" |
| a program | "Program gait-test" | "Program gait-test is in control"; "Take control" |
| the assistant | "Assistant" | "Assistant is in control until 14:30"; "Take control" |

"Take control" is always these two words and one click. A computer's name is the one given in
Settings, This device. The explanation reads: "Only one
computer or program can move the robot at a time. Stop works from all of them."

### 11.5 The connection

The number is the time for a message to reach the robot and come back, measured twice a second;
the middle one of the last 5 s is shown. A Wi-Fi sends a message again now and then, and that one
is late by 200 ms or more: a single late answer says nothing about the connection. Time in which the
browser itself was busy is not counted. The robot judges a command by the same round trip: it
discards one that answers a state message older than half a second.

| Meaning (starting values) | Bar | Banner |
|---|---|---|
| good | bars, by the strength of the Wi-Fi and the latency | none |
| nothing came for half a second, while something was pressed | the same | none. A note: "Paused: the connection dropped for a moment. Press again." |
| silent for half a second twice within 30 s | amber | "Connection keeps dropping. Move closer to the robot or your Wi-Fi router." |
| usually 300 ms or more | one bar less, or two | none. The explanation says "Limited by Latency" |
| usually over 500 ms: the robot would discard every command as too old | amber | "Connection too slow to drive. Move closer to the robot or your Wi-Fi router." The controls are dimmed |
| no answer for 1 s | "-", and "Last contact 2 s ago" beside the state | "Connection lost 2 s ago" with "Retry", section 11.7 |

A step is sent by the page like any other command today, so it fails on the same weak connection.
Steps stay usable on a slow one only once the robot carries out a bounded move by itself (section
3.2, point 11).

### 11.6 Faults and old values

| Level | Meaning | Look and sound | Ends |
|---|---|---|---|
| Warning | act now, or the robot has already acted to protect itself | red banner; one sound; the robot's buzzer as the safety program decides | when the cause is gone |
| Caution | act soon | amber banner; one short sound | a little past the value that raised it |

The word of the level stands on the part's row and in Faults; in the banner color and shape say it,
and the spoken text begins with it. An event that is not a fault ("Recording saved") is a line in the
log only. "Danger" is not used: on safety signs it promises death or serious injury. Green is not used
for "all is well": normal is plain. In Developer details each fault also shows its level in the
robot's own diagnostics, where the middle level is called WARN.

A fault message has two short sentences: what happened, naming the part, then what to do. What the
robot did stands between them if it did something. The number of the servo, the values and limits,
the times and the help are one click away.

Old values, in the place where the value sits, always at full contrast:

| Age | Look | Example |
|---|---|---|
| under 3 periods | plain | "11.4 V" |
| 3 to 10 periods | a clock mark before it, a dashed line under it, and its age | "11.4 V, 6 s ago" |
| over 10 periods, or never received | the number is gone | "No data" |

Ages are counted on the robot, from a clock there that never jumps; the page does not compare
its own clock with the robot's. An age that comes out below zero is shown as "No data". Times of
events are shown in the computer's own time.

### 11.7 Standard messages

| Situation | Text |
|---|---|
| Connection lost | "Connection lost 2 s ago. Reconnecting..." "The robot stops 0.5 s after the last command and lies down after 60 s. That can't be confirmed from here." Then: "If it must stop now, turn off power switch S1, on the right side of the robot. The robot will drop." [Retry] |
| No room for another window | "The robot's website is already open 9 times. Close one of them first." |
| Connection back | short note: "Reconnected" |
| The page takes control for the first time on this computer | short note: "Keep this page open. The robot lies down if you leave it." |
| Nothing in control while standing | "Lying down in 7 s" [Keep standing] |
| Battery under 10%, or what the owner has set | "Battery low (9%). Walk the robot to where it can lie down." Lying: "Charge it before standing up." |
| Battery under 10.0 V | "Battery too low to walk (9.9 V). Lie down and charge it." Lying: "Charge it before standing up." |
| Battery under 9.6 V | "Charge the battery". "The robot lay down to protect it." In the details: "Do not charge a pack that reads below 9 V." |
| Servo warm | "Left front knee is warm (71 C). Let it cool before walking." |
| Servo hot, a leg | "Left front knee overheated". "The robot lay down to protect it. You can stand up again in about 6 minutes." With a progress bar, "71 C, ready at 65 C". If a stop is also in force: "The robot is also stopped." [Clear stop] |
| Servo hot or battery empty, not lying yet | "The robot lies down to protect it." After a Stop on the way: "Let the robot lie down." |
| Control board offline | "Control board not responding". "The robot can't be moved or stopped from here. That is normal while its power switch is off: the servos have no power then. Lidar, camera and logs work without the control board. Otherwise turn off its power switch before you touch the robot: if it stands, it will drop. Then check the USB cable and turn it on again." The board says nothing in both cases, so the page cannot say which it is; it names only sensors that give data. In the log it is "Control board stopped responding", not "Stopped". |
| Lidar or camera silent | "Lidar: no data. Check its cable." On every screen, until it sends again. Of a camera the page knows it only after a screen has shown it. |
| Servo hot, the end of the arm | "Wrist motor overheated (66 C). The arm is resting." |
| The same fault a third time in an hour | in its details: "Third time in an hour. Turn off the robot and check the leg." |
| Another servo than the one calibrated | "Left front knee (servo 1): servo replaced since calibration". "The robot still works, slightly less accurately." [View servo] |
| The assistant asks | "Assistant wants to move the robot". "It can stand up, walk and lie down. Reason: 'walk to the kitchen door'. While the assistant drives, this browser is not in control. STOP always works." [Allow for 10 min] [Not now] |
| Command refused | short note: "The arm can't reach 31 cm. Its limit is 28 cm." |
| A dimmed control, clicked | short note: "The body is at its highest" |
| A key without its button on this screen | short note: "Walking is on Home" |
| A press on a "Hold to" button that was too short | short note: "Press and hold" |
| Shut down | dialog: "Shut down?", or "Lie down and shut down?" when it stands. "To turn it on again, somebody has to be at the robot and use its power switch." [Cancel] [Shut down]. Afterward a page of its own: "Shutting down", "Wait 90 s", then "Look at the robot's display": when that says "Safe to switch off", the switch may be turned, because a silent robot may still be working; or "The robot did not shut down". After a stop it is dimmed: "Clear the stop first" |
| The robot's clock is not set | "Time not set"; ages stand in place of times |
| A recording ended by itself | "Recording ended. The robot's storage is almost full." |

### 11.8 Rules for all wording

These rules hold for every screen, also for those not drawn yet. The test for each text: would it
stand on this place in an ordinary app from Apple, Google or a drone maker? If not, use the ordinary
words.

**Buttons**

1. One line: a verb, or a verb and a noun. Normally at most three words.
2. Never a status, a reason, a consequence, a duration or a second line on a button. A label never
   changes to report something, except "Clearing..." and the like while the button works.
3. "Hold to" stands only on "Hold to start" of Check servos. What moves while it is pressed has a sign and its
   key. Everything else is a click.
4. "Stop" is the label of one button and of no other. Other things end with "Cancel", "End
   recording", "Close".
5. Three dots at the end mean that a dialog follows. Its title is the question, its body one or two
   sentences on what will happen, its buttons "Cancel" and the same verb again.
6. Use the ordinary words: Cancel, Continue, Done, Retry, Close, Delete, Undo, Sign in, Sign out,
   Settings. Use the ordinary signs: chevron, switch, progress bar, spinner, arrows.
7. A button that opens something names it: "View servo", not "Go to the part".

**Messages**

8. What happened, then what to do. At most two short sentences.
9. Say a fact once, in the most specific place, and only when it is not normal. No "OK", no "Nothing
   to do", no healthy figures over a picture.
10. No lists of what must come first. Show the one action that works now.
11. Name a computer only when it is not this one. Never name a person, and never write "you did this".
12. Short, complete sentences, with contractions where people use them ("can't"). No double dashes, at
    most one colon, no abbreviations and no internal words (section 6.1).
13. No blame ("invalid", "illegal"), no bare codes, no "An error occurred".
14. A number has its unit, and stands in a message only if it helps to decide.
15. The page never describes itself ("this page only helps you to ...").

**Words with one meaning**

| Word | Its one meaning |
|---|---|
| Stop, Stopped | the one button, and the state that has to be cleared |
| Clear | only in "Clear stop" |
| Motors off | servos released, joints move freely. "Turn off motors" leads to it at once, "Lie down" gently |
| Standing | motors on, body up, still |
| Position | a stored position of the arm, with a name. The body has a height and a tilt |
| Step | what one short press moves |
| Paused | a picture that has stalled. No button pauses a picture |
| Recording | sensor data kept for a computer, never video |
| Video | what the camera saw, kept on the robot. "Record video" begins it, "Stop recording" ends it |
| Arm | the robot's arm with the gripper |

**For screen readers** every sign and short form has a spoken name: "Connection 38 ms", "Laptop is in
control", "Walk forward". A click without a press on a "Hold to" button opens a dialog instead:
"Stand up?" with "Cancel" and "Stand up".

A script in `page/` checks the countable part of this on every state: the constant Stop
button, no name of a person or role, no double dash, no second line in a button.

## 12. Behavior in eight situations

Times and thresholds are the stack's where it gives one, and starting values otherwise.

### 12.1 Lost connection

| Since the last valid command from the page in control | The robot | That page | The owner's other pages |
|---|---|---|---|
| 0.5 s | stands still, sets its feet down, holds; nothing has to be cleared. The page keeps control | "The robot paused", section 11.5. The next press moves the robot again | "Standing" |
| 1 s | -- | "Connection lost" with its banner, section 11.7; everything behind the banner is dimmed; STOP stays. When messages come again within 3 s, all is as before | -- |
| 3 s | control ends | opens a new connection | "Lying down in 60 s" with "Keep standing" |
| 60 s with nothing in control | sounds, 2 s later lies down, motors off | the same | "Lying down...", then "Motors off" |
| the connection returns | nothing | "Reconnected"; nothing is replayed. An unconfirmed Stop is sent again | -- |

- A new press is needed after every pause: a robot that walks on by itself when the network is back
  would surprise whoever has gone near it meanwhile.
- The page tries again after 3 s without any message, or 1 s after the connection was closed, then with growing waits up to 15 s; "Retry" tries
  at once. If the network is back but the connection will not open, the page first fetches one small
  file from the robot and reloads itself only if that arrives, once at most. One Safari bug report
  describes such a hang; it is unconfirmed, so this is a guard, not a known need.
- Browsers hold a WebSocket back after others have failed, Firefox for up to 60 s (measured: 62 s after the robot had
  been away for 11 minutes). So from the sixth try on the page asks by HTTP whether the robot answers, and opens the
  WebSocket only then. Pictures and scans are not asked for while the connection is lost.
- While not connected the page claims no state. On first load nothing is shown as a reading until
  the first message has arrived: no default "Standing", no "0.0 V".
- When the connection is lost every value is old at the same moment: one banner, not a mark on each
  value.
- If the robot's programs restart under the page, it recovers by itself.
- **When the page is opened while the robot is off**, the browser shows a page that it kept for this:
  "robot-7f3a does not answer. Is it switched on?" It asks every 3 s and then opens the screen that
  was asked for. It says that the robot cannot be stopped from here, only with its power switch. A
  closed part, "The robot is on, and this page stays", brings back the browser's own message, for
  example about a new certificate.
- Why control ended is in the log, from the robot's own record.

### 12.2 Lag

- The delay is always measured; it counts in Signal, and when it hampers driving (section
  11.5) there is one Caution. No speed limit follows from delay.
- When answers usually take over 500 ms the robot discards every command as too old, so the controls are dimmed.
- Only the newest command ever waits to be sent. Nothing queues, so nothing bursts out when the
  delay clears (Valetudo's pattern).
- The path the present command will produce is drawn on the camera picture and on the lidar
  picture, to scale: where the robot will be 3 s from now, at the speed that it says it walks at, or at the end of the steps
  it was told. At its end stands the outline of the robot, so that turning in place shows too. On the lidar picture one label says what the line
  is: "Next 3 s: 0.22 m, turn 43 deg", and over a button "One step: 0.04 m". Nothing is drawn while the robot stands. It is
  worked out in `page/src/robot/way.ts`, without drawing; feet that slip are not in it. With a long delay, drawing the path cut task time in one study; a display of the
  network state alone did nothing (abstract only).
- A picture older than 1 s is shown as paused, with its age.
- A lidar is called silent only when the robot says that it sends nothing, for more than 2 s. A gap in the
  connection, or a page that was hidden, is no fault of the lidar.
- A page that is hidden asks for no pictures. It has them again when it is seen.
- Pictures travel on their own connection and are asked for one at a time, so they never stand
  in line ahead of the state or of a Stop. A page that is not in control asks for pictures at a
  slower rate, two a second as a start: the stack's budget is for one viewer.

### 12.3 Low battery

Voltage is judged over 10 s, so a dip under load triggers nothing. The explanation and the messages show the same
volts the rule uses; the first level goes by the charge in percent, as the bar shows it, and ends only 5 points higher.

| Level | When | The robot | The page |
|---|---|---|---|
| Caution | charge under 10%; the owner can set 5 to 50% under Settings, Robot | nothing | "Battery low (9%)...", while there is still time to walk the robot somewhere |
| Caution, new text | under 10.0 V | refuses a new walk; a walk under way ends when the control is let go | one more sound; "Battery too low to walk (9.9 V)..."; walking is dimmed, body and arm still move |
| Warning | under 9.6 V for 10 s | sounds, lies down, motors off until 11.1 V or more over 10 s | "Battery empty" in the bar; "Charge the battery" in the banner; the robot's buzzer |
| Warning, lying | under 9.3 V for 5 minutes | sounds, shuts its computer down | "Computer is off. Now use the power switch." |

The percentage is about right, not exact, and 0% is where the robot has lain down for it. "Servo power off" is a different
state and is never shown as an empty battery.

### 12.4 Overheating servo

| Level | When (leg servos; in brackets the four at the end of the arm) | The robot | The page |
|---|---|---|---|
| Caution | 70 C (55 C) | refuses new walking | the banner "... is warm"; walking is dimmed, body and arm still move |
| Warning | 80 C (65 C) | sounds, lies down, motors off until 15 C cooler. For a servo of the arm alone it rests the arm first | "Cooling down" in the bar; the banner; its details say how warm it is, at what temperature the robot can stand again, and about when |
| No temperature from a servo for 5 s | -- | refuses walking; after 30 s lies down | a Caution; the safety rule is shown as not active |
| A servo switched itself off | -- | stopped | "Stopped: right middle leg failed" |

- All temperatures are read about every 1.6 s, one servo at a time, so each has its own age. A
  temperature that is too old is not used to say "cool".
- By the maker's document a servo that switched itself off works again once it has cooled. The
  safety program keeps it where it is until the owner makes the robot stand again.
- Nothing has to be cleared when the servo has cooled. Standing up is the deliberate act that
  follows.
- 66 C has been seen in ordinary use, so the Caution may fire often. A measured warm-up curve is
  needed before these values are trusted. An alarm that fires more than once an hour in normal
  use has the wrong threshold; it is changed in the software, not silenced by the user.
- While the robot cools down it refuses motion and nothing else. If somebody presses Stop during a
  lie-down that the robot began for heat or battery, perhaps because a hand is caught, the robot
  stands still and does not try again by itself. The banner then offers the button of the posture and "Turn
  off motors...". Protection must never trap a person, or the robot on a hot servo.

### 12.5 A second computer

- Every signed-in page shows everything live, and STOP works on all of them.
- While the laptop moves the robot, the desktop shows "Laptop is in control." and "Take control". One click is
  enough, because the robot first stands still and only then control moves. No permission is asked.
- The page that lost control shows the same card, with the other computer's name. No dialog opens on a
  computer that the owner has just left. It sounds only if a motion control was pressed at that
  moment.
- A second window on the same computer is treated like another computer.
- A page that reconnects gets nothing back by itself.
- 5 minutes after its last command the page in control loses it, so
  that a forgotten robot does not stand on hot servos: "Lying down in 60 s" with "Keep standing".
- Every change of control is a line in the log.

### 12.6 The assistant in control

- It has a key of its own and never acts as the owner's page. Without such a key there is no
  assistant.
- It asks; the banner on every open page shows the request (section 11.7), and the first answer on any
  computer settles it. The request waits up to 60 s, one at a time. While a motion control is pressed on
  a page, that page shows the request only after the control is let go. Its buttons are dead for the
  first half second, so that it cannot be answered by accident.
- The request says in the interface's own words what is allowed, and quotes the assistant's reason
  as its reason. It is always for 10 minutes. When the time is over the assistant asks again.
- Allowing hands control to the assistant, whatever had it before; the robot stands still first.
- The bar shows "Assistant", with what the robot does as the state. The robot sounds before the
  assistant's motion begins. One call moves the robot for at most 10 s.
- "Take control" is one click, as everywhere. Later commands of the assistant are refused, and the
  refusals are in the log.
- It may stop the robot at any time. Its permission ends on any Stop, and when the robot has lain down. It may not clear a stop, turn
  off the motors, move the arm, change anything, or give itself control.
- It moves the robot only while at least one signed-in page is visible on some computer. Visible, not
  focused: a click into a terminal beside the page changes nothing. Three seconds after the last one
  is gone the permission ends. A visible page keeps its screen awake as long as the permission lasts, and while it is in control.
- When the time ends the robot stands still with nothing in control: "Lying down in 60 s" with "Keep
  standing".

### 12.7 A program in control

- Each of the owner's programs has an application key, made under Settings, Security. The program
  gives its own name, for example with the Python library: `robot.control("gait-test")`. The page
  always shows it with the word "Program".
- It takes control when nothing has it; it cannot take it from anything. "Take control" on a page
  takes it back with one click, and the program does not take it again by itself.
- It may Stop. It may not clear a stop, turn off the motors or allow the assistant. Because "Clear
  stop" gives control to the page, a waiting program cannot start the robot at that moment.
- If the program ends or its connection closes, the robot stands still, and the log says "Program
  gait-test ended".
- The robot sounds briefly before a program makes it stand up (section 3.2, point 1).
- A connected program is also a row under Programs, with since when, and its last refused commands.
  One of the robot's own programs that restarts three times in ten minutes raises one Caution, with
  the last lines of its log.

### 12.8 Long sessions, and looking away

A page that is hidden (another tab in front, the window minimized, the screen locked) cannot show
its user anything. So it lets go of every motion control at
once and gives up control. A minute later the robot sounds and lies down. That is right for a
person who walked away, and costly for a person who works with the robot all day. What keeps the
cost small:

- **Stop keeps the robot standing.** Coming back costs one click, "Clear stop", and the camera still
  points where it did.
- **The page never sends its user away.** Help and the guide open inside the page; downloads do not
  leave it.
- **Beside is not hidden.** A page that shares the screen with a terminal stays in control; only a
  motion control that is pressed is let go when the window loses focus.
- **Every visible page counts down** to an automatic lie-down and offers "Keep standing".
- **The page says why.** Back in front, it says until it is in control again: "You left this page, so it gave up
  control. With nobody in control for 60 seconds, the robot lies down."
- **The record has no hole.** Charts read the robot's own record, and a recording gets a marker
  when the robot lay down by itself during it.
- A sign-in does not end while its page is open.
- **A browser may freeze a page, throw it out of memory, or keep it for "back".** For the robot that is
  leaving: the page lets go of control and closes its connection. When it returns it connects anew,
  on the same screen, and nothing moves. If the robot has a new release by then, the page loads itself
  anew first. What the browser forgets of the page's own notes costs only comfort: appearance,
  sound, and that "Before first use" was read.

## 13. The layout

**Decided: Home is built around what the robot sees, and Stop is at the top right.**

```
bar ................................ [STOP]
banner, if any
[Map]                              [Robot]
          (the camera picture)
Walk      next step, or nothing      Turn
joystick  rows: switch, speed, ...   joystick
```

- It works for a robot without a camera, and while the camera has stalled: map, robot and controls stay.
- The camera runs only on screens that show it, or while a video is recorded. Camera and compute are the largest row of the
  stack's budget (700 MiB of memory, 120% of one processor core).

**Sizes**, in pixels. They are the variables in `page/src/theme.css`, the theme of the website. Controls that move the robot have larger ones of their own in `page/src/controls.css`.

| | With a mouse | With a finger |
|---|---|---|
| Row that is pressed or holds a control; row that only shows a value | 28; 24 | 36; 28 |
| Button, field, choice, link | 24 | 32 |
| The same on Home, in the line under the bar, in a question, and where it turns off motors | 28 | 44 |
| Button that is held | 44 | 44 |
| Beside the text of a button | 8 | 8 |
| Corner of a button, a field, a box | 5 | 5 |
| Text; small text; title; tiny | 13; 12; 16; 10 | 14; 12; 17; 10 |

- **44 is for what moves the robot**, stops it, or asks about it. Anything else is large enough from 24 on ([WCAG 2.2, target size](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html)).
- A list is one line a row, so that many settings are in sight at once.
- A screen has at most these four sizes of text. Tiny stands only in a key, a held button and a chart. STOP is larger, and a field under a
  finger has 16, because an iPhone enlarges the screen for less.
- Distances are 2, 4, 6, 8, 12, 16 or 24.

## 14. Technology recommendation

Versions were read from the public registries on 2026-12-29 and confirmed by a second reading.

| Layer | Choice | Why |
|---|---|---|
| Language, framework, build | TypeScript, React 19.3, Vite 8, built to plain static files that the robot serves | three major versions of React since 2020; owned by a foundation under the Linux Foundation since 2026-02. The framework is the costly choice to undo |
| Components | written here, each a few lines over the element of the browser | Measured with `@graphty/compact-mantine` 0.9.41 on Mantine 8.3: the script grows from 479 to 1311 kB, and the first picture at 2 Mbit/s comes after 6.2 s, not 2.4 s. It writes its styles into the page, which the robot's Content-Security-Policy refuses, its text of 11 pixels does not follow the text size of the browser, and its buttons stay 24 high under a finger. |
| Styling | plain CSS files with CSS variables, those of the theme in `page/src/theme.css` with the heights, corners and distances of compact-mantine; the system font; icons inside the build; one "more contrast" set of values beside light and dark | no styling tool to keep up with; nothing may load from another site at run time |
| Our own six components | Stop; the control that moves while pressed; the "Hold to" button with its dialog; the explanation pop-over; the banner; the fault list | each written once and used everywhere |
| State and commands | one WebSocket per tab feeding a small store keyed by object (zustand 5); fast streams (scan, joint angles) drawn straight to a canvas; lists and settings fetched into the same store | the store's keys are the objects the user sees; one store, so nothing has to be kept in step with a second one |
| Stop | a message on the WebSocket and, at the same time, a request of its own that the browser completes even while the page is going away | nothing can stand in line ahead of the request |
| Pictures | a second WebSocket: the page asks for the next picture and gets the newest JPEG, as the stack design does | an endless MJPEG stream leaks connections in Safari; a slow viewer delays nobody; pictures never share a line with state |
| One schema | Pydantic models in the robot's web program are the source; FastAPI writes OpenAPI 3.1, and the JSON Schemas of the live messages stand beside it; openapi-typescript writes the browser's types; the assistant's tools read the same models | all three use the same schema dialect, so nothing is converted |
| The map | a flat drawing in SVG, made from the robot's description and the scan | no library; the older ROS drawing libraries are stale |
| Model in three dimensions | Babylon.js 9 (Apache-2.0), only the modules that are named in `scene.ts`, with a small shader of our own | the owner's choice. The usual material would add its shaders to what is fetched |
| Charts | small line charts in our own canvas code, fed from the robot's record and then live | no chart library |
| Recordings | the stack's recorder; MCAP files, offered for download | one open format that the open viewer Lichtblick reads on a desktop. The page shows a table of contents, so that nobody downloads to find out what a file holds |
| HTTPS | a certificate that each robot makes for itself | section 5, row 1 |
| Installing | a manifest and a service worker of our own that keeps no file | the owner often switches the robot off; a page that is never kept can never be too old |
| Component catalog | Storybook 11, from the first built component on | the same stories are the catalog afterwards |
| Tests | Vitest 5; Playwright with Chromium, Firefox and WebKit at 1024 and 1440 pixels and zoomed; fault injection by delaying and dropping messages in the test; a short written check in real Safari | the WebKit build is not Safari |

Cautions:

1. **Moves while pressed.** By default the library fires a new press when the pointer slides off a
   pressed button and back on. Its source has an option that prevents this, which the
   documentation page does not mention. The component must switch it on, and "slide off and back
   on" is a written test in all four browsers. Whether the library's ready-made button passes the
   option through was not tried.
2. **Presses without length.** A screen reader can activate a button by a click with no pointer or
   key before it (the library's own article). The "Hold to" button must take such a press as a
   request for its dialog.
3. **Short notes.** The library's toast is marked alpha; the short note of section 7.3 is a few lines
   of our own. Faults are never shown in it.
4. **Dimmed controls** must stay in the keyboard order and be announced with their reason.
   Whether the library does this by itself was not checked.
5. **Losing the press.** A drag of text or of a picture, a right click and a menu of the browser can
   swallow the release of the mouse button. The control captures the pointer and counts a canceled
   press, a menu and a lost focus as letting go.
6. **Sound** is held back by browsers until the user has interacted with the page (browser
   documentation, passage read).
7. Storybook 11.0 is four weeks old. The type generator had two releases in the year; its output
   is plain type declarations, so it can be replaced.
8. The screen can be kept awake only on an HTTPS page.
9. The camera gives 6 to 12 pictures a second today; the low end is pictures lost on the way.
   Driving needs 8 to 10 at least. Raising it is a job for the camera program, and it matters
   more than the way pictures travel.
10. The assistant's connection is built against the current edition of its protocol's
    specification, 2026-07-28.

What the browser never does: speak ROS; load anything from another site; show a commanded value
as if it were measured.

What the interface needs from the robot's web program: one signed-in door for pages, data,
pictures and downloads; messages about objects, not topics; the age of every value; the assistant
with its own key, programs with a key each, each program with its name; and the points of section
3.2.

## 15. How the interface stays independent of the robot model and the computer board

The robot describes itself. The stack keeps one folder per robot with a file that names every
joint, leg and sensor; the web program serves a description built from it, and the interface asks
for that first and draws from it. All of this section is judgment, built on principle 18.

What the description holds:

- the robot: name, model, the outline for the flat drawing;
- every part: its kind from the registry, the name to show, the part it belongs to, its place on
  the drawing, its attributes (name, unit, range, how often it is measured, the explanation), its
  actions, its settings, its developer details, and for a joint the two direction words;
- which parts get a navigation entry;
- the safety rules and their values; the arm's poses; walking styles; speed steps;
- where the robot's own Stop button is, and the physical act that switches the servo supply on;
- which composed screens can work on this robot.

What the robot sends live, and the description does not hold: for every action, whether it can
be used now, and if not, the code of the reason. The reasons are worked out on the robot, where
the state is, and not by rules in the page or the description. The page has the sentence for each code.

What is generated, and what is made by hand:

- Generated from the registry and the description: the list of parts, rows, the settings forms,
  Developer details, the reference documentation, and a default page for any part whose kind has
  no page of its own.
- **The default page draws by the type of each attribute, not by the kind of the part**: a
  number gets its value and a small chart over time; a picture gets a live tile; a distance with
  a direction is also drawn on the top-down picture; an action is a button. So a sensor of a new
  kind is useful on the day it is added.
- Made by hand, once: one page for each kind this robot has (camera, arm, legs, servo, lidar and
  the others of section 9), the bar and Stop, Home, the guided procedures.

Rules the interface keeps:

1. No model name, board name, part name or count is written into interface code. "24", "Left
   front" and "Jetson Nano" are data.
2. One design per kind.
3. A composed screen says what it needs. Home uses a camera, a range scanner, a base that moves and an arm when they exist, and leaves
   no hole for what does not.
4. The browser sees objects, never ROS. Topic and program names arrive only as text for
   Developer details. A new ROS release or another transport changes nothing in the page.
5. The board is the Computer object: its model, temperature, load, memory and storage are
   attributes. How pictures are made on a given board is decided on the robot; the page only asks
   for the next picture.
6. Settings screens are generated from the schema the robot sends. The schema itself carries the
   default, the unit, whether the value is secret and what must restart. A ROS
   2 parameter descriptor carries a name, a type, a description, a read-only flag and a range,
   and none of those four (confirmed, and the message definition read again).
7. The same registry names the paths of the programming interface, the assistant's tools and the
   documentation pages.
8. The robot serves both the interface and the description, each with a version, so they always
   match.

The proof: the same screens run
against two descriptions, and against one extra sensor of a kind the interface has never seen.
Missing parts must vanish, extra parts of known kinds must appear, the unknown sensor must get
the default page, and no line of interface code may change. This matches the stack requirement of
zero changed files in the web interface for a new robot or board.

## 16. Left out of the first version

| Left out | Why | Comes back when |
|---|---|---|
| Click a goal and let the robot walk there | needs obstacle avoidance | the robot can avoid obstacles |
| Picking a grasp goal in the picture | needs a motion planner | one exists |
| "Click to start, click to stop" driving | section 5, row 9 | a tested need |
| Speed limits that follow link delay | evidence is from cars | tried on the robot |
| Driving with the handheld controller | the stack's first release only shows it | the stack lets it drive |
| Maps and mapping | the map on Home shows the live scan | mapping is fitted |
| Saved motions, and editing walking styles | no screen needs them yet; the arm's poses stay | asked for |
| Repeating a movement from the log | it would start motion with nothing pressed | never |
| A button that pauses the live picture | a paused picture looks like a failed camera; a photo is a still | never, unless asked |
| Video better than single JPEGs (H.264 over WebRTC from a media server) | raising the camera's rate matters more | the JPEG path is measured and found too slow. Before that step, name the measure of "paused": the browser reports each frame it shows, to be compared with a frame count the robot sends |
| Comparing sensors side by side; a chart library; a second data cache | no requirement asks for it | asked for |
| Search | ten entries need none | asked for |
| Playing a recording on the robot's own page | the owner's computer plays it, and there the page shows it like a live robot | asked for |
| Sound in videos | the robot has no microphone | it gets one |
| Changing limits in the page | the stack allows it only in the owner's file | never, unless the stack changes |
| Starting and stopping programs from the page | the web program has no such rights in the stack design | the stack offers it |
| Separate control of legs and arm | they share wire, battery and balance | a program must move the arm while the owner walks the robot |
| User accounts, roles, a list of signed-in browsers | one owner; changing the password signs out every other browser | somebody else must have access without the owner's rights |
| Passkeys, a second sign-in factor, access without a password at home | passkeys need a trusted certificate and a fixed name; other people's devices share the home network | asked for |
| Making the robot beep and blink to identify it | there is one robot | asked for |
| Keeping the page itself in the browser; notifications with the page closed | an old page could drive a newer robot; without the robot there is nothing to show but that it is off | a fault must reach a closed page |
| A layout editor, user-made dashboards, profiles that hide controls | cost; hidden controls keep their settings in force | never, unless asked |
| Several robots in one view | one tab, one robot, named in the bar | asked for |
| Panels added by other people without rebuilding | cost; the default page covers a new sensor | outsiders want it |
| Translation | every string is in a catalog from the first commit; English only | a translator appears |
| Spoken alerts | tones and the robot's buzzer first | after the sound tests |
| A bridge for outside developer viewers | must be bound to the robot itself and made read-only | a developer asks |
| Slowing near obstacles | a function of the safety program; the page shows what it reports | the safety program has it |
| Changing SSH in the page | the setup file and the host's own tools do it | asked for |
| The robot's own Wi-Fi after setup | it would be a way in for everybody in reach of the radio | a classroom without a usable Wi-Fi asks |
| Microphone pages | only if microphones are fitted | they are |

## 17. Documentation of the interface

- **Reference pages are generated.** The registry of object kinds and the one schema produce the
  reference for objects, attributes, actions, settings, faults and the programming interface, so
  the documentation cannot drift from the pages. The programming interface is also published as
  the OpenAPI file the build writes.
- **Every fault has a stable name and its own help page**, which begins with the fault message
  and goes on with "what to check". The page opens it in a sheet.
- **Every explanation in the page is documentation**: what the value is, what data it uses, how it
  is calculated, how old it is. The same text is in the reference.
- **The component catalog** documents the interface's own parts: each component with its states,
  its keyboard use and its spoken names.
- **Written by hand**: the setup guide, with the setup file, the certificate step for each of the
  four browsers, a forgotten password and a lost laptop; the page on
  what Stop is and is not, which belongs with the stack's safety document; a guide "Add a sensor";
  and the list of keys.
- The guide's steps are run as tests where no robot is needed, as the stack design does for its
  own tutorials.

## 18. Tests of the page

All of this section is judgment.

**In current Chrome, Edge, Firefox and Safari, on real computers:**

1. The first visit: does the browser let the person go on after the warning, and where does it show
   the fingerprint? After installing the certificate: no warning, and does the live connection open?
   Then a person who has never done it does it with the guide, timed.
2. Stop: 20 presses, 20 arrive, with the mouse, with Esc, and with Tab and Enter; also at 400% zoom.
3. Stop on a slow link, then close the tab within half a second: does the Stop arrive?
4. Moves while pressed: sliding off and back on must not restart motion; switching windows or tabs, a
   right click, a system dialog and a sleeping screen must all end it.
5. Leave the page hidden for 30 s and return: does a new connection open, and does the page say what
   happened?
6. Sound: does it play when the only click so far was Sign in?
7. Pictures: the rate and age of single JPEGs on the real link.
8. Reload the page and count the seconds without a Stop button.
9. Install the page in each browser with the guide. Is the icon right? Is the person still signed in? Safari copies
   the sign-in when it adds the page to the Dock, and from then on keeps the two apart.
10. Switch the robot off, open the installed page, switch the robot on. In Safari also after more than 7 days
    without a visit: it may then have forgotten the page for this case, but not the sign-in.
11. Let the computer sleep while the robot stands, and go back with the browser's button. Automatic tests do both in
    Chromium only.
12. Two robots with the same name in one network: what do display and page say?

**On the robot** (trials of the stack that also decide wording here): whether a robot stopped in
mid-step stands; how long lying down takes; the servo warm-up curve; the walking speed; the
camera's picture rate after its fix; the time between the first sound and the first motion that a
person standing beside the robot finds long enough to pull a hand away; the time to confirm a Stop
while pictures run on a link held to 1 megabit a second.

**With the fake robot of the page's own tests:**

- Automatic checks on every screen: an accessibility rule engine; a target-size check (Stop 64,
  motion controls 56, nothing under 24 pixels, 8 pixels of dead space between motion controls); every
  screen at 1024 and at 1440 pixels; a window of 1280 by 1024 at 400% zoom; text at 200%; each in
  light, dark, reduced motion and more contrast; the bar with the longest text of every item at once
  at 1024 pixels; Home with picture and controls both on screen and no scrolling; the countable rules
  of section 11.8; a check that no request leaves the robot's address.
- Any problem that could let a person believe the robot is stopped when it is not, believe they
  are in control when they are not, miss a lost connection, or fail to find Stop, is of the
  highest severity however rare.

**By name, each with the tool it needs:** VoiceOver on a Mac (state, Stop, the banner, one fault);
NVDA on Windows (does Esc reach the page; do the drive keys collide with its own); a switch or single
clicks only (stand up, walk, clear a stop); a keyboard alone; text at 200%; a window at 400%; a laptop
outdoors at midday.

**Eight tasks for a long session**, each with clicks, holds, lie-downs and seconds counted:

1. A four-hour day in fast motion: 20 changes of window, 10 look-ups in the help.
2. Record, mark a moment, find last Tuesday's session, and check what it holds before the download.
3. Change one value five times while driving.
4. A servo fault happened six minutes ago: get the data around it.
5. Add a made-up sensor by one entry in the robot's description, with one mistake in the entry.
6. Start a program, watch it, take control from it; then it crashes.
7. The bar at 1024 pixels with the assistant in control, a weak connection, a recording and a
   Warning.
8. Esc with an explanation open while the assistant moves the robot.

**With a few real people, last:** the stranger's stop (2 s, five of five); whether the three
stopping actions are understood; whether five people rank "Warning" above "Caution"; what each
person expects to happen on letting go of Stand up, asked before the first press; errors with
keys against buttons against dragging, for walking and for the hand; with the screen blanked,
whether the person can say if the robot is stopped; leaving the page for 15 s during a walk and
saying, on return, what the robot did and why.

Evidence that is thinner than it looks: delay thresholds come from simulated cars and pointing
tasks; the case against on-screen sticks is one phone game study; the preference for hold-to-move
was measured with a mouse; several driving findings were read as abstracts only; no study of stop
controls on web pages for small robots exists; no product shows an AI in control; no number of
seconds between a warning sound and the start of motion was found that fits a small robot; no
study of press-and-hold by people with tremor was found.

## 19. Sources

All opened on 2026-12-29. "Passage" means that the passages used were read, not the whole page.
Nothing below was tested on a device.

| Source | Address | Level read | Used for |
|---|---|---|---|
| NV Access, NVDA User Guide | https://download.nvaccess.org/documentation/userGuide.html | part: browse mode, focus mode, single letter navigation | Esc, drive keys |
| W3C, WCAG 2.2, and its explanations of 2.1.1, 1.4.10 and 2.4.11 | https://www.w3.org/TR/WCAG22/ | the text of each criterion used; the explanations in part | holds, zoom, contrast, short screens |
| W3C, WAI-ARIA 1.2, roles "alert" and "status" | https://www.w3.org/TR/wai-aria-1.2/ | the two definitions | announcements |
| W3C, ARIA Authoring Practices: dialog pattern; keyboard interface | https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/ | part | Esc, first focus, controls that are off |
| Adobe, React Aria blog, "Building a Button Part 1: Press Events" | https://react-spectrum.adobe.com/blog/building-a-button-part-1.html | part | presses without length |
| MDN, making web apps installable; web.dev, install criteria (opened 2026-12-31) | https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Making_PWAs_installable ; https://web.dev/articles/install-criteria | passages | the manifest |
| WebKit, tracking prevention; Apple, web apps on a Mac (opened 2026-12-31) | https://webkit.org/tracking-prevention/ ; https://support.apple.com/en-us/104996 | passages | what Safari deletes after 7 days; the app in the Dock |
| Google, install a page; Microsoft, web apps in Edge; Mozilla, web apps on Windows (opened 2026-12-31) | https://support.google.com/chrome/answer/9658361 ; https://learn.microsoft.com/en-us/microsoft-edge/progressive-web-apps/ux ; https://support.mozilla.org/en-US/kb/web-apps-firefox-windows | passages; the last only as quoted by a search | the steps of "Install this page" |
| Chrome, removing a faulty service worker (opened 2026-12-31) | https://developer.chrome.com/docs/workbox/remove-buggy-service-workers | passages | the way out |
| MDN, visibilitychange; sendBeacon; autoplay guide; WebSocket API | https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilitychange_event (and the pages of the other three) | passages | hidden pages, a Stop that outlives the page, sound, pictures apart from state |
| IEC 60204-1:2016, clause 9.2.3.4, as quoted by ABB | https://help.plc.abb.com/sf_emergencystop.html | passage; the standard itself was not read | clearing a stop |
| Moonraker, configuration; Pi-hole, authentication and command reference | https://moonraker.readthedocs.io/en/latest/configuration/ ; https://docs.pi-hole.net/api/auth/ ; https://docs.pi-hole.net/main/pihole-command/ | passages | one password, no users; how long a sign-in lasts |
| NIST SP 800-63B-4 | https://pages.nist.gov/800-63-4/sp800-63b.html | passages | rules for the password. It suggests at most 30 days for a sign-in at its lowest level; 90 days is looser, so that a computer on the bench keeps its Stop |
| Apple Human Interface Guidelines, Buttons, Alerts, Writing; GOV.UK Design System, Button; Nielsen Norman Group, confirmation dialogs and toggle switches | https://developer.apple.com/design/human-interface-guidelines/buttons ; https://design-system.service.gov.uk/components/button/ | passages | the rules for wording, section 11.8 |
| UK Supply of Machinery (Safety) Regulations 2008, Schedule 2, section 1.2.2 | https://www.legislation.gov.uk/uksi/2008/1597/schedule/2/made | passage | sound before motion |
| iRobot Create 3 documentation, "Reflexes" | https://iroboteducation.github.io/create3_docs/api/reflexes/ | passage | edges are seen by sensors this robot lacks |
| ROS 2 message definitions ParameterDescriptor and DiagnosticStatus, rolling branch | https://raw.githubusercontent.com/ros2/rcl_interfaces/rolling/rcl_interfaces/msg/ParameterDescriptor.msg ; https://raw.githubusercontent.com/ros2/common_interfaces/rolling/diagnostic_msgs/msg/DiagnosticStatus.msg | the fields of the first by extract; the second in full | settings; fault level names |
| Viam documentation, "add a sensor"; Lichtblick README | https://docs.viam.com/hardware/common-components/add-a-sensor/ ; https://raw.githubusercontent.com/lichtblick-suite/lichtblick/main/README.md | extracts | the default page; recordings |
| UK Government Digital Service, test of ten accessibility tools, 2017 | https://accessibility.blog.gov.uk/2017/02/24/what-we-found-when-we-tested-tools-on-the-worlds-least-accessible-webpage/ | part: the results | tests by name |

The contrast figures of principle 11 were computed with the WCAG 2.2 formula.

### Words of this document

These names are used in this document and never on a screen: "bar"; "banner"; "short note"; "card";
"row", "tile", "page" and "sheet" (the four views of an object); "registry of object kinds"; "the
robot's description"; "composed screen"; "guided procedure". "Stop", "Lie down" and "Turn off motors"
are the stack's names. "Safety program" is the guard.

## 20. Settled

- The assistant moves the robot only while a signed-in page of the owner is visible on some computer
  (section 12.6).
- Stop on the page needs a sign-in; the power switch serves everybody else (section 7.2).
