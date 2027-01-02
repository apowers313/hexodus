# First start

At the end the robot stands and walks on its own feet. It takes about half an hour. You need the robot with [its new card](jetson-nano.md), its battery, and a computer, tablet or phone
with a browser, in reach of your Wi-Fi. Nothing has to be calibrated.

**Read [SAFETY.md](../../SAFETY.md) first.** The robot is strong enough to pinch, and it falls when its power goes off.

**What is known to work.** The project's own robot stood up and walked on the floor with this software. Setting up in a browser over the robot's own Wi-Fi was tried only with a made-up robot. Be ready for surprises, keep a hand near the
power switch, and [tell us](../../CONTRIBUTING.md#report-a-fault) what happened.

## Before you switch it on

1. Charge the battery with the charger of the kit, and **unplug the charger**. [More on the battery](../../SAFETY.md#the-battery).
2. Put the robot on a stand: its body lies on something firm, such as a box, and all feet hang free. It must not be able to tip off. Nothing is within reach of legs and arm.
3. Find the power switch, S1, on the right side of the robot. Turning it off is the last way to stop the robot.

The software does not ask for a stand. But only on a stand can a leg that is mounted wrongly, or a mistake of ours, do no harm.

## 1. Set it up in a browser

Nothing moves during setup. Turn the power switch on, and wait a minute or two until the small display between the front legs shows what to do next.

**Without a network cable:**

1. The display says "Join the Wi-Fi", then the robot's name, such as `robot-7f3a`, a password and a code. Join that Wi-Fi on your computer or phone. It has no internet; stay in it all the same.
2. Open `http://192.168.7.1` in the browser.
3. The website shows a code. Compare it with the display: it must be the same.
4. Choose a password for the robot, at least 15 characters, and **write it down**: the robot has no reset button. Choose your home Wi-Fi, and type its password. Press **Set up**.
5. Now watch the display. When it shows an address such as `robot-7f3a.local`, go back to your own Wi-Fi.

![The setup page, in three steps: compare the code with the robot's display, choose a password for the robot, and choose a Wi-Fi from a list. Below is the button Set up.](../images/set-up.png)

**With a network cable** between robot and router: the display shows an address and a code. Open the address as below, type the code, choose a password for the robot, and press **Set up**. After you have signed in, connect the robot
to your Wi-Fi: **Menu**, **Settings**, **System**, choose it under Wi-Fi, type its password and press **Join**. Then pull the cable.

**Open the robot's address.** Type `http://` and then the address on the display, for example:

```text
http://robot-7f3a.local
```

A page of the robot says that your browser has never met this robot, and will warn you. The robot made its certificate itself, so for a device in your own home that is expected. The page tells which buttons to press in your
browser: mostly "Advanced", or "Show Details" in Safari. Press **Continue**, go past the warning, and sign in with the password that you chose.

**Type `http://` with it, above all on an iPhone, an iPad and in Safari on a Mac.** At `https://robot-7f3a.local` these browsers show no warning and wait for good. If the name does not open at all, type the number that
the display shows.

| What you see | What to do |
|---|---|
| The display says "Wi-Fi failed" | Join the robot's own Wi-Fi again and open `http://192.168.7.1`. It says why, and has kept your password for the robot |
| The address does not open | Type the number from the display. Put your computer into the same Wi-Fi as the robot. On a Mac: System Settings, "Privacy & Security", "Local Network", switch your browser on. [More](setup-file.md#open-the-page) |
| It never opens | Some Wi-Fis, above all those for guests, keep their devices apart. Turn the robot off and on: as long as nobody has signed in, it is new again and opens its own Wi-Fi. Choose another Wi-Fi there |
| "Setup closed. Switch off and on" | Nobody chose a password within an hour. Do what it says; the codes are then new ones |
| "Needs a user name" or "Open network, not supported" | The robot cannot join such a Wi-Fi. Use one with a password, if need be from a small router of your own |
| "No network. Plug in a cable" | This computer has no Wi-Fi |

## 2. Look before anything moves

After you sign in, the website shows once how to stop the robot, and where its own stop button is. Press **STOP** there to try it, then **Clear stop**, then **Continue**.

![The page Before first use. It says that STOP halts the robot and that it stays standing, that STOP is no emergency stop, and where switch S1 and button K1 are. A drawing of the robot from above marks button K1 on the right side.](../images/before-first-use.png)

Nothing moves until you ask for it. Look at three places:

- **Menu**, **Settings**, **Maintenance**, **System check**: nothing says "Failed". A missing [camera library](jetson-nano.md#4-add-the-camera) is no reason to wait.
- **Menu**, **Robot**: every servo shows an angle and a temperature. Turn a joint gently by hand, and its number changes. If a servo does not respond, turn the robot off and check its cable.
- **Menu**, **Settings**, **Safety**: what the robot does by itself.

## 3. Stand up, still on the stand

1. Go to **Home**. If it offers **Take control**, press that. Press **Stand up**, the first sign in the row at the bottom. The legs move as if to stand, and the arm folds. All six legs must look alike. If one stands at another angle, its servo sits wrongly on its axis: do not put the robot on
   the floor, and see [Replace a servo](repair.md#replace-a-servo).
2. Press **STOP**, then **Clear stop**. Do not go on before that works. You may try button K1 on the control board too, while the robot stands still: a short press stops. **Never hold button K2**: the board then moves the legs by itself.
3. Push the joystick **Walk** a little. The feet walk in the air. Let go, and they come to rest.
4. Press the first sign again, now **Lie down**.

## 4. On the floor

Choose a floor with some grip, such as tiles or a thin carpet, with two meters of room to each side, and no edges or stairs. The robot lies on its belly.

- Stand beside the robot, not in front of it, with one hand near its power switch. Somebody else holds the computer, or you have it beside you.
- **STOP** is the normal way to stop. The power switch is for the case that STOP does not work: the robot then drops.
- Keep the website open and in front. When you leave it, nobody is in control any more, and a minute later the robot plays a few notes and lies down.

1. Press **Stand up**. The body rises evenly and stays level. Wait half a minute, and look at the temperature of the warmest servo at the top of the screen.
2. Press **STOP**, then **Clear stop**, then **Lie down**.
3. Stand up again, and push **Walk** a little, for a few steps. Then turn with the joystick on the right, and walk backward.

It walks. Go on with [driving, picking up, photos](drive.md).

## 5. Switch it off

Let the robot lie down, then turn the power switch. You do not have to shut anything down first. Without lying down it drops about 8 cm and the arm falls: keep your hands away.

What a power cut can cost, at any moment:

| | |
|---|---|
| Recordings, and a video that is being recorded | about the last 2 seconds |
| A photo, or a video that has ended | nothing, once the website shows it |
| The log that **Download logs** gives you | about the last 10 seconds |
| Password, keys, settings and calibration | nothing, once the website says that they are stored |
| An update that is still being tried | the update: the robot starts what it had before, and you install it again |
| A file that you have just changed over SSH | the change, unless you ran `sync` after it |

Only the memory card itself can do worse: some cards damage their own data when the power fails while they write. The robot looks for that at every start and repairs what it can. A second card with the
same system is the best protection, and a [copy of your own files](repair.md#start-again-on-a-new-card).

**Shut down...**, the last entry of **Menu**, shuts the computer down in order. You never have to: it only saves the last seconds of a recording and of the log. A robot that stands lies down first. Wait until the robot's display says "Safe to switch off", and turn the switch; until then
the robot still writes. A stop, a servo that does not answer, a lost connection or somebody else in control ends it, and nothing is shut down. Only somebody at the robot can turn it on again, with the switch.

**Turn the switch off afterward, also when the robot stays at a power supply.** Until then the control board and the servos still have power and no safety program runs, so [nothing holds the legs against button K2](../../SAFETY.md#what-stays-unsafe-whatever-the-software-does).
