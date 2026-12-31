# The setup file: network, page, passwords, keys

The file `setup.toml` decides who gets into the robot. It lies on a small partition of the memory card, named `ROBOT-SETUP`, which every computer can open. The robot
reads it at every start. [All lines of the file](../reference/setup-file.md).

A line that is missing or empty changes nothing. A mistake changes nothing either: the robot goes on as before. What happened stands in `result.txt` beside the
file, and the display of the robot names the line.

## Open the file

- **With the card:** switch the robot off, put its card into a computer, open the drive `ROBOT-SETUP`.
- **Over SSH:** `sudo mkdir -p /mnt/setup && sudo mount /dev/disk/by-label/ROBOT-SETUP /mnt/setup`, then `sudo nano /mnt/setup/setup.toml`, then
  `sudo umount /mnt/setup`, which also brings the change to the card. Not tried on a robot.
- **On a board without such a partition**, any but the Jetson Nano: the file is `/etc/rospider-host/setup/setup.toml`, and everything that this page
  calls "beside the setup file" lies in that folder. Only the administrator can read it. Run `sync` after you have saved it.

Save it and start the robot again: let it lie down, then turn the power switch off and on.

## The first time

```toml setup.toml
format = 1
page = true
page_password = "four words are easy to remember"
ssh_keys = ["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGbiiLn3Yp0MUBBDn4ip9xdgqbphCCcXQHnF0b2qcPom laptop"]

[wifi]
network = "home"
password = "password of the network"
country = "US"
```

- `ssh_keys`: the content of `~/.ssh/id_ed25519.pub` on your computer. If you have none, `ssh-keygen -t ed25519` makes one. Without a key nobody gets in by SSH.
- `page_password` has at least 15 characters. The robot erases both passwords from the file once it has used them.
- Without `page = true` the robot has no page in your network.

## Open the page

The address stands in `result.txt` and on the display, for example `https://robot-7f3a.local:8443`.

The browser warns at the first visit, because the robot made its certificate itself. Two ways to be sure that this is your robot:

- Compare the fingerprint that the browser shows with the one in `result.txt`.
- Or install the certificate, and the warning does not come back. It lies beside the setup file as `certificate-for-browsers.crt`. In Firefox: Settings, "View Certificates",
  "Authorities", "Import". Chrome and Edge use the list of the computer; on a Mac it is the program Keychain Access, on Windows a double click on the file.

**Not tried:** the steps in the browsers on a real robot.

## Programs on another computer

1. On the page: **Settings**, **Program key**. It is shown once. Save it on your computer as `~/.config/rospider/key` (`mkdir -p ~/.config/rospider` makes the folder), and let nobody else read that file: `chmod 600 ~/.config/rospider/key`.
2. Copy `certificate.pem`, which lies beside the setup file, to `~/.config/rospider/certificate.pem`.
3. In the program: `Robot("https://robot-7f3a.local:8443")`.

## Forgotten password

Put a new one into `page_password` and start the robot again. All browsers are then signed out.

## Lost laptop

1. Take the key of that laptop out of `ssh_keys`. If an assistant ran on it, also out of `assistant_key`.
2. Set a new `page_password`.
3. Start the robot again.
4. On the page, make a new program key. The old one ends at once.

## Lost card, or card in wrong hands

It holds the password of your Wi-Fi in readable form. Change that, and treat all keys on the card as known.
