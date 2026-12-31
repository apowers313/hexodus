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
name = "robot-one"
page = true
page_password = "four words are easy to remember"
ssh_keys = ["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGbiiLn3Yp0MUBBDn4ip9xdgqbphCCcXQHnF0b2qcPom laptop"]

[wifi]
network = "home"
password = "password of the network"
country = "US"
```

- `name`: small letters, digits and `-`. Choose it now, and you know the address of the page before the first start: `robot-one.local`. Each robot in your
  network needs another name. Without a name the robot makes one, such as `robot-7f3a`.
- `ssh_keys`: the content of `~/.ssh/id_ed25519.pub` on your computer. If you have none, `ssh-keygen -t ed25519` makes one. Without a key nobody gets in by SSH.
- `page_password` has at least 15 characters. The robot erases both passwords from the file once it has used them.
- Without `page = true` the robot has no page in your network.

## Open the page

Type the name of the robot and `.local` into the browser: `robot-7f3a.local`. After its first start the robot needs a minute or two.

If you do not know the name, look here, in this order:

1. The robot's display. It shows name and number in turn.
2. `result.txt` beside the setup file.
3. The list of devices in your router.

**The page does not open?**

- The display shows the number with `:8443` or `port 8443`: the system on the card is an older one. Type `https://robot-7f3a.local:8443`.
- Names with `.local` work only inside one network. They often fail in a guest network, in some mesh and office networks, and while a VPN is on. Put robot and
  computer into the same network, or type the number from the display: `https://192.168.1.20`. The browser then warns although it trusts the certificate, because
  that is made for the name.
- The display says "name used twice": another computer in the network had the name first, and the robot now has a number behind its own, such as `robot-7f3a-2`. Its
  certificate does not fit that. Give one of the two another `name`.

## Let the browser trust the robot

The browser warns at the first visit, because the robot made its certificate itself. To go on once, compare the fingerprint that the browser shows with the one in
`result.txt`. To end the warning, install the certificate. You need that once on each computer, and before you install the page as an app.

Copy `certificate-for-browsers.crt`, which lies beside the setup file, to your computer. Then:

| Browser | Steps |
|---|---|
| Safari, Chrome, Edge on a Mac | Double-click the file; it goes into Keychain Access. Double-click it there, open "Trust", and choose "Always Trust" |
| Chrome, Edge on Windows | Double-click the file. "Install Certificate", "Current User", "Place all certificates in the following store", "Trusted Root Certification Authorities" |
| Chrome, Edge on Linux | Open `chrome://settings/certificates`, "Manage Certificates" of this computer, and import the file under the trusted ones |
| Firefox, everywhere | Settings, "View Certificates", "Authorities", "Import". Choose "Trust this CA to identify websites" |

Restart the browser. The key that signed the certificate is thrown away on the robot, so nobody can make certificates for other sites with it. It ends after about two
years; the system check on the page tells it 60 days before, and the robot then makes a new one, which you install the same way.

## Install the page as an app

It then has an icon and a window of its own, and says so when the robot is switched off. On the page: **Settings**, **This computer**, **Install this page**.

| Browser | Steps |
|---|---|
| Chrome, Edge | The button **Install...** on the page |
| Safari on a Mac, from macOS 14 | "File", "Add to Dock", "Add" |
| Firefox on Windows | The web apps icon in the address bar, "Add to taskbar" |
| Firefox on a Mac or Linux | Not possible. Make a bookmark, or use another browser |

**Not tried:** the steps of these two sections on a Mac and on Windows.

## Programs on another computer

1. On the page: **Settings**, **Program key**. It is shown once. Save it on your computer as `~/.config/rospider/key` (`mkdir -p ~/.config/rospider` makes the folder), and let nobody else read that file: `chmod 600 ~/.config/rospider/key`.
2. Copy `certificate.pem`, which lies beside the setup file, to `~/.config/rospider/certificate.pem`.
3. In the program: `Robot("https://robot-7f3a.local")`.

## Forgotten password

Put a new one into `page_password` and start the robot again. All browsers are then signed out.

## Lost laptop

1. Take the key of that laptop out of `ssh_keys`. If an assistant ran on it, also out of `assistant_key`.
2. Set a new `page_password`.
3. Start the robot again.
4. On the page, make a new program key. The old one ends at once.

## Lost card, or card in wrong hands

It holds the password of your Wi-Fi in readable form. Change that, and treat all keys on the card as known.
