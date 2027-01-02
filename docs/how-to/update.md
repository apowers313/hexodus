# Update the robot

A newer version brings new abilities and repairs. The robot never installs one by itself.

1. Let the robot lie down and turn off its motors: on **Home**, **Lie down**. It needs a charged battery and your Wi-Fi with the internet.
2. Open **Menu**, **Settings**, **System**, and press **Check for updates**.
3. Press **Update...**, read the question, and press **Update**. It takes a few minutes, and the robot cannot move meanwhile. **Do not turn it off.**
4. Wait until the website is back. **Installed** then shows the new version.

What a version brings stands in the [list of changes](../../CHANGELOG.md).

**What protects you.** The robot takes only a version that GitHub built and signed for this project; anything else it refuses. It tries the new version first. If that does not work within five minutes, or you turn the robot off
meanwhile, it goes back to the version before, by itself. Your password, settings, photos and programs stay.

**Go back to the version before:** the button **Go back to...** in the same place. It leads one version back.

| It says | What to do |
|---|---|
| "Couldn't reach the update server" | The robot has no internet. Look at the Wi-Fi in the same screen |
| "Not enough free space on the SD card" | Delete videos and recordings under **Media** |
| "Update rejected: the file is damaged or not signed by this project" | Try again. If it stays, [tell us](../../CONTRIBUTING.md#report-a-fault) |
| "This version needs a newer host system" | Update the [system below it](#the-system-below-it) first |
| "The new version failed its check. The robot is back on the previous one" | Nothing to do. [Tell us](../../CONTRIBUTING.md#report-a-fault), with the log |

**Not tried yet:** the project's own robot got its versions [over SSH](own-release.md). A signed version from the release page has been installed only in tests.

## The system below it

The website says "Run the host script first" when a version needs newer programs in the system below it. On a Jetson Nano, bring a newer system by one of the ways below. On another computer, run [the host script](own-release.md#a-release-that-needs-a-newer-host).

The website updates the programs of the robot. The operating system below them, with the kernel and the drivers, is a second thing, and changes seldom. The [list of changes](../../CHANGELOG.md) says when a version needs a newer one. Two ways:

- **Over SSH**, for those who have [a key](jetson-nano.md#the-key-for-ssh): [a newer system, on the running robot](../../boards/jetson-nano/README.md#a-newer-system-on-the-running-robot). Your files, settings, Wi-Fi, photos and videos stay. **Packages that you installed with `apt`, and system files that you changed, do not come along.** The program lists them before it writes anything, and they stay on the old system until the next newer one. So write down what you install.
- **With a new card**: [save your own files](repair.md#start-again-on-a-new-card), then [write the newest card image](jetson-nano.md).
