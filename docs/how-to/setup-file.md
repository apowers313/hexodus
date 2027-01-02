# The setup file, for experts

A new robot is set up [in a browser](first-start.md#1-set-it-up-in-a-browser). Use this file for what that cannot do: a forgotten password, SSH, an assistant, a robot
without a page, or several robots alike.

The file `setup.toml` lies on a small partition of the memory card, named `ROBOT-SETUP`, which every computer can open. The robot
reads it at every start. [All lines of the file](../reference/setup-file.md).

A line that is missing or empty changes nothing. A mistake changes nothing either: the robot goes on as before. What happened stands in `result.txt` beside the
file, and the display of the robot names the line and the reason. `result.txt` also tells when the Wi-Fi could not be joined.

## Open the file

- **With the card:** switch the robot off, put its card into a computer, open the drive `ROBOT-SETUP`.
- **Over SSH:** `sudo mkdir -p /mnt/setup && sudo mount /dev/disk/by-label/ROBOT-SETUP /mnt/setup`, then `sudo nano /mnt/setup/setup.toml`, then
  `sudo umount /mnt/setup`, which also brings the change to the card. Not tried on a robot.
- **On a board without such a partition**, any but the Jetson Nano: the file is `/etc/hexodus-host/setup/setup.toml`, and everything that this page
  calls "beside the setup file" lies in that folder. Only the administrator can read it. Run `sync` after you have saved it.

**Keep nothing else on this drive.** At each start the robot deletes every file and folder there but `setup.toml` and what it writes itself: `result.txt` and the two certificates. A copy
that a text editor left could hold your passwords.

Save it and start the robot again: let it lie down, then turn the power switch off and on.

## The first time

```toml setup.toml
format = 1
name = 'robot-one'
sign_in_password = ''
# ssh_keys = ['ssh-ed25519 AAAA...your-own-key... laptop']

[wifi]
network = 'Home'
password = 'the password of your Wi-Fi'
```

- Between single quotes every sign means itself. If the password holds a `'`, use double quotes, and write `\\` for each `\`.
- `name`: small letters, digits and `-`. Each robot in your network needs another one. Without a name the robot makes one, such as `robot-7f3a`.
- `sign_in_password`: at least 15 characters. With a password in the file the browser asks for no code. Left empty, it is chosen in the browser, with the code on the display.
- `ssh_keys`: the content of `~/.ssh/id_ed25519.pub` on your computer. If you have none, `ssh-keygen -t ed25519` makes one. Take the `#` away. Without a key nobody gets in by SSH.
- `web_server = false`: no page and no setup in a browser. Then only SSH answers, so the file needs a key.
- `country`: only if your Wi-Fi is not found. It may then use a channel that is not allowed in every country, and the robot must be told where it is.
- The robot erases both passwords from the file once it has used them.

**Several robots:** write the cards, copy one file to all of them, each with its own `name`, before the first start.

**A file from before 2026-12-31** may say `page = true` and `page_password`. The robot still understands them. Now write nothing for the first, because the page is always there, and
`sign_in_password` for the second. `page = false` is now `web_server = false`.

## Open the page

Type `http://`, the name of the robot and `.local` into the browser: `http://robot-7f3a.local`. After its first start the robot needs a minute or two.

Why `http://`: on an iPhone or iPad, and in Safari on a Mac, `https://` and the name show no warning and wait for good, as long as the browser does not trust the robot's certificate. The page at `http://` leads
these browsers to the robot's number, where the warning comes as it should, and all others to the name.

If you do not know the name, look here, in this order:

1. The robot's display. It shows name and number in turn.
2. `result.txt` beside the setup file.
3. The list of devices in your router.

**The page does not open?**

- The display shows the number with `:8443` or `port 8443`: the system on the card is an older one. Type `https://robot-7f3a.local:8443`.
- Names with `.local` work only inside one network. They often fail in a guest network, in some mesh and office networks, and while a VPN is on. Put robot and
  computer into the same network, or type the number from the display: `https://192.168.1.20`.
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
years; the system check on the website tells it 60 days before, and the robot then makes a new one, which you install the same way.

## Install the page as an app

It then has an icon and a window of its own, and says so when the robot is switched off.

| Browser | Steps |
|---|---|
| Chrome, Edge | **Install app** behind the three dots on **Home**, or **Install...** under **Settings**, **This device**. Both are there only while the browser offers it |
| Safari on a Mac, from macOS 14 | "File", "Add to Dock", "Add" |
| Firefox on Windows | The web apps icon in the address bar, "Add to taskbar" |
| Firefox on a Mac or Linux | Not possible. Make a bookmark, or use another browser |

**Not tried:** the steps of these two sections on a Mac and on Windows.

## Programs on another computer

1. On the website: **Settings**, **Security**, **Create key**. Give the key the name of the program or computer. It is shown once. Save it on your computer as `~/.config/hexodus/key` (`mkdir -p ~/.config/hexodus` makes the folder), and let nobody else read that file: `chmod 600 ~/.config/hexodus/key`.
2. Copy `certificate.pem`, which lies beside the setup file, to `~/.config/hexodus/certificate.pem`.
3. In the program: `Robot("https://robot-7f3a.local")`.

## Forgotten password

1. Switch the robot off. Take out its card and put it into a computer.
2. Open the drive `ROBOT-SETUP`, then `setup.toml` (Windows: "Open with", Notepad. Mac: TextEdit).
3. Type a new password between the quotes of `sign_in_password = ''` and save.
4. Put the card back and switch the robot on.

Your computer shows no drive `ROBOT-SETUP`? On cards written before 2026-12-31 Windows and some Linux desktops hide it. Use another computer, or [SSH](#open-the-file). All browsers are then signed out.

## Take a Wi-Fi away

On the website: **Settings**, **System**, **Forget...** beside its name under Known networks. Or with the setup file:

The robot keeps every Wi-Fi it has joined, and with two in reach nobody can say which one it takes. Under `[wifi]` write the names of those that shall go, and start the robot again:

```toml
format = 1
[wifi]
forget = ['Old one', 'Guests']
```

`result.txt` tells what became of each. The line may stay: a Wi-Fi that you join again later is kept. If no Wi-Fi is left, only a network cable reaches the robot. It does that only when the next line says `only_cable = true`; otherwise it refuses the file.

**Another Wi-Fi in place of the only one?** Give the new one first, without `forget`. When the robot is in it, take the old one away. In one file the robot refuses it without `only_cable = true`: a mistyped name would leave it in no Wi-Fi at all.

## Lost laptop

1. Take the key of that laptop out of `ssh_keys`. If an assistant ran on it, also out of `assistant_key`.
2. Set a new `sign_in_password`.
3. Start the robot again.
4. On the website: **Settings**, **Security**. Delete the application key that was on that laptop. Its programs lose their connection at once.

## Lost card, or card in wrong hands

It holds the password of your Wi-Fi in readable form. Change that, and treat all keys on the card as known.
