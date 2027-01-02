# When something does not work

**The robot does something that you do not want?** Press **STOP**. If that does nothing, turn its power switch off; it drops. Then read on.

The website names most faults itself: a colored line at the top, with **Details**, which say what to do. **Menu**, **Logs** keeps them, and **Settings**, **Maintenance**, **System check** looks at every part.

## The robot does not move

| What you see | What to do |
|---|---|
| Nothing happens, and **Home** offers **Take control** or **Keep standing** | Press it |
| "Stopped ..." | Look at the robot, then press **Clear stop** |
| "... is in control" | Another person or program drives. Ask them, or take control yourself |
| "The servos have no power" | Turn on the power switch, S1. On a power supply, look at its cable |
| "Charge the battery" | Turn the robot off, [charge the battery](../../SAFETY.md#the-battery), and unplug the charger before you turn it on |
| "Control board not responding" | Turn the robot off and on. If it comes back, check the USB cable between the computer and the control board |
| A servo "is not responding" | Turn the robot off. Check the plugs of this servo, and of the servo before it |
| A servo "is too hot" | Let the robot lie. It may walk again when it has cooled, after some minutes |
| "The robot is tilted" | Set it on level ground, then **Clear stop** |
| "Connection too slow to drive" | Bring your computer or the robot nearer to the Wi-Fi router |

## It moves, but badly

- **It stops again and again, and names the same joint.** Something holds that leg, or its servo is worn. Look for a cable or a thing in the way.
- **One leg stands differently from the others.** The servo sits wrongly on its axis: [replace a servo](repair.md#replace-a-servo), step 3.
- **It slips, or walks crooked.** Try a floor with more grip. [Check the servos](repair.md#check-the-servos) after a repair.
- **Home shows a tilt on level ground.** [Calibrate the IMU](repair.md#calibrate-the-imu).

## No picture from the camera

- "The camera library is not installed": [add it](jetson-nano.md#4-add-the-camera).
- Otherwise check the camera's USB cable, then press **Settings**, **System**, **Restart programs**.
- "Video paused": the connection is too slow at the moment. It goes on by itself.

## The website does not open

- **Type the address as `http://robot-7f3a.local`**, with the name of your robot. An iPhone, an iPad, and Safari on a Mac wait for good at `https://` and the name.
- Type the number that the robot's display shows. Is your computer in the same Wi-Fi?
- More, also when the display shows nothing: [open the page](setup-file.md#open-the-page).
- **You forgot the password:** [set a new one](setup-file.md#forgotten-password) on the memory card.

## The robot does not start

- **Nothing on the display:** is the switch on, and the battery charged? Wait five minutes, because a start after a power cut may have to repair the card. Then switch the robot off and on once more. When a Nano cannot read its system, it
  takes the other one on the card by itself, if there is one, and it leaves a new system that never became healthy. If still nothing comes, use a [second card](jetson-nano.md), or put the robot's old card back to see whether the robot itself is well.
- **The display shows a name or a text, but nothing answers:** it tells the robot's name, why the Wi-Fi failed, or the line of `setup.toml` that is wrong. Put the card into a computer and read `result.txt` beside [the setup file](setup-file.md).
- **The website is gone, SSH works:** `systemctl --failed` and `journalctl -b -u 'hexodus*'` say what is wrong. Go back to the release before: [which release starts](own-release.md#on-the-robot-itself).
- **The website says that the calibration is damaged:** the robot works without it. [Calibrate the IMU](repair.md#calibrate-the-imu) again if you had done so, or delete `/var/lib/hexodus/web/calibration.toml`, and restart the programs.
  If it names one line of that file, only this entry is not in use: correct it, or take it out.

## Ask for help

[Report a fault](../../CONTRIBUTING.md#report-a-fault): with the file of **Logs**, **Download logs (7 days)**, and what you did, saw and expected. If you suspect that somebody can get into your robot, do not write it there, but as
[SECURITY.md](../../SECURITY.md) says.
