# Security

## Report a weakness

Please do not open a public issue for it. Use **Report a vulnerability** on the
[security page of the project](https://github.com/apowers313/rospider-os/security); only the maintainers see it. Tell what you did, what happened, and which version. If that button is
not there, open an issue that says only that you want to report something, without details.

This is a project of volunteers. Expect a first answer within two weeks.

Only weaknesses of this software belong here. For the software that comes with the robot, write to its maker.

## Which versions get repairs

The newest release only. There is no release yet.

## What it protects, and what not

| | |
|---|---|
| A fresh robot | answers to SSH only, and only with your key. The page is off until you switch it on |
| The page | one password, over HTTPS, with a certificate made by the robot |
| Programs | a key, made on the page. It can drive the robot, but not clear a stop or change the password |
| An assistant | comes in over SSH with a key that opens nothing but its tools. It moves the robot only while you allow it |
| Updates | only with the signature of the project. **The project has no signing keys yet**, so the page can install nothing; you can [by hand](docs/how-to/own-release.md) |

- **Whoever holds the memory card holds the robot.** It is not encrypted. The Wi-Fi password stands on it in readable form.
- **Whoever has your SSH key has the robot.** The account is an administrator.
- **Keep the robot in your home network.** Do not forward its port to the internet.
- **Whoever breaks into the page can drive the robot**, within its limits. Button K1 still stops it.

The rules in full: [section 14 of the architecture](ARCHITECTURE.md#14-security). A lost laptop or a forgotten password:
[the setup file](docs/how-to/setup-file.md).
