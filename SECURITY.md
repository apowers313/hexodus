# Security

## Report a weakness

Please do not open a public issue for it. Use **Report a vulnerability** on the
[security page of the project](https://github.com/apowers313/hexodus/security); only the maintainers see it. Tell what you did, what happened, and which version. If that button is
not there, open an issue that says only that you want to report something, without details.

This is a project of volunteers. Expect a first answer within two weeks.

Only weaknesses of this software belong here. For the software that comes with the robot, write to its maker.

## Which versions get repairs

The newest release only. There is no release yet.

## What it protects, and what not

| | |
|---|---|
| A fresh robot | answers with one locked page and with SSH. The page takes only the first password, with the code on the robot's display; SSH only a key of yours. `web_server = false` in the setup file closes the page |
| The robot's own Wi-Fi | only while it has no password and no other network, for an hour at most. It is encrypted with the 12 signs on the display. One plain page answers there, and nothing else |
| The page | one password, over HTTPS, with a certificate made by the robot |
| Programs | a key, made on the page. It can drive the robot, and shut its computer down while the robot lies with its motors off and nobody is in control. It cannot clear a stop or change the password |
| An assistant | comes in over SSH with a key that opens nothing but its tools. It moves the robot only while you allow it, and with that it can also lay it down and shut it down. Nobody can turn it on again from afar |
| Updates | from the page only what GitHub has built and signed from the public source of this project. **Settings**, **System** shows from which commit. There is no release yet. You can put an own build on the robot [over SSH](docs/how-to/own-release.md); it is shown as not signed |

- **Whoever holds the memory card holds the robot.** It is not encrypted. The Wi-Fi password stands on it in readable form.
- **Set the robot up soon after you switch it on.** Until it has a password, somebody who can read its display could choose one first. You would notice: your own is refused. The card helps.
- **Whoever has your SSH key has the robot.** The account is an administrator.
- **Keep the robot in your home network.** Do not forward its port to the internet.
- **The length of the password is what protects it.** One address gets 10 tries a minute, but a device in your network can take many addresses and then try several a second. The four words that the page suggests hold against that; a well-known text of 15 characters may not. You can still sign in meanwhile, only later.
- **Whoever has the login of a maintainer at GitHub can publish a release that robots accept**, until it is noticed. It cannot be done in secret: every signature is in a public log. No robot installs anything by itself.
- **Whoever breaks into the page can drive the robot**, within its limits. Button K1 still stops it.

## Who could disturb the first setup

| Who tries what | What happens | What remains |
|---|---|---|
| A neighbor listens to the radio | A cable gives nothing to hear. The robot's own Wi-Fi is encrypted with a code of 12 signs, new at each start | Nothing of note |
| A neighbor copies the robot's Wi-Fi | With a password, no computer can join the copy. Without one, a false page could ask for both passwords | The real page shows the code of the display and says so first |
| A neighbor jams the radio | Setup is delayed | A robot that has a password never opens a Wi-Fi |
| Somebody in the room records the radio and reads the display | Can later work out both passwords that were sent over the robot's Wi-Fi | Accepted: it needs sight of the display in that hour. Use a cable if that matters |
| Somebody on your network guesses codes | 10 tries a minute from each address, for an hour, against 150,000,000,000 codes | Nothing of note |
| Somebody on your network sits between you and the robot at the first visit | You pass the browser's warning as told; code and new password can be read | Accepted, as for every sign-in before you [trust the certificate](docs/how-to/setup-file.md#let-the-browser-trust-the-robot) |
| Another web page in your browser sends the form | Refused: it comes from elsewhere | Nothing |
| A child switches the robot off and on | Before the first sign-in the robot is new again, with a new code. Afterward nothing happens | Nothing. This is why the robot has no reset |

The rules in full: [section 14 of the architecture](ARCHITECTURE.md#14-security). A lost laptop or a forgotten password:
[the setup file](docs/how-to/setup-file.md).
